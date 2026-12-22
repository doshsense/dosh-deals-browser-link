# DoshSense Deals API (v0.1)

A background service with no screens of its own. DoshSense calls it when the user taps to spend, then shows the result in its own UI.

Send a merchant, a category, or both, plus the user's card names. The response has two separate parts:

- **`recommendation` and `alternatives`:** store deals only (gift cards, bank offers, online cashback). `has_deal` is true only when there is one.
- **`card_benefits`:** rewards and credits built into the user's cards, such as 4x on groceries. Off by default: the list is empty unless the request has `"include_card_benefits": true`.

A category without a merchant finds no store deals, only card benefits when they are turned on, because the source's category lists are too noisy. Send both when you can.

`flutter/deals_client.dart` is a ready-made client. It returns null on any failure, so spending is never blocked.

## Run it

    pip install -r requirements-dev.txt
    DOSH_ENV=dev DEALS_SOURCE=sample uvicorn app.main:app --reload

Try requests at http://localhost:8000/docs, or:

    curl -s localhost:8000/v1/best-deal -H 'Content-Type: application/json' -d '{
      "merchant": "Uber", "amount": 30, "local_date": "2026-12-22",
      "cards": ["American Express Platinum Card", "Amex Gold Card", "Amex Blue"]}'

Run the tests with `python -m pytest`.

## Deploy to Render

1. Put these files at the top level of a private GitHub repo.
2. In Render, choose New > Blueprint and pick the repo. Render reads `render.yaml`.
3. For the first test, leave the three `AUTH_` values blank. Only calls with the server key will work.
4. When it is live, open `https://YOUR-SERVICE.onrender.com/health`. It should show `"status":"ok"`.
5. Copy `DOSH_API_KEY` from the service's Environment page and test:

        curl -s https://YOUR-SERVICE.onrender.com/v1/best-deal \
          -H "X-API-Key: YOUR_KEY" -H "Content-Type: application/json" \
          -d '{"merchant": "Subway", "category": "restaurant"}'

6. To let the app call it directly, set `AUTH_JWKS_URL`, `AUTH_ISSUER` and `AUTH_AUDIENCE` from your login provider. The app then sends the user's token and needs no key. Tokens must be signed with RS256 or ES256.

Free Render services sleep after 15 minutes without traffic and take about a minute to wake, which is longer than the app waits. Use a paid plan for real users.

## Try it from a browser

Open `https://YOUR-SERVICE.onrender.com/try?merchant=Subway&cards=Amex Gold Card,Capital One Venture`. When the browser asks you to sign in, type anything as the username and `DOSH_API_KEY` as the password. Never put the key in the address. This is for testing; the app uses `POST /v1/best-deal`.

## How it decides

1. Card rewards and credits are kept out of the deals and listed in `card_benefits`.
2. Store deals are ranked by dollars saved on this purchase, or by percent if no amount is sent.
3. Gift cards must save at least 5% and fit the purchase: at most twice the amount, or $50 if no amount is sent.
4. Warehouse-club gift cards show only if `memberships` includes that club.
5. Bank offers show only if the user has a card from that bank.
6. Flat-dollar and "up to" cashback is left out because its conditions are unclear.
7. Merchant names must match exactly after punctuation and store numbers are removed. If the deal source uses a different name, add it to `data/merchant_aliases.json`, as done for Dunkin'.
8. With card benefits on, a vague card name such as "Blue" is returned in `cards_to_confirm`. It never blocks a result. Settle it once in DoshSense's card settings, then send the full name, such as "Amex Blue Cash Preferred".

At most three gift cards are returned, one per seller. Savings from different options are not added together. Every option has a `url` and a suggested button label, `url_label`. Store deals without a secure GotCashback link are dropped.

## Card names

Send one string per card with the bank and card name, e.g. `"Amex Gold Card"`. With Plaid, join the institution name and account name; repeats are fine.

Case, symbols, word order around the bank name, common short forms, small typos and ending digits are handled. Every remaining word must match, so "Amex Delta Platinum" is never treated as "Amex Platinum". A name with no bank, such as "Gold Card", is returned for confirmation. Add names in `data/cards.json` under `aliases`.

## Before launch

- **Card data:** `data/cards.json` has five starter cards. Each card and credit needs a `url`. It only feeds `card_benefits`, so you can skip it while `include_card_benefits` is off. Bank offers need just the bank name. Annual spending caps are not tracked.
- **GotCashback:** `DEALS_SOURCE=gotcashback` turns on live lookups. Their general terms describe personal, non-commercial use, so confirm your use with them before public launch. Results are not stored. Show the attribution and links in the app.
- **Security:** the app signs in with the user's token. Keep `DOSH_API_KEY` on servers. Each user is limited to 30 requests a minute per running instance.
- **Privacy:** send card names only. Requests containing long card-like numbers in a card name are rejected.
- **Category:** send dining, groceries, gas, transit, streaming, online_shopping or other. Common Google Places types also work, such as `fast_food_restaurant`; extend the list in `app/categories.py`.

## Settings

See `.env.example`. `DEALS_SOURCE` is `none` (card rewards only), `sample` (saved test data, dev only) or `gotcashback` (live).
