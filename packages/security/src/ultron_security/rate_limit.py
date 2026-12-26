"""Thread-safe sliding-window rate limiter for API, broker, and LLM calls."""

import time
from collections import OrderedDict, deque
from collections.abc import Callable
from threading import Lock


class SlidingWindowRateLimiter:
    """Tracks timestamps per key in a bounded sliding window with LRU key eviction."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: float,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests <= 0 or window_seconds <= 0:
            raise ValueError("max_requests and window_seconds must be positive")
        if max_keys <= 0:
            raise ValueError("max_keys must be positive")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._clock = clock
        self._lock = Lock()
        self._events: OrderedDict[str, deque[float]] = OrderedDict()

    def _evict_expired_keys_locked(self, cutoff: float) -> None:
        expired_keys = [
            k
            for k, bucket in self._events.items()
            if not bucket or bucket[-1] <= cutoff
        ]
        for k in expired_keys:
            self._events.pop(k, None)

    def allow(self, key: str = "default") -> bool:
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._events.get(key)
            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if not bucket:
                    self._events.pop(key, None)
                    bucket = None
            if bucket is None:
                if len(self._events) >= self.max_keys:
                    self._evict_expired_keys_locked(cutoff)
                while len(self._events) >= self.max_keys:
                    self._events.popitem(last=False)
                bucket = deque()
                self._events[key] = bucket
            else:
                self._events.move_to_end(key)

            if len(bucket) >= self.max_requests:
                return False
            bucket.append(now)
            return True

    def remaining(self, key: str = "default") -> int:
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._events.get(key)
            if bucket is None:
                return self.max_requests
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                self._events.pop(key, None)
                return self.max_requests
            self._events.move_to_end(key)
            return max(0, self.max_requests - len(bucket))

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(key, None)
