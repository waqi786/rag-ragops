"""HTTP client for an internal service that runs as several replicas.

Docker Compose gives all replicas of a service the same DNS name. This client
resolves that name to every replica address, picks one at random for each
request (load balancing), and fails over to the next replica when one is down
or times out. Retries are bounded, so a dead service fails fast."""

from __future__ import annotations

import logging
import random
import socket
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.metrics import REPLICA_FAILOVERS

logger = logging.getLogger(__name__)

RETRIABLE_STATUS = {500, 502, 503, 504}


class UpstreamUnavailable(Exception):
    """Raised when no replica answered within the retry budget."""


class ReplicaClient:
    def __init__(
        self,
        base_url: str,
        timeout_s: float,
        max_retries: int,
        dns_ttl_s: float = 2.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        parts = urlsplit(base_url)
        self.name = parts.hostname or base_url
        self._scheme = parts.scheme or "http"
        self._port = parts.port or (443 if self._scheme == "https" else 80)
        self._max_retries = max_retries
        self._dns_ttl_s = dns_ttl_s
        self._lock = threading.Lock()
        self._cache: tuple[float, list[str]] = (0.0, [])
        self._client = httpx.Client(timeout=timeout_s, transport=transport)

    def _addresses(self) -> list[str]:
        now = time.monotonic()
        with self._lock:
            stamp, cached = self._cache
            if cached and now - stamp < self._dns_ttl_s:
                return list(cached)
        try:
            infos = socket.getaddrinfo(self.name, self._port, proto=socket.IPPROTO_TCP)
            addresses = sorted({info[4][0] for info in infos})
        except socket.gaierror:
            addresses = []
        if addresses:
            with self._lock:
                self._cache = (now, addresses)
        return addresses

    def request(self, method: str, path: str, json_body: Any | None = None) -> httpx.Response:
        """Send a request to some healthy replica. Returns the response for any
        status below 500; raises UpstreamUnavailable when every attempt failed."""
        last_error = "no replica resolved"
        for attempt in range(self._max_retries + 1):
            addresses = self._addresses() or [self.name]
            random.shuffle(addresses)
            for position, address in enumerate(addresses):
                url = f"{self._scheme}://{address}:{self._port}{path}"
                headers = {"Host": f"{self.name}:{self._port}"}
                try:
                    response = self._client.request(method, url, json=json_body, headers=headers)
                except httpx.HTTPError as exc:
                    last_error = f"{type(exc).__name__} from {address}"
                else:
                    if response.status_code not in RETRIABLE_STATUS:
                        return response
                    last_error = f"HTTP {response.status_code} from {address}"
                if position + 1 < len(addresses) or attempt < self._max_retries:
                    REPLICA_FAILOVERS.labels(target=self.name).inc()
                    logger.warning(
                        "replica failed, failing over",
                        extra={"fields": {"target": self.name, "reason": last_error}},
                    )
            if attempt < self._max_retries:
                time.sleep(min(2.0, 0.2 * (2**attempt)) + random.uniform(0, 0.1))
            self._cache = (0.0, [])  # force a fresh DNS lookup on the next round
        raise UpstreamUnavailable(f"{self.name} unavailable: {last_error}")

    def health(self) -> bool:
        try:
            return self.request("GET", "/healthz").status_code == 200
        except UpstreamUnavailable:
            return False

    def close(self) -> None:
        self._client.close()
