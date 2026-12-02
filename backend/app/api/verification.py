"""ESP32 firmware verification, device inventory, verification history, and dashboard summary APIs."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.connection import get_db
from app.database.models import Device, FirmwareRecord, VerificationLog
from app.database.schemas import (
    BlockchainStatusResponse,
    DashboardSummaryResponse,
    DeviceListResponse,
    DeviceVerificationRequest,
    VerificationHistoryResponse,
    VerificationListResponse,
    VerificationRequest,
    VerificationResponse,
)
from app.services.blockchain import (
    BlockchainConnectionError,
    BlockchainNotConfiguredError,
    BlockchainNotFoundError,
    get_blockchain_status,
    get_onchain_firmware_metadata,
)
from app.services.hashing import compare_hashes
from app.utils.validators import (
    validate_device_id,
    validate_firmware_version,
    validate_sha256_hash,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Verification"])


def _perform_firmware_verification(
    db: Session,
    device_id: str,
    firmware_version: str,
    reported_hash: str,
    device_reported_status: str = "UNKNOWN",
) -> VerificationLog:
    """Independently verify ESP32-reported SHA-256 against the blockchain smart contract."""
    normalized_device = validate_device_id(device_id)
    normalized_version = validate_firmware_version(firmware_version)
    normalized_reported = validate_sha256_hash(reported_hash)
    normalized_device_status = (device_reported_status or "UNKNOWN").strip().upper()[:32]

    trusted_hash: str | None = None
    trusted_hash_source = "NONE"
    backend_verified_status = "MISMATCH"
    is_verified = False
    notes = ""

    try:
        onchain = get_onchain_firmware_metadata(normalized_device, normalized_version)
        trusted_hash = onchain["sha256_hash"]
        trusted_hash_source = "BLOCKCHAIN"
        if compare_hashes(trusted_hash, normalized_reported):
            backend_verified_status = "VERIFIED"
            is_verified = True
            notes = "Reported SHA-256 matches blockchain-registered firmware hash."
        else:
            backend_verified_status = "MISMATCH"
            is_verified = False
            notes = (
                "SECURITY ALERT: Reported SHA-256 does NOT match "
                "blockchain-registered firmware hash."
            )
    except BlockchainNotFoundError:
        backend_verified_status = "UNREGISTERED"
        is_verified = False
        notes = (
            f"Firmware {normalized_device} v{normalized_version} is not "
            "registered on the blockchain."
        )
    except (BlockchainNotConfiguredError, BlockchainConnectionError) as exc:
        backend_verified_status = "BLOCKCHAIN_UNAVAILABLE"
        is_verified = False
        notes = f"Blockchain verification unavailable: {exc}"

    log_entry = VerificationLog(
        device_id=normalized_device,
        firmware_version=normalized_version,
        trusted_hash=trusted_hash,
        trusted_hash_source=trusted_hash_source,
        reported_hash=normalized_reported,
        device_reported_status=normalized_device_status or "UNKNOWN",
        backend_verified_status=backend_verified_status,
        is_verified=is_verified,
        notes=notes,
    )
    db.add(log_entry)
    db.commit()
    db.refresh(log_entry)

    logger.info(
        "Verification %s v%s -> %s (is_verified=%s, device_claimed=%s)",
        normalized_device,
        normalized_version,
        backend_verified_status,
        is_verified,
        normalized_device_status,
    )
    return log_entry


def _get_latest_verification(db: Session, device_id: str) -> VerificationLog:
    """Return the most recent VerificationLog for a device or raise 404."""
    normalized_device = validate_device_id(device_id)
    latest = (
        db.query(VerificationLog)
        .filter(VerificationLog.device_id == normalized_device)
        .order_by(desc(VerificationLog.verified_at), desc(VerificationLog.id))
        .first()
    )
    if not latest:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No verification logs found for device '{normalized_device}'.",
        )
    return latest


@router.post(
    "/devices/{device_id}/verification",
    response_model=VerificationResponse,
    tags=["ESP32 Device APIs"],
    summary="Submit ESP32 SHA-256 hash for independent blockchain verification",
)
def verify_device_firmware(
    device_id: str,
    payload: DeviceVerificationRequest,
    db: Session = Depends(get_db),
) -> VerificationLog:
    """Verify an ESP32 device's reported SHA-256 hash against FirmwareRegistry.sol."""
    normalized_path_device = validate_device_id(device_id)
    if payload.device_id is not None:
        normalized_body_device = validate_device_id(payload.device_id)
        if normalized_body_device != normalized_path_device:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Path device_id does not match request body device_id.",
            )

    return _perform_firmware_verification(
        db=db,
        device_id=normalized_path_device,
        firmware_version=payload.firmware_version,
        reported_hash=payload.reported_hash,
        device_reported_status=payload.device_reported_status,
    )


@router.post(
    "/verification-status",
    response_model=VerificationResponse,
    tags=["ESP32 Device APIs"],
    summary="Handoff-compatible ESP32 verification endpoint",
)
def submit_verification_status(
    payload: VerificationRequest,
    db: Session = Depends(get_db),
) -> VerificationLog:
    """Verify firmware integrity for an ESP32 device (TEAM_HANDOFF.md contract)."""
    return _perform_firmware_verification(
        db=db,
        device_id=payload.device_id,
        firmware_version=payload.firmware_version,
        reported_hash=payload.reported_hash,
        device_reported_status=payload.device_reported_status,
    )


@router.get(
    "/devices/{device_id}/verification-status",
    response_model=VerificationResponse,
    tags=["ESP32 Device APIs"],
    summary="Get latest verification status for a device",
)
def get_device_verification_status(
    device_id: str,
    db: Session = Depends(get_db),
) -> VerificationLog:
    """Return the most recent backend verification result for a device."""
    return _get_latest_verification(db, device_id)


@router.get(
    "/verification-status/{device_id}",
    response_model=VerificationResponse,
    tags=["ESP32 Device APIs"],
    summary="Handoff-compatible latest verification status lookup",
)
def get_verification_status_legacy(
    device_id: str,
    db: Session = Depends(get_db),
) -> VerificationLog:
    """Return the most recent backend verification result for a device."""
    return _get_latest_verification(db, device_id)


@router.get(
    "/devices/{device_id}/verification-history",
    response_model=VerificationHistoryResponse,
    summary="Get full verification history for a device",
)
def get_device_verification_history(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> VerificationHistoryResponse:
    """Return chronological verification attempts (newest first) for a device."""
    normalized_device = validate_device_id(device_id)
    logs = (
        db.query(VerificationLog)
        .filter(VerificationLog.device_id == normalized_device)
        .order_by(desc(VerificationLog.verified_at), desc(VerificationLog.id))
        .limit(limit)
        .all()
    )
    return VerificationHistoryResponse(
        device_id=normalized_device,
        count=len(logs),
        items=logs,
    )


@router.get(
    "/verifications",
    response_model=VerificationListResponse,
    summary="List recent firmware verification attempts across all devices",
)
def list_verifications(
    device_id: str | None = Query(default=None, description="Optional device ID filter"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> VerificationListResponse:
    """Return recent verification logs for the admin dashboard."""
    query = db.query(VerificationLog)
    if device_id:
        query = query.filter(VerificationLog.device_id == validate_device_id(device_id))
    logs = (
        query.order_by(desc(VerificationLog.verified_at), desc(VerificationLog.id))
        .limit(limit)
        .all()
    )
    return VerificationListResponse(count=len(logs), items=logs)


@router.get(
    "/devices",
    response_model=DeviceListResponse,
    summary="List all registered IoT/ESP32 devices",
)
def list_devices(db: Session = Depends(get_db)) -> DeviceListResponse:
    """Return all registered devices ordered by most recently updated."""
    devices = db.query(Device).order_by(desc(Device.updated_at), desc(Device.id)).all()
    return DeviceListResponse(count=len(devices), items=devices)


@router.get(
    "/dashboard/summary",
    response_model=DashboardSummaryResponse,
    tags=["System"],
    summary="Get aggregated system counters and live blockchain status for dashboard",
)
def dashboard_summary(db: Session = Depends(get_db)) -> DashboardSummaryResponse:
    """Return real-time counts from SQLite and live blockchain connectivity status."""
    total_devices = db.query(func.count(Device.id)).scalar() or 0
    total_firmware = db.query(func.count(FirmwareRecord.id)).scalar() or 0
    total_onchain = (
        db.query(func.count(FirmwareRecord.id))
        .filter(FirmwareRecord.blockchain_verified.is_(True))
        .scalar()
        or 0
    )
    total_verifications = db.query(func.count(VerificationLog.id)).scalar() or 0
    successful_verifications = (
        db.query(func.count(VerificationLog.id))
        .filter(VerificationLog.is_verified.is_(True))
        .scalar()
        or 0
    )
    failed_verifications = total_verifications - successful_verifications

    return DashboardSummaryResponse(
        total_devices=int(total_devices),
        total_firmware_versions=int(total_firmware),
        total_blockchain_registrations=int(total_onchain),
        total_verifications=int(total_verifications),
        successful_verifications=int(successful_verifications),
        failed_verifications=int(failed_verifications),
        ipfs_configured=settings.is_ipfs_configured,
        blockchain_status=BlockchainStatusResponse(**get_blockchain_status()),
    )
