from calendar import monthrange
from datetime import date
from urllib.parse import urlsplit

from .cards import find_issuer
from .models import DealRequest, Option
from .text import norm

MEMBER_ONLY = {"costco", "sams club", "bjs wholesale club"}
MERCHANT_CATEGORIES = {"uber": "transit", "lyft": "transit", "subway": "dining", "mcdonalds": "dining", "uber eats": "dining"}


def money(v: float) -> str:
    return f"${v:,.0f}" if v == int(v) else f"${v:,.2f}"


def places(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def good_link(url) -> bool:
    """A deal is only shown if its link is a secure GotCashback page."""
    u = urlsplit(url) if isinstance(url, str) else None
    return bool(u and u.scheme == "https" and u.hostname in ("www.gotcashback.com", "gotcashback.com"))


def pct(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".") + "%"


def save(amount: float | None, percent: float) -> float | None:
    return None if amount is None else round(amount * percent / 100, 2)


def card_percent(card: dict, category: str | None) -> float:
    return card["rates"].get(category, card["base_rate"]) * card["point_value_cents"]


def credit_options(req: DealRequest, cards: list[dict], merchant: str | None, category: str | None, today: date) -> list[Option]:
    programs: dict[str, dict] = {}
    for c in cards:
        for cr in c["credits"]:
            hit = norm(merchant) in {norm(m) for m in cr["merchants"]} if merchant else cr["category"] == category
            if hit:
                p = programs.setdefault(cr["program"], {"total": 0, "cards": [], "steps": [], "where": cr["merchants"], "url": cr["url"]})
                p["total"] += cr.get("by_month", {}).get(str(today.month), cr["monthly"])
                p["cards"].append(c)
                if cr["setup"] not in p["steps"]:
                    p["steps"].append(cr["setup"])
    end = today.replace(day=monthrange(today.year, today.month)[1])
    return [Option(
        type="card_credit",
        headline=f"You may have {money(p['total'])} in {name} to use{'' if merchant else ' at ' + places(p['where'])} by {end:%B} {end.day}.",
        steps=[f"Check your {name} balance; we can't see what you've already used.", *p["steps"]],
        estimated_savings=None if req.amount is None or not merchant else round(min(req.amount, p["total"]), 2),
        certainty="check_first", expires_on=end, url=p["url"], url_label="How to use it", source="DoshSense card database",
        card_id=p["cards"][0]["id"] if len(p["cards"]) == 1 else None,
    ) for name, p in programs.items()]


def gift_options(req: DealRequest, store: dict, min_discount: float) -> tuple[list[Option], int]:
    options, member_skipped = [], 0
    members = {norm(m) for m in req.memberships}
    for g in store.get("gift_cards") or []:
        if not (g.get("seller") and good_link(g.get("url"))):
            continue
        if req.channel == "in_store" and "physical" in (g.get("type") or "").lower():
            continue  # cannot be bought and used on the spot
        if g.get("value"):
            face, price = g["value"], g.get("price")
            if not price:
                continue
            discount = (1 - price / face) * 100
        elif g.get("value_from") and g.get("value_to") and g.get("price_from") and g.get("price_to"):
            # Range listings carry no discount field, so work it out from the prices.
            discount = (1 - max(g["price_from"] / g["value_from"], g["price_to"] / g["value_to"])) * 100
            face = min(max(req.amount or 25, g["value_from"]), g["value_to"])
            price = face * (1 - discount / 100)
        else:
            continue
        if discount + 1e-9 < min_discount or face > (2 * req.amount if req.amount else 50):
            continue
        if norm(g["seller"]) in MEMBER_ONLY and norm(g["seller"]) not in members:
            member_skipped += 1
            continue
        used = min(face, req.amount) if req.amount else None
        options.append(Option(
            type="gift_card",
            headline=f"Save {pct(discount)}: buy a {money(round(face, 2))} {store['name']} gift card from {g['seller']} for {money(round(price, 2))}.",
            steps=["Buy the digital gift card before you pay.", "Check it has arrived, then pay with it."],
            percent=round(discount, 2), estimated_savings=save(used, discount), certainty="likely",
            pay_now=round(price, 2), leftover_balance=None if used is None else round(face - used, 2),
            url=g["url"], url_label="Buy gift card", seller=g["seller"], source="GotCashback"))
    return options, member_skipped


def offer_options(req: DealRequest, store: dict, issuers: set[str]) -> list[Option]:
    options = []
    for o in store.get("offers") or []:
        issuer = (o.get("issuer") or {}).get("slug")
        if o.get("kind") != "issuer_offer" or issuer not in issuers or o.get("up_to"):
            continue
        if bool(o.get("in_store")) != (req.channel == "in_store") or not (o.get("rate_percent") and good_link(o.get("url"))):
            continue
        name, rate = o["issuer"]["name"], o["rate_percent"]
        options.append(Option(
            type="card_offer", headline=f"Get {pct(rate)} back with a {name} offer on your {name} card.",
            steps=[f"Open your {name} app and add the offer before you pay.",
                   "If it isn't there, your card may not be eligible.", f"Pay with that {name} card."],
            percent=rate, estimated_savings=save(req.amount, rate), certainty="check_first",
            url=o["url"], url_label="Activate offer", source="GotCashback"))
    return options


def portal_options(req: DealRequest, store: dict) -> tuple[list[Option], bool]:
    if req.channel != "online":
        return [], False
    options, unclear = [], False
    for r in store.get("cashback_rates") or []:
        if not (r.get("portal") and r.get("rate") and good_link(r.get("url"))) or r.get("location") != "online" or find_issuer(r["portal"].replace("CapitalOne", "Capital One")):
            continue
        if r.get("type") != "percent" or r.get("upto"):
            unclear = True  # flat amounts are often for new customers only
            continue
        options.append(Option(
            type="portal_cashback", headline=f"Get {pct(r['rate'])} cashback by starting at {r['portal']}.",
            steps=[f"Open the {r['portal']} link first.", "Complete your order in the same session."],
            percent=r["rate"], estimated_savings=save(req.amount, r["rate"]), certainty="check_first",
            url=r["url"], url_label="Start here for cashback", source="GotCashback"))
    return options, unclear


def reward_options(req: DealRequest, cards: list[dict], category: str | None) -> list[Option]:
    options = []
    for c in cards:
        p = card_percent(c, category)
        options.append(Option(
            type="card_reward", headline=f"Pay with your {c['name']} to earn about {pct(p)}.",
            percent=p, estimated_savings=save(req.amount, p), certainty="likely",
            card_id=c["id"], url=c["url"], url_label="Card details", source="DoshSense card database"))
    return options


def best_deal(req: DealRequest, merchant: str | None, category: str | None, cards: list[dict], issuers: set[str], deals: dict,
              min_discount: float, today: date) -> tuple[list[Option], list[Option], list[str]]:
    gifts, skipped = gift_options(req, deals.get("gift_cards", {}), min_discount)
    portals, unclear = portal_options(req, deals.get("cashback", {}))
    ranked = [*gifts, *offer_options(req, deals.get("card_offers", {}), issuers), *portals]
    # Rank on this purchase in dollars when the amount is known, otherwise on percent.
    ranked.sort(key=lambda o: (-(o.estimated_savings if req.amount else o.percent), o.leftover_balance or 0))
    # At most three gift cards, one per seller, so bank offers stay visible.
    sellers, kept = set(), []
    for o in ranked:
        if o.type == "gift_card":
            if o.seller in sellers or len(sellers) == 3:
                continue
            sellers.add(o.seller)
        kept.append(o)
    ranked = kept
    rewards = sorted(reward_options(req, cards, category), key=lambda o: -o.percent)
    credits = credit_options(req, cards, merchant, category, today)
    # At a known merchant, credits come first because they expire. For a category alone,
    # we don't know the store takes them, so they follow the best card.
    benefits = [*credits, *rewards] if merchant else [*rewards[:1], *credits, *rewards[1:]]
    notices = []
    if category is None and cards:
        notices.append("The category is unknown, so card benefits use each card's base rate.")
    if skipped:
        notices.append("Warehouse-club gift cards were left out because no membership was listed.")
    if unclear:
        notices.append("Some cashback offers were left out because their conditions are unclear.")
    return ranked, benefits, notices
