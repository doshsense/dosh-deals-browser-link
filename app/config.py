import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    env: str = "prod"
    api_key: str = ""
    source: str = "none"
    jwks_url: str = ""
    issuer: str = ""
    audience: str = ""
    per_minute: int = 30
    min_gift_discount: float = 5.0
    timeout: float = 2.5

    @classmethod
    def load(cls) -> "Settings":
        g = lambda k, d="": os.environ.get(k, d).strip()
        return cls(
            env=g("DOSH_ENV", "prod"), api_key=g("DOSH_API_KEY"), source=g("DEALS_SOURCE", "none"),
            jwks_url=g("AUTH_JWKS_URL"), issuer=g("AUTH_ISSUER"), audience=g("AUTH_AUDIENCE"),
            per_minute=int(g("REQUESTS_PER_MINUTE", "30")),
            min_gift_discount=float(g("MIN_GIFT_CARD_DISCOUNT_PERCENT", "5")),
            timeout=float(g("SOURCE_TIMEOUT_SECONDS", "2.5")))

    def check(self) -> None:
        login = (self.jwks_url, self.issuer, self.audience)
        if any(login) and not all(login):
            raise RuntimeError("Set AUTH_JWKS_URL, AUTH_ISSUER and AUTH_AUDIENCE together.")
        if self.jwks_url and not self.jwks_url.startswith("https://"):
            raise RuntimeError("AUTH_JWKS_URL must start with https://")
        if self.env != "dev" and not (self.api_key or self.jwks_url):
            raise RuntimeError("Set DOSH_API_KEY or the AUTH_ settings, or DOSH_ENV=dev for local testing.")
        if self.source not in ("none", "sample", "gotcashback"):
            raise RuntimeError("DEALS_SOURCE must be none, sample or gotcashback.")
        if self.source == "sample" and self.env != "dev":
            raise RuntimeError("DEALS_SOURCE=sample is for DOSH_ENV=dev only.")
