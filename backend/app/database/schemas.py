"""Pydantic schemas for API request validation and response serialization."""

from datetime import datetime
from pydantic import BaseModel


class DatabaseHealth(BaseModel):
    """Database connectivity status included in /api/health."""

    connected: bool
    engine: str
    error: str | None = None


class ServicesConfigHealth(BaseModel):
    """Non-secret configuration status flags."""

    ipfs_configured: bool
    blockchain_configured: bool


class HealthResponse(BaseModel):
    """Response model for GET /api/health."""

    status: str
    app_name: str
    environment: str
    database: DatabaseHealth
    services: ServicesConfigHealth
    timestamp: datetime


class FirmwareRecordResponse(BaseModel):
    """Serialized firmware metadata stored in SQLite."""

    id: int
    device_id: str
    firmware_version: str
    file_name: str
    file_size_bytes: int
    sha256_hash: str
    ipfs_cid: str | None = None
    pinata_pin_status: str
    tx_hash: str | None = None
    registration_status: str
    blockchain_verified: bool
    registered_on_chain_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class FirmwareListResponse(BaseModel):
    """Paginated/list wrapper for firmware records."""

    count: int
    items: list[FirmwareRecordResponse]


class DeviceResponse(BaseModel):
    """Registered device summary."""

    id: int
    device_id: str
    device_name: str | None = None
    hardware_type: str
    latest_version: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DeviceListResponse(BaseModel):
    """List wrapper for registered devices."""

    count: int
    items: list[DeviceResponse]


class BlockchainStatusResponse(BaseModel):
    """Connection and deployment status for the active Ethereum/Hardhat network."""

    connected: bool
    rpc_url: str
    chain_id: int | None = None
    latest_block: int | None = None
    contract_address: str | None = None
    contract_deployed: bool = False
    owner_address: str | None = None
    total_registrations: int | None = None
    error: str | None = None


class BlockchainRegisterRequest(BaseModel):
    """Request payload to register an uploaded firmware record on-chain."""

    device_id: str
    firmware_version: str
    ipfs_cid: str | None = None


class FirmwareRegisterBody(BaseModel):
    """Optional request payload for POST /api/firmware/{device_id}/register."""

    firmware_version: str | None = None
    ipfs_cid: str | None = None


class BlockchainMetadataResponse(BaseModel):
    """Trusted firmware metadata read directly from FirmwareRegistry.sol."""

    device_id: str
    firmware_version: str
    sha256_hash: str
    ipfs_cid: str
    registered_at: int
    registered_by: str
    is_registered: bool = True


class BlockchainTransactionResponse(BaseModel):
    """Serialized smart contract transaction history record."""

    id: int
    firmware_id: int | None = None
    device_id: str
    firmware_version: str
    tx_hash: str
    network: str
    chain_id: int
    contract_address: str
    status: str
    block_number: int | None = None
    gas_used: int | None = None
    error_message: str | None = None
    created_at: datetime
    confirmed_at: datetime | None = None

    model_config = {"from_attributes": True}


class BlockchainTransactionListResponse(BaseModel):
    """List wrapper for blockchain transaction records."""

    count: int
    items: list[BlockchainTransactionResponse]


class BlockchainRegistrationResponse(BaseModel):
    """Response returned after successful on-chain firmware registration."""

    message: str
    firmware: FirmwareRecordResponse
    transaction: BlockchainTransactionResponse


class DeviceVerificationRequest(BaseModel):
    """Verification payload when device_id is supplied in the URL path."""

    firmware_version: str
    reported_hash: str
    device_reported_status: str = "UNKNOWN"
    device_id: str | None = None


class VerificationRequest(BaseModel):
    """Request payload submitted by ESP32 (or test simulator) to verify firmware."""

    device_id: str
    firmware_version: str
    reported_hash: str
    device_reported_status: str = "UNKNOWN"


class VerificationResponse(BaseModel):
    """Authoritative backend verification result comparing reported hash vs blockchain."""

    id: int
    device_id: str
    firmware_version: str
    trusted_hash: str | None = None
    trusted_hash_source: str
    reported_hash: str
    device_reported_status: str
    backend_verified_status: str
    is_verified: bool
    notes: str | None = None
    verified_at: datetime

    model_config = {"from_attributes": True}


class VerificationHistoryResponse(BaseModel):
    """List wrapper for verification history records."""

    device_id: str
    count: int
    items: list[VerificationResponse]


class VerificationListResponse(BaseModel):
    """Global verification log list across all devices."""

    count: int
    items: list[VerificationResponse]


class DashboardSummaryResponse(BaseModel):
    """Aggregated system metrics for the Admin Dashboard overview."""

    total_devices: int
    total_firmware_versions: int
    total_blockchain_registrations: int
    total_verifications: int
    successful_verifications: int
    failed_verifications: int
    ipfs_configured: bool
    blockchain_status: BlockchainStatusResponse


