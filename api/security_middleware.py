"""
Request protection middleware: security headers, body-size cap, rate limiting.

Rate-limit state is held in process memory. That is correct for a single instance; with several
instances each enforces its own limit, so for horizontal scaling move the counters to a shared
store (e.g. Redis) or enforce limits at the gateway. Documented in docs/runbooks/security.md.
"""
from __future__ import annotations

import hashlib
import time
from typing import Dict, Optional, Tuple

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.middleware.base import BaseHTTPMiddleware

from security.netutil import get_client_ip

DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")
RATE_LIMIT_EXEMPT = ("/health",)


# ── security headers ────────────────────────────────────────────────────────

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, hsts: bool = False) -> None:
        super().__init__(app)
        self._hsts = hsts

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if not request.url.path.startswith(DOCS_PATHS):
            h.setdefault("Cache-Control", "no-store")
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if self._hsts:
            h.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
        return response


# ── body size limit (pure ASGI so streaming bodies are counted too) ─────────

class RequestSizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = dict(scope.get("headers", [])).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.max_bytes:
            await self._reject(scope, receive, send)
            return

        received = 0
        too_big = False

        async def limited_receive() -> Message:
            nonlocal received, too_big
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    too_big = True
                    return {"type": "http.request", "body": b"", "more_body": False}
            return message

        responded = False

        async def guarded_send(message: Message) -> None:
            nonlocal responded
            if too_big and not responded:
                responded = True
                await self._reject(scope, receive, send)
                return
            if not too_big:
                await send(message)

        await self.app(scope, limited_receive, guarded_send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            status_code=413,
            content={"detail": {"error": "payload_too_large", "max_bytes": self.max_bytes}},
        )
        await response(scope, receive, send)


# ── rate limiting ───────────────────────────────────────────────────────────

class FixedWindowLimiter:
    """Counts hits per key in fixed windows. Not thread-safe across processes (see module note)."""

    def __init__(self, limit: int, window_seconds: int = 60) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: Dict[str, Tuple[int, int]] = {}

    def _prune(self, now: float) -> None:
        if len(self._hits) > 10_000:
            cutoff = int(now) - self.window
            self._hits = {k: v for k, v in self._hits.items() if v[0] > cutoff}

    def peek_blocked(self, key: str, now: Optional[float] = None) -> Tuple[bool, int]:
        """Is the key already over its limit in the current window? (does not count a hit)"""
        now = time.time() if now is None else now
        start = int(now) - int(now) % self.window
        entry = self._hits.get(key)
        if entry and entry[0] == start and entry[1] >= self.limit:
            return True, max(1, start + self.window - int(now))
        return False, 0

    def hit(self, key: str, now: Optional[float] = None) -> Tuple[bool, int]:
        """Count a hit. Returns (allowed, retry_after_seconds)."""
        now = time.time() if now is None else now
        self._prune(now)
        start = int(now) - int(now) % self.window
        entry = self._hits.get(key)
        count = entry[1] + 1 if entry and entry[0] == start else 1
        self._hits[key] = (start, count)
        if count > self.limit:
            return False, max(1, start + self.window - int(now))
        return True, 0


def _credential_key(request: Request) -> Optional[str]:
    token = None
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    token = token or request.headers.get("x-api-key")
    if not token:
        return None
    return "k:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, per_minute: int, auth_fail_per_minute: int) -> None:
        super().__init__(app)
        self.requests = FixedWindowLimiter(per_minute)
        self.auth_failures = FixedWindowLimiter(auth_fail_per_minute)
        self.auth_requests = FixedWindowLimiter(auth_fail_per_minute)

    @staticmethod
    def _too_many(retry_after: int, what: str) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={"detail": {"error": "rate_limited", "message": what}},
            headers={"Retry-After": str(retry_after)},
        )

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method == "OPTIONS" or request.url.path in RATE_LIMIT_EXEMPT:
            return await call_next(request)

        ip = get_client_ip(request)
        if request.method == "POST" and request.url.path in {"/api/auth/login", "/api/auth/signup"}:
            allowed, retry = self.auth_requests.hit("auth:" + ip)
            if not allowed:
                return self._too_many(retry, "Too many account attempts. Try again later.")
        blocked, retry = self.auth_failures.peek_blocked("ip:" + ip)
        if blocked:
            return self._too_many(retry, "Too many failed authentication attempts. Try again later.")

        allowed, retry = self.requests.hit(_credential_key(request) or "ip:" + ip)
        if not allowed:
            return self._too_many(retry, "Rate limit exceeded.")

        response = await call_next(request)
        if response.status_code == 401:
            self.auth_failures.hit("ip:" + ip)
        return response
