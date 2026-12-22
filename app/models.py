import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class UserCard(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="Bank and card name, e.g. \"Amex Gold Card\". Never a card number.")
    institution: str | None = Field(None, max_length=80, description="Bank name from Plaid")
    confirmed_card_id: str | None = Field(None, max_length=60, description="Set once the user has confirmed the exact card")

    @field_validator("name")
    @classmethod
    def no_card_numbers(cls, v: str) -> str:
        if re.search(r"(?:\d[ -]?){8,}", v):
            raise ValueError("looks like an account number; send the card name only")
        return v


class DealRequest(BaseModel):
    merchant: str | None = Field(None, max_length=120)
    category: str | None = Field(None, max_length=60, description="dining, groceries, gas... or a Google Places type")
    amount: float | None = Field(None, gt=0, le=100_000, allow_inf_nan=False)
    channel: Literal["in_store", "online"] = "in_store"
    cards: list[UserCard] = Field(default_factory=list, max_length=30,
                                  description='Plain strings such as "Amex Gold Card", or objects with name and institution')
    memberships: list[str] = Field(default_factory=list, max_length=10, description="e.g. Costco, Sam's Club")
    include_card_benefits: bool = Field(False, description="True adds rewards and credits built into the user's cards")
    local_date: date | None = Field(None, description="The user's local date; monthly credits depend on it")

    @field_validator("cards", mode="before")
    @classmethod
    def plain_strings(cls, v):
        return [{"name": c} if isinstance(c, str) else c for c in v] if isinstance(v, list) else v

    @model_validator(mode="after")
    def merchant_or_category(self):
        self.merchant = (self.merchant or "").strip() or None
        self.category = (self.category or "").strip() or None
        if not (self.merchant or self.category):
            raise ValueError("send a merchant, a category, or both")
        return self


class Option(BaseModel):
    type: Literal["card_credit", "card_offer", "gift_card", "portal_cashback", "card_reward"]
    headline: str
    steps: list[str] = []
    percent: float | None = None
    estimated_savings: float | None = None
    certainty: Literal["likely", "check_first"]
    card_id: str | None = None
    pay_now: float | None = None
    leftover_balance: float | None = None
    expires_on: date | None = None
    url: str = Field(description="Always set: where the button goes")
    url_label: str = Field(description="Suggested button text")
    seller: str | None = None
    source: str


class CardToConfirm(BaseModel):
    name: str
    candidates: list[dict[str, str]]


class DealResponse(BaseModel):
    has_deal: bool = Field(description="True when there is a store deal. Card benefits never set this.")
    merchant: str | None
    category: str | None
    recommendation: Option | None = Field(description="Best store deal: gift card, bank offer or online cashback")
    alternatives: list[Option] = Field(description="Other store deals")
    card_benefits: list[Option] = Field(description="Rewards and credits built into the user's cards. Empty unless include_card_benefits is true.")
    cards_to_confirm: list[CardToConfirm]
    notices: list[str]
    attribution: str | None
