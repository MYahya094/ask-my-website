"""In-memory per-client sliding window rate limiter."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable


class SlidingWindowRateLimiter:
    """Allow at most ``limit`` events per ``window_seconds`` for each key.

    Timestamps are kept per key in a deque; old entries are pruned on every check. Idle keys
    are removed periodically so memory stays bounded.
    """

    def __init__(
        self,
        limit: int,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self.limit = limit
        self.window = float(window_seconds)
        self._clock = clock
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._last_sweep = clock()

    def allow(self, key: str) -> bool:
        """Record an event for ``key`` and return True if it is within the limit."""
        now = self._clock()
        with self._lock:
            self._sweep(now)
            bucket = self._events.setdefault(key, deque())
            cutoff = now - self.window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.limit:
                return False
            bucket.append(now)
            return True

    def remaining(self, key: str) -> int:
        """How many more events ``key`` may send in the current window."""
        now = self._clock()
        with self._lock:
            bucket = self._events.get(key)
            if not bucket:
                return self.limit
            cutoff = now - self.window
            live = sum(1 for t in bucket if t > cutoff)
            return max(0, self.limit - live)

    def _sweep(self, now: float) -> None:
        if now - self._last_sweep < self.window:
            return
        cutoff = now - self.window
        for key in [k for k, b in self._events.items() if not b or b[-1] <= cutoff]:
            del self._events[key]
        self._last_sweep = now
