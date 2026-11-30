"""Pinata / IPFS integration service for uploading and retrieving firmware binaries."""

import json
import logging
import re
import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Basic CIDv0 (Qm...) or CIDv1 (bafy...) format validation
_CID_PATTERN = re.compile(r"^(Qm[1-9A-HJ-NP-Za-km-z]{44}|b[a-z2-7]{58,})$")


class PinataError(Exception):
    """Base exception for Pinata/IPFS failures."""


class PinataNotConfiguredError(PinataError):
    """Raised when PINATA_JWT is missing from environment configuration."""


class PinataUploadError(PinataError):
    """Raised when uploading a firmware binary to Pinata fails."""


class PinataRetrievalError(PinataError):
    """Raised when downloading firmware bytes by CID fails."""


def is_valid_cid(cid: str) -> bool:
    """Validate basic IPFS CIDv0/CIDv1 structure."""
    return bool(cid and _CID_PATTERN.match(cid.strip()))


def upload_firmware_to_pinata(
    file_bytes: bytes,
    filename: str,
    device_id: str,
    firmware_version: str,
    sha256_hash: str,
) -> dict:
    """Upload firmware .bin bytes to Pinata pinFileToIPFS and return metadata + CID."""
    if not settings.PINATA_JWT:
        raise PinataNotConfiguredError(
            "Pinata JWT is not configured. Set PINATA_JWT in backend/.env."
        )

    url = f"{settings.PINATA_API_URL}/pinning/pinFileToIPFS"
    headers = {"Authorization": f"Bearer {settings.PINATA_JWT}"}
    pinata_metadata = json.dumps(
        {
            "name": f"{device_id}_v{firmware_version}_{filename}",
            "keyvalues": {
                "device_id": device_id,
                "firmware_version": firmware_version,
                "sha256_hash": sha256_hash,
            },
        }
    )
    pinata_options = json.dumps({"cidVersion": 1})

    files = {
        "file": (filename, file_bytes, "application/octet-stream"),
    }
    data = {
        "pinataMetadata": pinata_metadata,
        "pinataOptions": pinata_options,
    }

    try:
        with httpx.Client(timeout=30.0) as client:
            response = client.post(url, headers=headers, files=files, data=data)
    except httpx.RequestError as exc:
        logger.error("Network error uploading to Pinata: %s", exc)
        raise PinataUploadError(f"Network error communicating with Pinata: {exc}") from exc

    if response.status_code not in (200, 201):
        logger.error(
            "Pinata upload failed (%s): %s",
            response.status_code,
            response.text[:300],
        )
        raise PinataUploadError(
            f"Pinata API returned HTTP {response.status_code}: {response.text[:300]}"
        )

    payload = response.json()
    cid = payload.get("IpfsHash")
    if not cid:
        raise PinataUploadError("Pinata response did not include 'IpfsHash' CID.")

    logger.info("Pinned firmware %s v%s to IPFS CID=%s", device_id, firmware_version, cid)
    return {
        "cid": cid,
        "pin_size": payload.get("PinSize"),
        "timestamp": payload.get("Timestamp"),
        "gateway_url": f"{settings.PINATA_GATEWAY_URL}/{cid}",
    }


def retrieve_firmware_from_ipfs(cid: str) -> bytes:
    """Retrieve raw firmware bytes from the configured IPFS gateway by CID."""
    cleaned_cid = cid.strip()
    if not cleaned_cid:
        raise PinataRetrievalError("IPFS CID cannot be empty.")

    gateway_url = f"{settings.PINATA_GATEWAY_URL}/{cleaned_cid}"
    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            response = client.get(gateway_url)
    except httpx.RequestError as exc:
        logger.error("Network error retrieving CID %s from IPFS gateway: %s", cleaned_cid, exc)
        raise PinataRetrievalError(
            f"Network error retrieving CID '{cleaned_cid}' from IPFS gateway: {exc}"
        ) from exc

    if response.status_code != 200:
        raise PinataRetrievalError(
            f"IPFS gateway returned HTTP {response.status_code} for CID '{cleaned_cid}'."
        )

    return response.content
