"""Firmware upload, listing, metadata retrieval, and local storage endpoints."""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.config import BACKEND_DIR
from app.core.security import require_admin_api_key
from app.database.connection import get_db
from app.database.models import Device, FirmwareRecord
from app.database.schemas import FirmwareListResponse, FirmwareRecordResponse
from app.services.hashing import calculate_sha256_bytes, compare_hashes
from app.services.ipfs import (
    PinataNotConfiguredError,
    PinataRetrievalError,
    PinataUploadError,
    is_valid_cid,
    retrieve_firmware_from_ipfs,
    upload_firmware_to_pinata,
)
from app.utils.validators import (
    validate_device_id,
    validate_firmware_file,
    validate_firmware_version,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Firmware"])

LOCAL_STORAGE_DIR = BACKEND_DIR / "storage"


def _save_local_firmware_copy(
    device_id: str, firmware_version: str, safe_name: str, file_bytes: bytes
) -> Path:
    """Persist an uploaded firmware .bin locally inside backend/storage/."""
    target_dir = LOCAL_STORAGE_DIR / device_id / firmware_version
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / safe_name
    target_path.write_bytes(file_bytes)
    return target_path


def get_firmware_record_for_device(
    db: Session,
    device_id: str,
    version: str | None = None,
) -> FirmwareRecord:
    """Shared lookup helper for both admin and ESP32 device firmware endpoints."""
    normalized_device = validate_device_id(device_id)
    query = db.query(FirmwareRecord).filter(
        FirmwareRecord.device_id == normalized_device
    )
    if version is not None:
        normalized_version = validate_firmware_version(version)
        record = query.filter(
            FirmwareRecord.firmware_version == normalized_version
        ).first()
    else:
        record = query.order_by(desc(FirmwareRecord.created_at), desc(FirmwareRecord.id)).first()

    if not record:
        detail = (
            f"No firmware record found for device '{normalized_device}'"
            + (f" version '{version}'." if version else ".")
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)
    return record


@router.post(
    "/firmware/upload",
    response_model=FirmwareRecordResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a firmware .bin file, compute SHA-256, and store metadata",
)
async def upload_firmware(
    file: UploadFile = File(..., description="Compiled ESP32 .bin firmware file"),
    device_id: str = Form(..., description="Target device ID, e.g. ESP32-NODE-01"),
    firmware_version: str = Form(..., description="SemVer version, e.g. 1.0.0"),
    device_name: str | None = Form(default=None, description="Optional friendly name"),
    hardware_type: str = Form(default="ESP32-DevKit-V1"),
    pin_to_ipfs: bool = Form(
        default=False,
        description="Set true to upload immediately to Pinata/IPFS",
    ),
    _admin_key: str = Depends(require_admin_api_key),
    db: Session = Depends(get_db),
) -> FirmwareRecord:
    """Validate uploaded .bin, compute SHA-256 hash, optionally pin to IPFS, and save metadata."""
    normalized_device = validate_device_id(device_id)
    normalized_version = validate_firmware_version(firmware_version)

    file_bytes = await file.read()
    safe_filename = validate_firmware_file(file.filename, file_bytes)
    sha256_hash = calculate_sha256_bytes(file_bytes)

    existing = (
        db.query(FirmwareRecord)
        .filter(
            FirmwareRecord.device_id == normalized_device,
            FirmwareRecord.firmware_version == normalized_version,
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Firmware version '{normalized_version}' already exists for "
                f"device '{normalized_device}'."
            ),
        )

    ipfs_cid: str | None = None
    pin_status = "NOT_UPLOADED"
    if pin_to_ipfs:
        try:
            pin_result = upload_firmware_to_pinata(
                file_bytes=file_bytes,
                filename=safe_filename,
                device_id=normalized_device,
                firmware_version=normalized_version,
                sha256_hash=sha256_hash,
            )
            ipfs_cid = pin_result["cid"]
            pin_status = "PINNED"
        except PinataNotConfiguredError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except PinataUploadError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

    device = db.query(Device).filter(Device.device_id == normalized_device).first()
    if not device:
        device = Device(
            device_id=normalized_device,
            device_name=device_name.strip() if device_name else None,
            hardware_type=hardware_type.strip() or "ESP32-DevKit-V1",
            latest_version=normalized_version,
        )
        db.add(device)
        db.flush()
    else:
        device.latest_version = normalized_version
        if device_name:
            device.device_name = device_name.strip()

    _save_local_firmware_copy(
        normalized_device, normalized_version, safe_filename, file_bytes
    )

    record = FirmwareRecord(
        device_id=normalized_device,
        firmware_version=normalized_version,
        file_name=safe_filename,
        file_size_bytes=len(file_bytes),
        sha256_hash=sha256_hash,
        ipfs_cid=ipfs_cid,
        pinata_pin_status=pin_status,
        tx_hash=None,
        registration_status="LOCAL_ONLY",
        blockchain_verified=False,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    logger.info(
        "Uploaded firmware %s v%s (%d bytes, sha256=%s)",
        normalized_device,
        normalized_version,
        len(file_bytes),
        sha256_hash,
    )
    return record


@router.get(
    "/firmware",
    response_model=FirmwareListResponse,
    summary="List all firmware records",
)
def list_firmware(
    device_id: str | None = Query(default=None, description="Optional device ID filter"),
    db: Session = Depends(get_db),
) -> FirmwareListResponse:
    """List uploaded firmware records ordered newest first."""
    query = db.query(FirmwareRecord)
    if device_id:
        query = query.filter(FirmwareRecord.device_id == validate_device_id(device_id))

    records = query.order_by(desc(FirmwareRecord.created_at), desc(FirmwareRecord.id)).all()
    return FirmwareListResponse(count=len(records), items=records)


@router.get(
    "/firmware/{device_id}",
    response_model=FirmwareRecordResponse,
    summary="Get latest (or specified version) firmware metadata for a device",
)
def get_device_firmware(
    device_id: str,
    version: str | None = Query(default=None, description="Optional SemVer version"),
    db: Session = Depends(get_db),
) -> FirmwareRecord:
    """Return firmware metadata for a device."""
    return get_firmware_record_for_device(db, device_id, version)


@router.get(
    "/devices/{device_id}/firmware/latest",
    response_model=FirmwareRecordResponse,
    tags=["ESP32 Device APIs"],
    summary="ESP32 endpoint to fetch the latest firmware metadata for a device",
)
def get_device_latest_firmware(
    device_id: str,
    db: Session = Depends(get_db),
) -> FirmwareRecord:
    """Return the latest firmware metadata for an ESP32 device."""
    return get_firmware_record_for_device(db, device_id, version=None)


@router.post(
    "/firmware/{device_id}/ipfs",
    response_model=FirmwareRecordResponse,
    summary="Pin an existing uploaded firmware binary to Pinata/IPFS",
)
def pin_existing_firmware_to_ipfs(
    device_id: str,
    version: str | None = Query(default=None, description="Optional SemVer version"),
    _admin_key: str = Depends(require_admin_api_key),
    db: Session = Depends(get_db),
) -> FirmwareRecord:
    """Upload the locally saved firmware binary to Pinata and persist the CID."""
    record = get_firmware_record_for_device(db, device_id, version)
    local_file = LOCAL_STORAGE_DIR / record.device_id / record.firmware_version / record.file_name
    if not local_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Local firmware binary copy not found on server.",
        )

    file_bytes = local_file.read_bytes()
    try:
        pin_result = upload_firmware_to_pinata(
            file_bytes=file_bytes,
            filename=record.file_name,
            device_id=record.device_id,
            firmware_version=record.firmware_version,
            sha256_hash=record.sha256_hash,
        )
    except PinataNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except PinataUploadError as exc:
        record.pinata_pin_status = "FAILED"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    record.ipfs_cid = pin_result["cid"]
    record.pinata_pin_status = "PINNED"
    db.commit()
    db.refresh(record)
    return record


@router.get(
    "/firmware/{device_id}/download",
    summary="Download firmware binary from IPFS by its stored CID",
)
def download_firmware_from_ipfs(
    device_id: str,
    version: str | None = Query(default=None, description="Optional SemVer version"),
    db: Session = Depends(get_db),
) -> Response:
    """Retrieve firmware binary from Pinata/IPFS, verify SHA-256, and stream bytes."""
    record = get_firmware_record_for_device(db, device_id, version)
    if not record.ipfs_cid:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Firmware {record.device_id} v{record.firmware_version} has not "
                "been uploaded to IPFS yet (no CID stored)."
            ),
        )

    try:
        firmware_bytes = retrieve_firmware_from_ipfs(record.ipfs_cid)
    except PinataRetrievalError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    downloaded_hash = calculate_sha256_bytes(firmware_bytes)
    if not compare_hashes(record.sha256_hash, downloaded_hash):
        logger.error(
            "IPFS download hash mismatch for %s v%s (expected=%s, got=%s)",
            record.device_id,
            record.firmware_version,
            record.sha256_hash,
            downloaded_hash,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Downloaded IPFS content failed SHA-256 integrity verification.",
        )

    return Response(
        content=firmware_bytes,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{record.file_name}"',
            "X-Firmware-SHA256": record.sha256_hash,
            "X-Firmware-Version": record.firmware_version,
            "X-IPFS-CID": record.ipfs_cid,
        },
    )


@router.get(
    "/ipfs/{cid}",
    summary="Retrieve raw firmware bytes directly from IPFS gateway by CID",
)
def retrieve_by_cid(cid: str) -> Response:
    """Fetch raw bytes from Pinata IPFS gateway for a given CID."""
    if not is_valid_cid(cid):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid IPFS CID format.",
        )
    try:
        content = retrieve_firmware_from_ipfs(cid)
    except PinataRetrievalError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={"X-IPFS-CID": cid.strip()},
    )
