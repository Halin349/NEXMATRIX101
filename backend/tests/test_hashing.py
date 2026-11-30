"""Unit tests for SHA-256 hashing and hash conversion/comparison utilities."""

import hashlib
import io
import pytest

from app.services.hashing import (
    bytes32_to_sha256_hex,
    calculate_sha256_bytes,
    calculate_sha256_stream,
    compare_hashes,
    sha256_hex_to_bytes32,
)


def test_calculate_sha256_bytes_matches_hashlib():
    sample = b"\xe9\x03\x02\x20ESP32_TEST_FIRMWARE_BINARY"
    expected = hashlib.sha256(sample).hexdigest().lower()
    result = calculate_sha256_bytes(sample)
    assert result == expected
    assert len(result) == 64


def test_calculate_sha256_stream_matches_bytes():
    sample = b"firmware-chunk-" * 5000
    stream = io.BytesIO(sample)
    digest, total_bytes = calculate_sha256_stream(stream, chunk_size=1024)
    assert total_bytes == len(sample)
    assert digest == calculate_sha256_bytes(sample)


def test_bytes32_round_trip():
    original_hex = hashlib.sha256(b"roundtrip").hexdigest().lower()
    raw = sha256_hex_to_bytes32(original_hex)
    assert isinstance(raw, bytes)
    assert len(raw) == 32
    assert bytes32_to_sha256_hex(raw) == original_hex


def test_sha256_hex_to_bytes32_rejects_invalid_hex():
    with pytest.raises(ValueError):
        sha256_hex_to_bytes32("not-a-valid-hash")


def test_compare_hashes_handles_case_and_mismatch():
    digest = hashlib.sha256(b"esp32").hexdigest()
    assert compare_hashes(digest.lower(), digest.upper()) is True
    assert compare_hashes(digest, "0" * 64) is False
    assert compare_hashes(digest, "short") is False
    assert compare_hashes(None, digest) is False
