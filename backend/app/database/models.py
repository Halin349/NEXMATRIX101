"""SQLAlchemy ORM models for devices, firmware, blockchain txs, and verifications."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


def _utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class Device(Base):
    """Registered IoT/ESP32 device tracked by the system."""

    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    device_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    device_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    hardware_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="ESP32-DevKit-V1"
    )
    latest_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    firmware_records: Mapped[list["FirmwareRecord"]] = relationship(
        back_populates="device",
        cascade="all, delete-orphan",
    )


class FirmwareRecord(Base):
    """Uploaded firmware binary metadata, IPFS CID, and on-chain registration state."""

    __tablename__ = "firmware_records"
    __table_args__ = (
        UniqueConstraint(
            "device_id",
            "firmware_version",
            name="uq_device_firmware_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    device_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("devices.device_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    firmware_version: Mapped[str] = mapped_column(String(32), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    # IPFS / Pinata tracking
    ipfs_cid: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pinata_pin_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="NOT_UPLOADED"
    )

    # Blockchain registration tracking (only True after receipt + on-chain check)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    registration_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="LOCAL_ONLY"
    )
    blockchain_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    registered_on_chain_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    device: Mapped["Device"] = relationship(back_populates="firmware_records")
    transactions: Mapped[list["BlockchainTransaction"]] = relationship(
        back_populates="firmware",
        cascade="all, delete-orphan",
    )


class BlockchainTransaction(Base):
    """Audit log of smart contract transactions (pending, confirmed, failed)."""

    __tablename__ = "blockchain_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firmware_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("firmware_records.id", ondelete="SET NULL"),
        nullable=True,
    )
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    firmware_version: Mapped[str] = mapped_column(String(32), nullable=False)
    tx_hash: Mapped[str] = mapped_column(
        String(66), unique=True, nullable=False, index=True
    )
    network: Mapped[str] = mapped_column(String(64), nullable=False, default="localhost")
    chain_id: Mapped[int] = mapped_column(Integer, nullable=False, default=31337)
    contract_address: Mapped[str] = mapped_column(String(42), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    block_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gas_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    firmware: Mapped["FirmwareRecord | None"] = relationship(
        back_populates="transactions"
    )


class VerificationLog(Base):
    """History of ESP32 firmware verification checks (device claim vs backend result)."""

    __tablename__ = "verification_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    firmware_version: Mapped[str] = mapped_column(String(32), nullable=False)
    trusted_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trusted_hash_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="NONE"
    )
    reported_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    device_reported_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="UNKNOWN"
    )
    backend_verified_status: Mapped[str] = mapped_column(String(32), nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
