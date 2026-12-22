import json
import time
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import DATA, create_app
from app.sources import GotCashbackSource

AMEX = "American Express"
MINE = [{"name": "Platinum Card®", "institution": AMEX}, {"name": "Gold Card", "institution": AMEX}, {"name": "Blue", "institution": AMEX}]
VENTURE = [{"name": "Capital One Venture"}]


@pytest.fixture
def api():
    return TestClient(create_app(Settings(env="dev", source="sample")))


def ask(api, **body):
    r = api.post("/v1/best-deal", json={"local_date": "2026-12-22", "include_card_benefits": True, **body})
    assert r.status_code == 200, r.text
    return r.json()


def all_options(d):
    return ([d["recommendation"], *d["alternatives"]] if d["recommendation"] else []) + d["card_benefits"]


def test_uber_uses_expiring_credit_first(api):
    d = ask(api, merchant="Uber", amount=30, cards=MINE)
    assert d["card_benefits"][0]["headline"] == "You may have $45 in Uber Cash to use by December 31."
    assert d["card_benefits"][0]["estimated_savings"] == 30
    assert d["recommendation"]["headline"].startswith("Save 15%: buy a $50 Uber gift card from Amazon for $42.50")
    assert d["recommendation"]["estimated_savings"] == 4.5
    assert d["recommendation"]["leftover_balance"] == 20


def test_uber_cash_is_smaller_outside_december(api):
    assert "$25 " in ask(api, merchant="Uber", cards=MINE, local_date="2026-11-10")["card_benefits"][0]["headline"]


def test_vague_blue_card_is_asked_about_not_guessed(api):
    d = ask(api, merchant="Uber", amount=30, cards=MINE)
    assert {c["id"] for c in d["cards_to_confirm"][0]["candidates"]} == {"amex-blue-cash-preferred", "amex-blue-cash-everyday"}
    assert not any("Blue" in o["headline"] for o in all_options(d))
    d = ask(api, merchant="Uber", amount=30, cards=[{"name": "Blue", "institution": AMEX, "confirmed_card_id": "amex-blue-cash-preferred"}])
    assert not d["cards_to_confirm"]
    assert any(o["percent"] == 3 and o["card_id"] == "amex-blue-cash-preferred" for o in all_options(d))


@pytest.mark.parametrize("name", ["Delta SkyMiles Platinum Card", "Business Platinum Card", "Hilton Honors Card"])
def test_similar_cards_are_not_confused(api, name):
    d = ask(api, merchant="Uber", cards=[{"name": name, "institution": AMEX}])
    assert not any(o["card_id"] or o["type"] == "card_credit" for o in all_options(d))
    assert "1 card(s)" in " ".join(d["notices"])


def test_card_without_bank_needs_confirming(api):
    assert ask(api, merchant="Uber", cards=[{"name": "Platinum Card"}])["cards_to_confirm"]


def test_subway_right_sized_card_and_no_senior_subway(api):
    d = ask(api, merchant="Subway #1234", amount=12, channel="online")
    assert "$15 Subway gift card from CardDepot.com for $12." in d["recommendation"]["headline"]
    assert d["recommendation"]["estimated_savings"] == 2.4 and d["recommendation"]["leftover_balance"] == 3
    assert any("DoorDash" in o["headline"] and o["estimated_savings"] == 1.2 for o in d["alternatives"])
    text = json.dumps(d)
    assert "Price.com" not in text and "Costco" not in text


def test_small_discounts_are_hidden(api):
    # CardCenter sells a $20 card at 18.5% off and a $10 card at 2.3% off.
    heads = [o["headline"] for o in all_options(ask(api, merchant="Subway", amount=12)) if "CardCenter" in o["headline"]]
    assert len(heads) == 1 and "18.5%" in heads[0]


def test_warehouse_cards_only_for_members(api):
    assert "Costco" not in json.dumps(ask(api, merchant="Subway", amount=80))
    assert "Costco" in ask(api, merchant="Subway", amount=80, memberships=["Costco"])["recommendation"]["headline"]


def test_mcdonalds_offer_only_for_that_banks_card(api):
    assert ask(api, merchant="McDonald’s", amount=15)["recommendation"] is None
    d = ask(api, merchant="McDonald’s", amount=15, cards=VENTURE)
    assert d["recommendation"]["type"] == "card_offer" and d["recommendation"]["estimated_savings"] == 1.5
    assert "in-store" in d["recommendation"]["url"] and d["recommendation"]["certainty"] == "check_first"
    d = ask(api, merchant="McDonald's", amount=15, cards=MINE[1:2])
    assert d["recommendation"] is None and d["card_benefits"][0]["percent"] == 4


def test_unclear_flat_cashback_is_never_shown(api):
    d = ask(api, merchant="Uber", amount=30, channel="online")
    assert "TopCashback" not in json.dumps(d["alternatives"]) and any("unclear" in n for n in d["notices"])


def test_unknown_merchant_still_answers(api):
    d = ask(api, merchant="Joe's Deli", category="dining", amount=20, cards=MINE[:2])
    assert d["card_benefits"][0]["card_id"] == "amex-gold" and d["card_benefits"][0]["estimated_savings"] == 0.8


def test_card_numbers_are_rejected_and_not_echoed(api):
    r = api.post("/v1/best-deal", json={"merchant": "Uber", "cards": [{"name": "Gold 4111 1111 1111 1111"}]})
    assert r.status_code == 422 and "4111" not in r.text


@pytest.mark.parametrize("body", [{}, {"merchant": ""}, {"merchant": "x", "amount": 0}, {"merchant": "x", "amount": -5}])
def test_bad_requests(api, body):
    assert api.post("/v1/best-deal", json=body).status_code == 422


def test_api_key():
    api = TestClient(create_app(Settings(api_key="k1")))
    assert api.post("/v1/best-deal", json={"merchant": "Uber"}).status_code == 401
    assert api.post("/v1/best-deal", json={"merchant": "Uber"}, headers={"X-API-Key": "k1"}).status_code == 200


@pytest.mark.parametrize("s", [Settings(), Settings(api_key="k", source="sample"), Settings(api_key="k", source="x"), Settings(api_key="k", jwks_url="https://x.test"),
                               Settings(jwks_url="http://x.test", issuer="i", audience="a")])
def test_unsafe_setups_refuse_to_start(s):
    with pytest.raises(RuntimeError):
        create_app(s)


def live(handler):
    s = Settings(env="dev", source="gotcashback")
    return TestClient(create_app(s, GotCashbackSource(1, httpx.MockTransport(handler))))


def test_live_format():
    data, seen = json.loads((DATA / "sample_deals.json").read_text())["mcdonalds"], []

    def handler(r):
        seen.append(r.url.raw_path.decode())
        kind = "gift_cards" if "giftcards" in r.url.path else "card_offers" if "creditcards" in r.url.path else "cashback"
        return httpx.Response(200, json=data[kind])
    d = ask(live(handler), merchant="McDonald's", amount=15, cards=VENTURE)
    assert d["recommendation"]["type"] == "card_offer" and d["attribution"] == "Deals from GotCashback.com"
    assert len(seen) == 3 and all("country_code=us" in p for p in seen)


@pytest.mark.parametrize("reply", [httpx.Response(500), httpx.Response(200, text="not json"), httpx.Response(200, json={"a": 1}), None])
def test_source_failure_falls_back_to_cards(reply):
    def handler(r):
        if reply is None:
            raise httpx.ConnectTimeout("slow")
        return reply
    d = ask(live(handler), merchant="McDonald's", amount=15, cards=MINE[1:2])
    assert d["card_benefits"][0]["card_id"] == "amex-gold" and any("couldn't be checked" in n for n in d["notices"])


def test_incomplete_live_rows_are_skipped():
    row = {"name": "Subway", "gift_cards": [{}, {"seller": None, "value": 10}], "offers": [{"kind": "issuer_offer", "issuer": {"slug": "capital-one"}}],
           "cashback_rates": [{}]}
    d = ask(live(lambda r: httpx.Response(200, json=[row])), merchant="Subway", amount=15, cards=VENTURE, channel="online")
    assert not d["has_deal"] and d["card_benefits"]


@pytest.mark.parametrize("category", ["dining", "restaurant", "fast_food_restaurant", "Coffee Shop"])
def test_category_only(api, category):
    d = ask(api, category=category, amount=20, cards=MINE)
    assert d["merchant"] is None and d["category"] == "dining" and not d["has_deal"] and d["recommendation"] is None
    assert d["card_benefits"][0]["card_id"] == "amex-gold" and d["card_benefits"][0]["estimated_savings"] == 0.8
    credit = next(o for o in d["card_benefits"] if "dining credit" in o["headline"])
    assert "at Grubhub, Buffalo Wild Wings, Five Guys" in credit["headline"] and credit["estimated_savings"] is None


def test_category_only_never_calls_the_deal_source():
    def handler(r):
        raise AssertionError("should not be called")
    assert ask(live(handler), category="gas", cards=MINE)["card_benefits"]


def test_has_deal_is_false_for_plain_rewards(api):
    assert ask(api, merchant="McDonald's", amount=15, cards=MINE)["has_deal"] is False
    assert ask(api, merchant="Subway", amount=12)["has_deal"] is True
    d = ask(api, category="made up thing")
    assert d["has_deal"] is False and d["recommendation"] is None


def test_blank_merchant_and_category(api):
    assert api.post("/v1/best-deal", json={"merchant": " ", "category": ""}).status_code == 422


def test_checked_alias_finds_renamed_merchant():
    rows = [{"name": "Dunkin' Donuts", "gift_cards": [{"seller": "DoorDash", "type": "eGift Card", "value": 25, "price": 22.5, "url": "https://www.gotcashback.com/x"}]},
            {"name": "Dunkin Fake", "gift_cards": [{"seller": "Nope", "type": "eGift Card", "value": 25, "price": 5, "url": "https://www.gotcashback.com/x"}]}]
    d = ask(live(lambda r: httpx.Response(200, json=rows)), merchant="Dunkin'")
    assert "DoorDash" in d["recommendation"]["headline"] and "Nope" not in json.dumps(d)


def test_gift_cards_do_not_crowd_out_other_options():
    gifts = [{"seller": s, "type": "eGift Card", "value": 20, "price": p, "url": "https://www.gotcashback.com/x"} for s, p in
             [("A", 15), ("A", 15.5), ("B", 16), ("C", 17), ("D", 17.5)]]
    d = ask(live(lambda r: httpx.Response(200, json=[{"name": "Subway", "gift_cards": gifts}])), merchant="Subway", cards=MINE[:2])
    assert [o["seller"] for o in all_options(d)] == ["A", "B", "C", None, None]


def login_api(per_minute=30):
    good, bad = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    keys = SimpleNamespace(get_signing_key_from_jwt=lambda t: SimpleNamespace(key=good.public_key()))
    s = Settings(api_key="k1", jwks_url="https://login.test/jwks", issuer="dosh", audience="app", per_minute=per_minute)
    api = TestClient(create_app(s, keys=keys))

    def call(key=good, **claims):
        body = {"sub": "u1", "iss": "dosh", "aud": "app", "exp": time.time() + 60, **claims}
        token = jwt.encode({k: v for k, v in body.items() if v is not None}, key, algorithm="ES256")
        return api.post("/v1/best-deal", json={"merchant": "Uber"}, headers={"Authorization": f"Bearer {token}"}).status_code
    return api, call, bad


def test_user_login_is_checked():
    api, call, bad = login_api()
    assert call() == 200
    assert {call(bad), call(iss="other"), call(aud="other"), call(exp=time.time() - 60), call(exp=None), call(sub=None)} == {401}
    for headers in ({}, {"Authorization": "Bearer junk"}, {"X-API-Key": "wrong"}):
        assert api.post("/v1/best-deal", json={"merchant": "Uber"}, headers=headers).status_code == 401


def test_limit_is_per_user():
    _, call, _ = login_api(per_minute=2)
    assert [call(), call(), call(), call(sub="u2")] == [200, 200, 429, 200]


def cards_used(d):
    return {o["card_id"] for o in all_options(d) if o["type"] == "card_reward"}


@pytest.mark.parametrize("text,card", [
    ("amex gold card", "amex-gold"), ("American Express Gold Card", "amex-gold"), ("AMERICAN EXPRESS® GOLD", "amex-gold"),
    ("Gold Card from American Express", "amex-gold"), ("Gold Amex", "amex-gold"), ("Amex Gold Card ...1005", "amex-gold"),
    ("American Express American Express Gold Card", "amex-gold"), ("AmericanExpress Gold", "amex-gold"), ("Amercan Express Gold Card", "amex-gold"),
    ("amex plat", "amex-platinum"), ("American Express Platnum Card", "amex-platinum"), ("Amex BCP", "amex-blue-cash-preferred"),
    ("Amex Blue Cash Everyday Card", "amex-blue-cash-everyday"), ("Cap One Venture Visa Signature", "capital-one-venture"), ("amex-gold", "amex-gold")])
def test_one_string_cards(api, text, card):
    assert cards_used(ask(api, category="other", cards=[text])) == {card}


@pytest.mark.parametrize("text", ["Amex Delta Platinum", "Amex Business Gold", "Delta SkyMiles Gold American Express Card", "Capital One VentureOne",
                                  "Capital One Venture X", "Capital One Platinum", "Chase Gold", "CREDIT CARD", "Amex", "Amex Rose Gold", "Amex Golf"])
def test_different_cards_never_match(api, text):
    assert cards_used(ask(api, category="other", cards=[text])) == set()


@pytest.mark.parametrize("text", ["Gold Card", "Amex Blue", "Amex Blue Cash"])
def test_unclear_strings_ask(api, text):
    d = ask(api, category="other", cards=[text])
    assert cards_used(d) == set() and d["cards_to_confirm"][0]["name"] == text


@pytest.mark.parametrize("body", [{"merchant": "Uber"}, {"merchant": "Uber", "channel": "online"}, {"merchant": "Subway"}, {"merchant": "McDonald's"},
                                  {"merchant": "Dunkin'"}, {"category": "restaurant"}, {"category": "gas"}])
def test_every_option_has_a_link(api, body):
    options = all_options(ask(api, **body, cards=["Amex Gold", "Amex Platinum", "Amex Blue Cash Everyday", "Amex BCP", "Capital One Venture"]))
    assert options and all(o["url"].startswith("https://") and o["url_label"] for o in options)


@pytest.mark.parametrize("url", [None, "", "http://www.gotcashback.com/x", "https://evil.test/x", "https://www.gotcashback.com.evil.test/x", 5])
def test_deals_without_a_safe_link_are_dropped(url):
    row = {"name": "Subway", "gift_cards": [{"seller": "A", "type": "eGift Card", "value": 20, "price": 10, "url": url}]}
    assert ask(live(lambda r: httpx.Response(200, json=[row])), merchant="Subway")["has_deal"] is False


def test_card_benefits_stay_out_of_deals(api):
    benefits = {"card_reward", "card_credit"}
    for m in ("Uber", "Subway", "McDonald's"):
        d = ask(api, merchant=m, cards=["Amex Gold", "Amex Platinum", "Capital One Venture"])
        deals = [d["recommendation"], *d["alternatives"]]
        assert d["has_deal"] and not benefits & {o["type"] for o in deals}
        assert d["card_benefits"] and {o["type"] for o in d["card_benefits"]} <= benefits


def test_bank_offer_works_for_cards_not_in_our_database(api):
    d = ask(api, merchant="McDonald's", cards=["Capital One Savor"])
    assert d["recommendation"]["type"] == "card_offer" and not d["card_benefits"]


def test_card_benefits_are_off_by_default(api):
    cards = ["Amex Gold", "Amex Blue", "Capital One Venture", "Some Unknown Card"]
    for merchant in ("Uber", "McDonald's"):
        body = {"merchant": merchant, "cards": cards, "local_date": "2026-12-22"}
        off = api.post("/v1/best-deal", json=body).json()
        on = api.post("/v1/best-deal", json={**body, "include_card_benefits": True}).json()
        assert off["card_benefits"] == [] and off["cards_to_confirm"] == [] and off["notices"] == []
        assert on["card_benefits"] and on["cards_to_confirm"]
        assert off["recommendation"] == on["recommendation"] and off["alternatives"] == on["alternatives"]


def test_category_only_with_benefits_off_is_empty(api):
    d = api.post("/v1/best-deal", json={"category": "gas", "cards": ["Amex Gold"]}).json()
    assert d["has_deal"] is False and d["recommendation"] is None and d["card_benefits"] == []


def test_browser_link():
    api = TestClient(create_app(Settings(api_key="k1")))
    r = api.get("/try?merchant=Uber")
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
    assert api.get("/try?merchant=Uber", auth=("me", "wrong")).status_code == 401
    assert api.get("/try?merchant=Uber", headers={"Authorization": "Basic !!"}).status_code == 401
    assert api.get("/try?merchant=Uber", auth=("me", "k1")).status_code == 200
    assert api.get("/try", auth=("me", "k1")).status_code == 422
    r = api.get("/try?merchant=Uber&cards=Gold 4111 1111 1111 1111", auth=("me", "k1"))
    assert r.status_code == 422 and "4111" not in r.text
    # The browser password does not open the app's endpoint.
    assert api.post("/v1/best-deal", json={"merchant": "Uber"}, auth=("me", "k1")).status_code == 401


def test_browser_link_matches_the_api(api):
    link = api.get("/try?merchant=McDonald's&cards=Amex Gold Card, Capital One Venture").json()
    post = api.post("/v1/best-deal", json={"merchant": "McDonald's", "cards": ["Amex Gold Card", "Capital One Venture"]}).json()
    assert link == post and link["has_deal"]


def test_browser_link_needs_a_key_when_only_login_is_set():
    s = Settings(jwks_url="https://login.test/jwks", issuer="dosh", audience="app")
    assert TestClient(create_app(s, keys=SimpleNamespace())).get("/try?merchant=Uber", auth=("me", "")).status_code == 401
