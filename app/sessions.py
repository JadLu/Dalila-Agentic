"""Anonymous sessions and abuse limits.

Dalila users never log in, yet one user must never read another's
conversations. On first use the extension asks for a session (POST
/api/session): the server returns a random 256-bit secret, signed with
SESSION_PEPPER, once. The extension keeps it in chrome.storage.local and sends
it with every request (X-Dalila-Session). Threads are namespaced by an owner key
derived from the secret, so a thread is reachable only with the secret that
created it; guessing a thread id is useless.

Nothing about a session is stored server-side: the signature proves the server
issued it, and the owner key is recomputed on every request. Losing the secret
(cleared extension data, another browser) loses access to its history; there is
no account to recover it from. Rotating SESSION_PEPPER ends every session.
"""

import hashlib
import hmac
import logging
import secrets
import threading
import time
from collections import deque

from app.config import ON_RAILWAY, SESSION_PEPPER

log = logging.getLogger("uvicorn.error")

VERSION = "s1"
# Local runs without a pepper still get working (but forgeable-by-the-operator)
# sessions; Railway refuses to start without one (server lifespan).
_DEV_PEPPER = "dalila-local-dev-only"


def _pepper() -> bytes:
    return (SESSION_PEPPER or _DEV_PEPPER).encode()


def _mac(purpose: str, raw: str) -> str:
    return hmac.new(_pepper(), f"{purpose}:{raw}".encode(), hashlib.sha256).hexdigest()[:32]


def issue() -> str:
    raw = secrets.token_urlsafe(32)
    return f"{VERSION}.{raw}.{_mac('sig', raw)}"


def owner_key(token: str | None) -> str | None:
    """The owner key of a valid session token, or None."""
    parts = (token or "").split(".")
    if len(parts) != 3 or parts[0] != VERSION or not 40 <= len(parts[1]) <= 64:
        return None
    if not hmac.compare_digest(parts[2], _mac("sig", parts[1])):
        return None
    return _mac("owner", parts[1])


class RateLimiter:
    """Sliding-window counter per key, in memory (one process)."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()
        self._swept = time.monotonic()

    def allow(self, key: str) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            if now - self._swept > self.window:  # forget idle keys
                self._hits = {k: q for k, q in self._hits.items() if q and now - q[-1] < self.window}
                self._swept = now
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True


def client_ip(headers, peer: str | None) -> str:
    """The caller's address. Behind Railway's proxy the peer is the proxy, and
    the address it saw is the last X-Forwarded-For entry (entries before it are
    whatever the client sent, so they are never trusted)."""
    if ON_RAILWAY:
        forwarded = [p.strip() for p in (headers.get("x-forwarded-for") or "").split(",") if p.strip()]
        if forwarded:
            return forwarded[-1]
    return peer or "unknown"
