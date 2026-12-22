from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .auth import Auth
from .cards import CardCatalog
from .categories import to_category
from .config import Settings
from .engine import MERCHANT_CATEGORIES, best_deal
from .models import DealRequest, DealResponse
from .sources import GotCashbackSource, NoSource, SampleSource
from .text import merchant_name, norm

DATA = Path(__file__).resolve().parent.parent / "data"


def create_app(settings: Settings | None = None, source=None, keys=None) -> FastAPI:
    settings = settings or Settings.load()
    settings.check()
    catalog = CardCatalog.from_file(DATA / "cards.json")
    if source is None:
        source = {"none": NoSource, "sample": lambda: SampleSource(DATA / "sample_deals.json"),
                  "gotcashback": lambda: GotCashbackSource(settings.timeout)}[settings.source]()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if hasattr(source, "close"):
            await source.close()

    app = FastAPI(title="DoshSense Deals API", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError):
        # Say what is wrong without echoing what was sent, in case it held a card number.
        return JSONResponse({"detail": [{"field": ".".join(map(str, x["loc"])), "problem": x["msg"]} for x in e.errors()]}, 422)

    @app.get("/health")
    def health():
        return {"status": "ok", "deals_source": settings.source}

    auth = Auth(settings, keys)

    @app.get("/try", response_model=DealResponse, dependencies=[Depends(auth.browser)])
    async def try_in_browser(merchant: str | None = None, category: str | None = None, cards: str = "",
                             amount: float | None = None, include_card_benefits: bool = False):
        """For testing from a browser's address bar. Separate cards with commas."""
        try:
            req = DealRequest(merchant=merchant, category=category, amount=amount, include_card_benefits=include_card_benefits,
                              cards=[c.strip() for c in cards.split(",") if c.strip()])
        except ValidationError as e:
            raise RequestValidationError(e.errors()) from e
        return await deal(req)

    @app.post("/v1/best-deal", response_model=DealResponse, dependencies=[Depends(auth)])
    async def deal(req: DealRequest):
        merchant = merchant_name(req.merchant) if req.merchant else None
        category = to_category(req.category) or (MERCHANT_CATEGORIES.get(norm(merchant)) if merchant else None)
        cards, issuers, confirm, unknown = catalog.resolve(req.cards)
        deals, failed = await source.lookup(merchant) if merchant else ({}, [])
        if not req.include_card_benefits:
            # Bank offers only need the bank, so exact card names don't matter here.
            cards, confirm, unknown = [], [], []
        options, benefits, notices = best_deal(req, merchant, category, cards, issuers, deals, settings.min_gift_discount,
                                     req.local_date or date.today())
        if failed:
            notices.append("Some live store deals couldn't be checked, so a better deal may exist.")
        if unknown:
            notices.append(f"{len(unknown)} card(s) aren't in the card database yet.")
        return DealResponse(has_deal=bool(options), merchant=merchant, category=category,
                            recommendation=options[0] if options else None,
                            alternatives=options[1:6], card_benefits=benefits, cards_to_confirm=confirm, notices=notices,
                            attribution=source.attribution if merchant else None)

    return app


def __getattr__(name: str):
    if name == "app":  # built only when a server asks for it, so tests need no environment
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
