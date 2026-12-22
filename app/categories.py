from .text import norm

CATEGORIES = ("dining", "groceries", "gas", "transit", "streaming", "online_shopping", "other")
# Google Places types and everyday words -> our categories.
ALIASES = {
    "dining": "restaurant restaurants food cafe coffee bakery bar meal_takeaway meal_delivery coffee_shop sandwich_shop ice_cream_shop pub",
    "groceries": "grocery grocery_store supermarket",
    "gas": "gas_station fuel",
    "transit": "taxi taxi_stand taxi_service rideshare train_station subway_station bus_station transit_station parking",
    "online_shopping": "online",
}
LOOKUP = {norm(c): c for c in CATEGORIES} | {norm(w): c for c, words in ALIASES.items() for w in words.split()}


def to_category(text: str | None) -> str | None:
    """Accepts our names, everyday words or a Google Places type such as "fast_food_restaurant"."""
    key = norm(text or "")
    return LOOKUP.get(key) or ("dining" if key.endswith(" restaurant") else None)
