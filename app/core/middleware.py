"""Lightweight ASGI observability middleware for request tracing and latency headers."""

import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER: str = "x-request-id"
PROCESS_TIME_HEADER: str = "x-process-time-ms"
MAX_CLIENT_REQUEST_ID_LEN: int = 128


def _extract_or_create_request_id(scope: Scope) -> str:
    """Reuse a valid incoming X-Request-ID header or generate a fresh UUID4."""
    raw_headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
    for key, value in raw_headers:
        if key.lower() == b"x-request-id":
            decoded = value.decode("latin-1").strip()
            if decoded and len(decoded) <= MAX_CLIENT_REQUEST_ID_LEN:
                return decoded
    return str(uuid.uuid4())


class ObservabilityMiddleware:
    """Pure ASGI middleware injecting X-Request-ID and X-Process-Time-Ms without buffering SSE."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Attach tracing and latency response headers to every HTTP response."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _extract_or_create_request_id(scope)
        started_at = time.perf_counter()

        async def send_with_observability_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                elapsed_ms = (time.perf_counter() - started_at) * 1000.0
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                headers[PROCESS_TIME_HEADER] = f"{elapsed_ms:.2f}"
            await send(message)

        await self.app(scope, receive, send_with_observability_headers)
