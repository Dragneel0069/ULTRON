"""CachePubSub protocol with InMemory and Redis implementations + safe fallback."""

import time
from collections import defaultdict, deque
from collections.abc import Callable
from threading import Lock
from typing import Protocol, cast, runtime_checkable

import redis


@runtime_checkable
class CachePubSub(Protocol):
    backend_name: str

    def is_connected(self) -> bool: ...
    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str, *, ttl_seconds: int | None = None) -> None: ...
    def delete(self, key: str) -> None: ...
    def publish(self, channel: str, message: str) -> int: ...
    def subscribe(self, channel: str, handler: Callable[[str, str], None]) -> None: ...


class InMemoryCachePubSub:
    """Thread-safe deterministic in-memory cache and pub/sub bus."""

    backend_name = "memory"

    def __init__(self) -> None:
        self._lock = Lock()
        self._store: dict[str, tuple[str, float | None]] = {}
        self._subscribers: dict[str, list[Callable[[str, str], None]]] = defaultdict(list)
        self._history: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=256))

    def is_connected(self) -> bool:
        return True

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            val, expires_at = entry
            if expires_at is not None and time.monotonic() >= expires_at:
                del self._store[key]
                return None
            return val

    def set(self, key: str, value: str, *, ttl_seconds: int | None = None) -> None:
        expires_at = time.monotonic() + ttl_seconds if ttl_seconds is not None else None
        with self._lock:
            self._store[key] = (value, expires_at)

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def publish(self, channel: str, message: str) -> int:
        with self._lock:
            self._history[channel].append(message)
            handlers = list(self._subscribers.get(channel, ()))
        for handler in handlers:
            handler(channel, message)
        return len(handlers)

    def subscribe(self, channel: str, handler: Callable[[str, str], None]) -> None:
        with self._lock:
            self._subscribers[channel].append(handler)

    def recent_messages(self, channel: str) -> list[str]:
        with self._lock:
            return list(self._history.get(channel, ()))


class RedisCachePubSub:
    """Redis-backed cache/pubsub with explicit status and optional in-memory fallback."""

    def __init__(self, redis_url: str, *, fallback_to_memory: bool = True) -> None:
        self.redis_url = redis_url
        self._fallback_to_memory = fallback_to_memory
        self._memory = InMemoryCachePubSub()
        self._client: redis.Redis | None = None
        self._connected = False
        self.backend_name = "redis"
        try:
            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=1.5)
            client.ping()
            self._client = client
            self._connected = True
        except Exception:
            self._connected = False
            if fallback_to_memory:
                self.backend_name = "memory_fallback"

    def is_connected(self) -> bool:
        if self._client is None:
            return self._fallback_to_memory
        try:
            return bool(self._client.ping())
        except Exception:
            return self._fallback_to_memory

    def get(self, key: str) -> str | None:
        if self._client is not None and self._connected:
            try:
                return self._client.get(key)  # type: ignore[return-value]
            except Exception:
                if not self._fallback_to_memory:
                    raise
        return self._memory.get(key)

    def set(self, key: str, value: str, *, ttl_seconds: int | None = None) -> None:
        if self._client is not None and self._connected:
            try:
                self._client.set(key, value, ex=ttl_seconds)
                return
            except Exception:
                if not self._fallback_to_memory:
                    raise
        self._memory.set(key, value, ttl_seconds=ttl_seconds)

    def delete(self, key: str) -> None:
        if self._client is not None and self._connected:
            try:
                self._client.delete(key)
                return
            except Exception:
                if not self._fallback_to_memory:
                    raise
        self._memory.delete(key)

    def publish(self, channel: str, message: str) -> int:
        if self._client is not None and self._connected:
            try:
                return int(cast(int, self._client.publish(channel, message)))
            except Exception:
                if not self._fallback_to_memory:
                    raise
        return self._memory.publish(channel, message)

    def subscribe(self, channel: str, handler: Callable[[str, str], None]) -> None:
        # In-process handler subscription always delegates to memory bus for local dispatch
        self._memory.subscribe(channel, handler)


def build_cache_pubsub(backend: str = "memory", redis_url: str = "redis://localhost:6379/0") -> CachePubSub:
    if backend.lower() == "redis":
        return RedisCachePubSub(redis_url=redis_url, fallback_to_memory=True)
    return InMemoryCachePubSub()
