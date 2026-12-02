"""Blockchain status, smart contract registration, metadata lookup, and tx history endpoints."""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.api.firmware import get_firmware_record_for_device
from app.core.security import require_admin_api_key
from app.database.connection import get_db
from app.database.models import BlockchainTransaction, FirmwareRecord
from app.database.schemas import (
    BlockchainMetadataResponse,
    BlockchainRegisterRequest,
    BlockchainRegistrationResponse,
    BlockchainStatusResponse,
    BlockchainTransactionListResponse,
    FirmwareRegisterBody,
)
from app.services.blockchain import (
    BlockchainConnectionError,
    BlockchainNotConfiguredError,
    BlockchainNotFoundError,
    BlockchainTransactionError,
    get_blockchain_status,
    get_onchain_firmware_metadata,
    submit_firmware_registration,
)
from app.services.ipfs import is_valid_cid
from app.utils.validators import validate_device_id, validate_firmware_version

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Blockchain"])


def _resolve_registration_cid(record: FirmwareRecord, override_cid: str | None) -> str:
    """Resolve a valid IPFS CID from the firmware record or explicit request payload."""
    if record.ipfs_cid:
        return record.ipfs_cid
    if override_cid and override_cid.strip():
        cleaned = override_cid.strip()
        if not is_valid_cid(cleaned):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid IPFS CID format supplied for blockchain registration.",
            )
        record.ipfs_cid = cleaned
        if record.pinata_pin_status == "NOT_UPLOADED":
            record.pinata_pin_status = "EXTERNAL_CID"
        return cleaned

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            f"Firmware {record.device_id} v{record.firmware_version} does not have an "
            "IPFS CID yet. Pin it to Pinata/IPFS first or supply a valid ipfs_cid."
        ),
    )


def _register_firmware_on_chain(
    db: Session,
    device_id: str,
    firmware_version: str | None = None,
    override_cid: str | None = None,
) -> BlockchainRegistrationResponse:
    """Shared handler to register an uploaded firmware record on FirmwareRegistry.sol."""
    record = get_firmware_record_for_device(db, device_id, firmware_version)
    if record.blockchain_verified or record.registration_status == "BLOCKCHAIN_VERIFIED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Firmware {record.device_id} v{record.firmware_version} is already "
                "registered on the blockchain."
            ),
        )

    ipfs_cid = _resolve_registration_cid(record, override_cid)
    tx_state: dict[str, BlockchainTransaction] = {}

    def _on_tx_submitted(
        tx_hash_hex: str, chain_id: int, contract_address: str, network_name: str
    ) -> None:
        tx_row = BlockchainTransaction(
            firmware_id=record.id,
            device_id=record.device_id,
            firmware_version=record.firmware_version,
            tx_hash=tx_hash_hex,
            network=network_name,
            chain_id=chain_id,
            contract_address=contract_address,
            status="PENDING",
        )
        db.add(tx_row)
        record.tx_hash = tx_hash_hex
        record.registration_status = "PENDING"
        db.commit()
        db.refresh(tx_row)
        tx_state["row"] = tx_row

    try:
        result = submit_firmware_registration(
            device_id=record.device_id,
            firmware_version=record.firmware_version,
            sha256_hash=record.sha256_hash,
            ipfs_cid=ipfs_cid,
            on_tx_submitted=_on_tx_submitted,
        )
    except (BlockchainNotConfiguredError, BlockchainConnectionError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except BlockchainTransactionError as exc:
        tx_row = tx_state.get("row")
        if tx_row is not None:
            tx_row.status = "FAILED"
            tx_row.block_number = exc.block_number
            tx_row.gas_used = exc.gas_used
            tx_row.error_message = str(exc)
            record.registration_status = "FAILED"
            record.blockchain_verified = False
            db.commit()
        else:
            db.rollback()

        if "already registered on-chain" in str(exc).lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    tx_row = tx_state.get("row")
    if tx_row is None:
        tx_row = BlockchainTransaction(
            firmware_id=record.id,
            device_id=record.device_id,
            firmware_version=record.firmware_version,
            tx_hash=result["tx_hash"],
            network=result["network"],
            chain_id=result["chain_id"],
            contract_address=result["contract_address"],
            status="CONFIRMED",
        )
        db.add(tx_row)

    now_utc = datetime.now(timezone.utc)
    tx_row.status = "CONFIRMED"
    tx_row.block_number = result["block_number"]
    tx_row.gas_used = result["gas_used"]
    tx_row.confirmed_at = now_utc

    registered_ts = result["onchain_metadata"].get("registered_at")
    record.tx_hash = result["tx_hash"]
    record.registration_status = "BLOCKCHAIN_VERIFIED"
    record.blockchain_verified = True
    record.registered_on_chain_at = (
        datetime.fromtimestamp(int(registered_ts), tz=timezone.utc)
        if registered_ts
        else now_utc
    )

    db.commit()
    db.refresh(record)
    db.refresh(tx_row)

    logger.info(
        "Registered %s v%s on-chain (tx=%s, block=%s)",
        record.device_id,
        record.firmware_version,
        result["tx_hash"],
        result["block_number"],
    )
    return BlockchainRegistrationResponse(
        message="Firmware metadata registered and verified on blockchain.",
        firmware=record,
        transaction=tx_row,
    )


def _fetch_onchain_metadata(
    device_id: str, firmware_version: str | None = None
) -> BlockchainMetadataResponse:
    """Shared lookup helper for on-chain FirmwareRegistry metadata."""
    normalized_device = validate_device_id(device_id)
    normalized_version = (
        validate_firmware_version(firmware_version) if firmware_version else None
    )
    try:
        metadata = get_onchain_firmware_metadata(normalized_device, normalized_version)
    except (BlockchainNotConfiguredError, BlockchainConnectionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except BlockchainNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return BlockchainMetadataResponse(**metadata)


@router.get(
    "/blockchain/status",
    response_model=BlockchainStatusResponse,
    summary="Check Hardhat/EVM node connectivity and FirmwareRegistry status",
)
def blockchain_status() -> BlockchainStatusResponse:
    """Return live RPC connectivity, contract deployment status, and total registrations."""
    return BlockchainStatusResponse(**get_blockchain_status())


@router.post(
    "/firmware/{device_id}/register",
    response_model=BlockchainRegistrationResponse,
    summary="Register an uploaded firmware record on the blockchain",
)
def register_device_firmware(
    device_id: str,
    version: str | None = Query(default=None, description="Optional SemVer version"),
    payload: FirmwareRegisterBody | None = Body(default=None),
    _admin_key: str = Depends(require_admin_api_key),
    db: Session = Depends(get_db),
) -> BlockchainRegistrationResponse:
    """Register firmware metadata for `device_id` on FirmwareRegistry.sol."""
    body_version = payload.firmware_version if payload else None
    if version and body_version and version.strip() != body_version.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Query parameter 'version' does not match body 'firmware_version'.",
        )
    target_version = version or body_version
    override_cid = payload.ipfs_cid if payload else None
    return _register_firmware_on_chain(
        db=db,
        device_id=device_id,
        firmware_version=target_version,
        override_cid=override_cid,
    )


@router.post(
    "/blockchain/register",
    response_model=BlockchainRegistrationResponse,
    summary="Register firmware metadata on the blockchain using JSON body",
)
def register_firmware_json(
    payload: BlockchainRegisterRequest,
    _admin_key: str = Depends(require_admin_api_key),
    db: Session = Depends(get_db),
) -> BlockchainRegistrationResponse:
    """Register a specific device_id and firmware_version on FirmwareRegistry.sol."""
    return _register_firmware_on_chain(
        db=db,
        device_id=payload.device_id,
        firmware_version=payload.firmware_version,
        override_cid=payload.ipfs_cid,
    )


@router.get(
    "/blockchain/firmware/{device_id}/{version}",
    response_model=BlockchainMetadataResponse,
    summary="Read trusted firmware metadata for a device version from blockchain",
)
def get_blockchain_firmware_by_version(
    device_id: str,
    version: str,
) -> BlockchainMetadataResponse:
    """Read trusted SHA-256 hash and IPFS CID from FirmwareRegistry.sol."""
    return _fetch_onchain_metadata(device_id, version)


@router.get(
    "/blockchain/metadata/{device_id}",
    response_model=BlockchainMetadataResponse,
    tags=["ESP32 Device APIs"],
    summary="Read trusted firmware metadata (latest or specified version) from blockchain",
)
def get_blockchain_metadata(
    device_id: str,
    version: str | None = Query(default=None, description="Optional SemVer version"),
) -> BlockchainMetadataResponse:
    """Handoff-compatible endpoint to read trusted metadata from FirmwareRegistry.sol."""
    return _fetch_onchain_metadata(device_id, version)


@router.get(
    "/blockchain/transactions",
    response_model=BlockchainTransactionListResponse,
    summary="List recorded blockchain registration transactions",
)
def list_blockchain_transactions(
    device_id: str | None = Query(default=None, description="Optional device ID filter"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> BlockchainTransactionListResponse:
    """Return smart contract transaction audit logs ordered newest first."""
    query = db.query(BlockchainTransaction)
    if device_id:
        query = query.filter(
            BlockchainTransaction.device_id == validate_device_id(device_id)
        )
    rows = (
        query.order_by(desc(BlockchainTransaction.created_at), desc(BlockchainTransaction.id))
        .limit(limit)
        .all()
    )
    return BlockchainTransactionListResponse(count=len(rows), items=rows)
