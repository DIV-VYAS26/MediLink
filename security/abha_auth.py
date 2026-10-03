"""
Compatibility shim. Authentication now lives in ``security.auth`` (API keys + roles).

``ABHATokenClaims`` is kept as an alias of ``Principal`` so existing imports keep working. A real
ABHA/ABDM token provider should be added behind ``security.auth.authenticate_request``.
"""
from security.auth import Principal as ABHATokenClaims
from security.auth import get_current_user

__all__ = ["ABHATokenClaims", "get_current_user"]
