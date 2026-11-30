"""Input validation utilities for firmware uploads, metadata, and hashes."""

import re
from pathlib import Path
from fastapi import HTTPException, status

from app.core.config import settings

DEVICE_ID_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,63}$")
SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
SHA256_HEX_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def validate_device_id(device_id: str) -> str:
    """Normalize and validate a canonical ESP32 device identifier."""
    normalized = device_id.strip().upper()
    if not DEVICE_ID_PATTERN.match(normalized):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Invalid device_id. Use 3-64 characters containing only letters, "
                "digits, hyphens (-), or underscores (_), e.g. 'ESP32-NODE-01'."
            ),
        )
    return normalized


def validate_firmware_version(version: str) -> str:
    """Validate strict SemVer MAJOR.MINOR.PATCH without leading 'v'."""
    normalized = version.strip()
    if not SEMVER_PATTERN.match(normalized):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Invalid firmware_version. Use strict SemVer MAJOR.MINOR.PATCH "
                "(e.g. '1.0.0', without a 'v' prefix)."
            ),
        )
    return normalized


def validate_sha256_hash(sha256_hex: str) -> str:
    """Validate and normalize a 64-character lowercase SHA-256 hex digest."""
    normalized = sha256_hex.strip().lower()
    if not SHA256_HEX_PATTERN.match(normalized):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Invalid SHA-256 hash. Expected exactly 64 hexadecimal characters "
                "without '0x' prefix."
            ),
        )
    return normalized


def validate_firmware_file(filename: str | None, file_bytes: bytes) -> str:
    """Validate uploaded firmware filename, extension, and byte size."""
    if not filename or not filename.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded firmware file must have a valid filename.",
        )

    safe_name = Path(filename).name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in settings.ALLOWED_FIRMWARE_EXTENSIONS:
        allowed = ", ".join(settings.ALLOWED_FIRMWARE_EXTENSIONS)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{suffix or 'none'}'. Allowed extensions: {allowed}.",
        )

    if len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded firmware .bin file is empty (0 bytes).",
        )

    if len(file_bytes) > settings.MAX_FIRMWARE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=(
                f"Firmware file size ({len(file_bytes)} bytes) exceeds maximum allowed "
                f"limit ({settings.MAX_FIRMWARE_SIZE_BYTES} bytes)."
            ),
        )

    return safe_name
