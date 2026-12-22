import asyncio
import json
from pathlib import Path
from urllib.parse import quote

import httpx

from .text import norm

KINDS = ("gift_cards", "cashback", "card_offers")


class SourceError(Exception):
    pass


ALIASES = {norm(k): {norm(n) for n in v} for k, v in json.loads(
    (Path(__file__).resolve().parent.parent / "data" / "merchant_aliases.json").read_text()).items() if k[0] != "_"}


def exact_store(rows, merchant: str) -> dict:
    """Only the same name or a checked alias counts, so "Subway" never returns "Senior Subway"."""
    if not isinstance(rows, list):
        raise SourceError("unexpected response")
    names = {norm(merchant)} | ALIASES.get(norm(merchant), set())
    found = [r for r in rows if isinstance(r, dict) and norm(str(r.get("name", ""))) in names]
    if not found:
        return {}
    lists = {k: [x for r in found for x in r.get(k) or []] for k in ("gift_cards", "cashback_rates", "offers")}
    return {**found[0], **lists}


class NoSource:
    attribution = None

    async def lookup(self, merchant: str) -> tuple[dict, list[str]]:
        return {}, []


class SampleSource:
    attribution = "Sample data for testing. Not current."

    def __init__(self, path: Path):
        self.data = json.loads(path.read_text())

    async def lookup(self, merchant: str) -> tuple[dict, list[str]]:
        found = self.data.get(norm(merchant), {})
        return {k: exact_store(found.get(k, []), merchant) for k in KINDS}, []


class GotCashbackSource:
    """Live lookup for one merchant at a time. Results are never stored."""

    attribution = "Deals from GotCashback.com"
    PATHS = {
        "gift_cards": "/v1/giftcards/store/by_name/",
        "cashback": "/v1/cashback/store/by_name/",
        "card_offers": "/v1/creditcards/store/by_name/",
    }

    def __init__(self, timeout: float, transport: httpx.AsyncBaseTransport | None = None):
        self.client = httpx.AsyncClient(
            base_url="https://api.gotcashback.com", timeout=timeout, transport=transport,
            headers={"User-Agent": "DoshSense-Deals/0.1"})

    async def _get(self, kind: str, merchant: str) -> dict:
        try:
            r = await self.client.get(self.PATHS[kind] + quote(merchant, safe=""), params={"country_code": "us"})
            r.raise_for_status()
            return exact_store(r.json(), merchant)
        except (httpx.HTTPError, ValueError) as e:
            raise SourceError(type(e).__name__) from e

    async def lookup(self, merchant: str) -> tuple[dict, list[str]]:
        results = await asyncio.gather(*(self._get(k, merchant) for k in KINDS), return_exceptions=True)
        out, failed = {}, []
        for kind, res in zip(KINDS, results):
            if isinstance(res, SourceError):
                failed.append(kind)
            elif isinstance(res, BaseException):
                raise res
            else:
                out[kind] = res
        return out, failed

    async def close(self) -> None:
        await self.client.aclose()
