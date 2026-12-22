import json
import re
from difflib import get_close_matches
from pathlib import Path

from .models import CardToConfirm, UserCard
from .text import norm

ISSUERS = {
    "american-express": ("american express", "americanexpress", "amex", "am ex"),
    "capital-one": ("capital one", "capitalone", "cap one"),
    "us-bank": ("u s bank", "us bank", "usbank"),
    "chase": ("chase",),
    "citi": ("citibank", "citi"),
    "barclays": ("barclays", "barclaycard"),
}
NOISE = {"card", "credit", "the", "from", "rewards", "consumer", "visa", "mastercard", "signature"}
SHORT = {"plat": "platinum", "pref": "preferred", "bcp": "blue cash preferred", "bce": "blue cash everyday"}


def find_issuer(text: str) -> str | None:
    padded = f" {norm(text)} "
    for slug, names in ISSUERS.items():
        if any(f" {n} " in padded for n in names):
            return slug
    return None


def tidy(text: str, vocabulary: set[str]) -> str:
    """Drop ending digits, expand short forms and fix small typos, one word at a time."""
    text = re.sub(r"[\s.\-*x(#]*\d{2,5}\)?\s*$", "", text, flags=re.I)
    words = []
    for w in norm(text).split():
        w = SHORT.get(w, w)
        if len(w) >= 5 and " " not in w and w not in vocabulary:
            w = next(iter(get_close_matches(w, vocabulary, n=1, cutoff=0.86)), w)
        words.append(w)
    return " ".join(words)


class CardCatalog:
    """Swap this class for DoshSense's own card database; keep resolve() the same."""

    def __init__(self, cards: list[dict]):
        self.cards = {c["id"]: c for c in cards}
        phrases = [a for c in cards for a in c["aliases"]] + [n for names in ISSUERS.values() for n in names]
        self.vocabulary = {w for p in phrases for w in p.split()} | NOISE

    @classmethod
    def from_file(cls, path: Path) -> "CardCatalog":
        return cls(json.loads(path.read_text())["cards"])

    def resolve(self, held: list[UserCard]) -> tuple[list[dict], set[str], list[CardToConfirm], list[str]]:
        matched, issuers, confirm, unknown = {}, set(), [], []
        for h in held:
            text = tidy(h.name, self.vocabulary)
            issuer = find_issuer(text) or find_issuer(h.institution or "")
            if h.confirmed_card_id in self.cards:
                card = self.cards[h.confirmed_card_id]
                matched[card["id"]] = card
                issuers.add(card["issuer"])
                continue
            if issuer:
                issuers.add(issuer)
            # Every leftover word must match, so "Delta SkyMiles Platinum" is never read as Platinum.
            for names in ISSUERS.values():
                for n in names:
                    text = re.sub(rf"\b{n}\b", " ", text)
            key = " ".join(w for w in text.split() if w not in NOISE)
            pool = [c for c in self.cards.values() if issuer in (None, c["issuer"])]
            exact = [c for c in pool if key in c["aliases"]]
            maybe = exact or [c for c in pool if key in c.get("ambiguous_aliases", [])]
            if len(exact) == 1 and issuer:
                matched[exact[0]["id"]] = exact[0]
            elif maybe:
                confirm.append(CardToConfirm(name=h.name, candidates=[{"id": c["id"], "name": c["name"]} for c in maybe]))
            else:
                unknown.append(h.name)
        return list(matched.values()), issuers, confirm, unknown
