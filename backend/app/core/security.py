"""Basic admin API key authentication for protected admin endpoints."""

import logging
import secrets
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from app.core.config import settings

logger = logging.getLogger(__name__)

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Admin API key matching ADMIN_API_KEY in backend/.env",
)


def require_admin_api_key(
    provided_key: str | None = Depends(api_key_header),
) -> str:
    """Verify the X-API-Key header for admin-only write operations.

    College demo note: In production, replace static API keys with short-lived
    signed JWTs or mTLS behind HTTPS.
    """
    expected_key = settings.ADMIN_API_KEY
    if not expected_key:
        logger.error("ADMIN_API_KEY is not configured in backend/.env")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server admin authentication is not configured.",
        )

    if not provided_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header for admin operation.",
        )

    if not secrets.compare_digest(provided_key, expected_key):
        logger.warning("Rejected admin request with invalid X-API-Key")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid admin API key.",
        )

    return provided_key
