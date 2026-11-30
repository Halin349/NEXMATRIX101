"""SHA-256 hashing and constant-time hash comparison services."""

import hashlib
import hmac
import re
from typing import BinaryIO

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def calculate_sha256_bytes(data: bytes) -> str:
    """Return the lowercase 64-character SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(data).hexdigest().lower()


def calculate_sha256_stream(file_obj: BinaryIO, chunk_size: int = 65536) -> tuple[str, int]:
    """Stream a binary file object and return (sha256_hex, total_bytes)."""
    digest = hashlib.sha256()
    total_bytes = 0
    while True:
        chunk = file_obj.read(chunk_size)
        if not chunk:
            break
        digest.update(chunk)
        total_bytes += len(chunk)
    return digest.hexdigest().lower(), total_bytes


def sha256_hex_to_bytes32(sha256_hex: str) -> bytes:
    """Convert a 64-char hex SHA-256 string into 32 bytes for Solidity bytes32."""
    cleaned = sha256_hex.strip().lower()
    if cleaned.startswith("0x"):
        cleaned = cleaned[2:]
    if not _HEX64_RE.match(cleaned):
        raise ValueError("SHA-256 hex string must be exactly 64 hex characters.")
    return bytes.fromhex(cleaned)


def bytes32_to_sha256_hex(raw_bytes: bytes) -> str:
    """Convert a 32-byte Solidity bytes32 value into a 64-char lowercase hex string."""
    if len(raw_bytes) != 32:
        raise ValueError(f"Expected 32 bytes for bytes32 hash, got {len(raw_bytes)}.")
    return raw_bytes.hex().lower()


def compare_hashes(trusted_hash: str | None, reported_hash: str | None) -> bool:
    """Compare two SHA-256 hex hashes safely in constant time."""
    if not trusted_hash or not reported_hash:
        return False

    norm_trusted = trusted_hash.strip().lower()
    norm_reported = reported_hash.strip().lower()

    if not (_HEX64_RE.match(norm_trusted) and _HEX64_RE.match(norm_reported)):
        return False

    return hmac.compare_digest(norm_trusted, norm_reported)
