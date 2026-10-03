"""Client address helper. X-Forwarded-For is only honoured when TRUST_PROXY_HEADERS is enabled."""
from __future__ import annotations

from starlette.requests import Request

from api.config import get_settings


def get_client_ip(request: Request) -> str:
    if get_settings().TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"
