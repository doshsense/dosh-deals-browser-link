import base64
import hmac
import time
from collections import defaultdict, deque

import jwt
from fastapi import Header, HTTPException

from .config import Settings


class Auth:
    """Accepts a signed-in user's token (from the app) or the server key (from your backend)."""

    def __init__(self, s: Settings, keys=None):
        self.s = s
        self.keys = keys or (jwt.PyJWKClient(s.jwks_url, timeout=5) if s.jwks_url else None)
        self.calls: dict[str, deque] = defaultdict(deque)

    def __call__(self, x_api_key: str = Header(""), authorization: str = Header("")) -> None:
        if self.s.api_key and x_api_key and hmac.compare_digest(x_api_key.encode(), self.s.api_key.encode()):
            return
        if self.keys and authorization.lower().startswith("bearer "):
            self.limit(self.user(authorization[7:].strip()))
            return
        if self.s.env == "dev":
            return
        raise HTTPException(401, "Sign-in required")

    def browser(self, authorization: str = Header("")) -> None:
        """For links opened in a browser: it asks for a password, which is the server key."""
        if self.s.env == "dev" and not self.s.api_key:
            return
        kind, _, value = authorization.partition(" ")
        try:
            given = base64.b64decode(value).partition(b":")[2] if kind.lower() == "basic" else b""
        except ValueError:
            given = b""
        if not (self.s.api_key and given and hmac.compare_digest(given, self.s.api_key.encode())):
            raise HTTPException(401, "Enter the API key as the password", headers={"WWW-Authenticate": 'Basic realm="DoshSense Deals"'})

    def user(self, token: str) -> str:
        try:
            key = self.keys.get_signing_key_from_jwt(token).key
            return jwt.decode(token, key, algorithms=["RS256", "ES256"], issuer=self.s.issuer, audience=self.s.audience,
                              options={"require": ["exp", "sub"]})["sub"]
        except jwt.PyJWKClientConnectionError as e:
            raise HTTPException(503, "Sign-in check is unavailable") from e
        except jwt.PyJWTError as e:
            raise HTTPException(401, "Invalid or expired sign-in") from e

    def limit(self, user: str) -> None:
        # In memory, so it counts per running instance.
        now = time.monotonic()
        if len(self.calls) > 10_000:
            self.calls = defaultdict(deque, {u: q for u, q in self.calls.items() if q and now - q[-1] < 60})
        q = self.calls[user]
        while q and now - q[0] >= 60:
            q.popleft()
        if len(q) >= self.s.per_minute:
            raise HTTPException(429, "Too many requests", headers={"Retry-After": "60"})
        q.append(now)
