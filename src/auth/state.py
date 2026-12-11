"""Short-lived in-memory OAuth state. Single-process only: run one server worker."""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional


class TTLStore:
    """Dict with per-entry expiry and a hard size cap."""

    def __init__(self, ttl: timedelta, max_entries: int = 10_000):
        self.ttl = ttl
        self.max_entries = max_entries
        self._data: Dict[str, Dict[str, Any]] = {}

    def _prune(self):
        cutoff = datetime.now(timezone.utc) - self.ttl
        for key in [k for k, v in self._data.items() if v["_created"] < cutoff]:
            del self._data[key]
        while len(self._data) >= self.max_entries:  # oldest first (dicts keep insertion order)
            del self._data[next(iter(self._data))]

    def put(self, key: str, value: Dict[str, Any]):
        self._prune()
        self._data[key] = {**value, "_created": datetime.now(timezone.utc)}

    def pop(self, key: Optional[str]) -> Optional[Dict[str, Any]]:
        """Remove and return a live entry (None if missing or expired)."""
        if not key:
            return None
        entry = self._data.pop(key, None)
        if entry and datetime.now(timezone.utc) - entry["_created"] <= self.ttl:
            return entry
        return None

    def __contains__(self, key: str) -> bool:
        self._prune()
        return key in self._data


# Discord login in progress: our state param -> the client's authorization request
pending_logins = TTLStore(timedelta(minutes=15))
# Consent screen shown: consent id -> request + authenticated user
pending_consents = TTLStore(timedelta(minutes=10))
# Refresh tokens rotated recently. Seeing one again inside this window is a
# benign race (two sessions refreshing at once); after it, it's token theft.
recently_rotated = TTLStore(timedelta(seconds=120))
