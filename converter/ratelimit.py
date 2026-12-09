from collections import deque
from typing import Callable


class RateLimiter:
    """Sliding window: at most `limit` recorded calls per `window_s` for each key."""

    def __init__(self, limit: int, window_s: float, clock: Callable[[], float]):
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self._hits: dict[str, deque[float]] = {}

    def _recent(self, key: str) -> deque[float]:
        hits = self._hits.get(key)
        if hits is None:
            return deque()
        cutoff = self.clock() - self.window_s
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if not hits:
            del self._hits[key]
        return hits

    def check(self, key: str) -> bool:
        """Would one more call be allowed? Records nothing."""
        return len(self._recent(key)) < self.limit

    def record(self, key: str) -> None:
        hits = self._recent(key)
        hits.append(self.clock())
        self._hits[key] = hits

    def allow(self, key: str) -> bool:
        """check + record in one step; only calls that return True are counted."""
        if not self.check(key):
            return False
        self.record(key)
        return True

    def prune(self) -> None:
        for key in list(self._hits):
            self._recent(key)

    def tracked(self) -> int:
        return len(self._hits)
