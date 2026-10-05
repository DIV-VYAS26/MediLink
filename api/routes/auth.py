"""Authenticated identity endpoint used by browser and API clients."""

from fastapi import APIRouter, Depends

from security.auth import Principal, get_current_user

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.get("/me", response_model=Principal)
def current_identity(principal: Principal = Depends(get_current_user)) -> Principal:
    """Validate the presented API key and return its public principal data."""
    return principal
