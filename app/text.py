import re
import unicodedata


def norm(s: str) -> str:
    """Lowercase, no accents or punctuation: "McDonald's" -> "mcdonalds"."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"['\u2019\u00ae\u2122]", "", s).replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def merchant_name(s: str) -> str:
    """Drop a trailing store number: "Subway #1234" -> "Subway"."""
    return re.sub(r"\s*(?:#|store\s+#?|no\.\s*)\d+\s*$", "", s.strip(), flags=re.I) or s.strip()
