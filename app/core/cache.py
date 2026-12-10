"""Optional answer cache in Redis (bonus feature). If REDIS_URL is unset, or Redis
is down, the gateway simply runs without a cache. A cache failure never fails a query."""

from __future__ import annotations

import json
import logging

from app.core.metrics import CACHE_EVENTS

logger = logging.getLogger(__name__)


class AnswerCache:
    def __init__(self, url: str, ttl_s: int) -> None:
        import redis

        self._redis = redis.Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)
        self._ttl = ttl_s

    def get(self, key: str) -> dict | None:
        try:
            raw = self._redis.get(key)
        except Exception:
            CACHE_EVENTS.labels(result="error").inc()
            return None
        if raw is None:
            CACHE_EVENTS.labels(result="miss").inc()
            return None
        CACHE_EVENTS.labels(result="hit").inc()
        return json.loads(raw)

    def set(self, key: str, value: dict) -> None:
        try:
            self._redis.setex(key, self._ttl, json.dumps(value))
        except Exception:
            CACHE_EVENTS.labels(result="error").inc()
