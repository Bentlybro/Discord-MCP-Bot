"""Tiny in-memory sliding-window rate limiter (single process)."""
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple


class RateLimiter:
    def __init__(self):
        self._hits: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
        self._last_sweep = time.monotonic()

    def allow(self, bucket: str, key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        if now - self._last_sweep > 300:
            self._sweep(now)
        hits = self._hits[(bucket, key)]
        while hits and now - hits[0] > window:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    def _sweep(self, now: float):
        """Drop idle keys so memory doesn't grow with every IP ever seen."""
        self._last_sweep = now
        for key in [k for k, v in self._hits.items() if not v or now - v[-1] > 3600]:
            del self._hits[key]


# (path prefix, bucket, requests, per seconds) per client IP - first match wins.
# Generous because web clients (claude.ai) call /register and /token from shared
# egress IPs; per-user tool limits live on the tools themselves.
RULES = [
    ("/register", "register", 60, 3600),
    ("/token", "token", 120, 60),
    ("/authorize", "authorize", 60, 60),
    ("/callback", "authorize", 60, 60),
    ("/revoke", "token", 120, 60),
    ("/mcp", "mcp", 600, 60),
]
