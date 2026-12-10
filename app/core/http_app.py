"""Shared FastAPI plumbing: request IDs, request metrics, health and metrics
endpoints. Every service calls `instrument(app)` so logs and metrics line up."""

from __future__ import annotations

import time
import uuid

from fastapi import FastAPI, Request

from app.core.config import get_settings
from app.core.metrics import HTTP_REQUESTS, REQUEST_LATENCY, metrics_response

SKIP_METRICS_PATHS = {"/metrics", "/healthz", "/readyz"}


def instrument(app: FastAPI) -> None:
    service = get_settings().service_name

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - started
        response.headers["X-Request-ID"] = request_id
        if request.url.path not in SKIP_METRICS_PATHS:
            route = request.scope.get("route")
            endpoint = getattr(route, "path", "unmatched")
            HTTP_REQUESTS.labels(service, endpoint, str(response.status_code)).inc()
            REQUEST_LATENCY.labels(service, endpoint).observe(elapsed)
        return response

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict:
        return {"status": "ok", "service": service}

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return metrics_response()
