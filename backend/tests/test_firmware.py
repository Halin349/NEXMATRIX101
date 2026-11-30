"""API tests for firmware upload, SHA-256 metadata storage, and validation."""

import hashlib
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.database.connection import Base, get_db
from app.main import app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Provide an isolated TestClient backed by a temporary SQLite DB and storage dir."""
    monkeypatch.setattr("app.api.firmware.LOCAL_STORAGE_DIR", tmp_path / "storage")
    db_file = tmp_path / "test_firmware.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine
    )
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    test_engine.dispose()


def _admin_headers() -> dict[str, str]:
    return {"X-API-Key": settings.ADMIN_API_KEY}


def test_upload_valid_bin_and_retrieve(client: TestClient):
    payload_bytes = b"\xe9\x02\x00\x20VALID_ESP32_FIRMWARE_V1"
    expected_hash = hashlib.sha256(payload_bytes).hexdigest().lower()

    resp = client.post(
        "/api/firmware/upload",
        headers=_admin_headers(),
        data={
            "device_id": "esp32-test-01",
            "firmware_version": "1.0.0",
            "device_name": "Lab Node 1",
        },
        files={"file": ("sensor_v1.bin", payload_bytes, "application/octet-stream")},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["device_id"] == "ESP32-TEST-01"
    assert body["firmware_version"] == "1.0.0"
    assert body["sha256_hash"] == expected_hash
    assert body["file_size_bytes"] == len(payload_bytes)
    assert body["registration_status"] == "LOCAL_ONLY"
    assert body["blockchain_verified"] is False

    # List endpoint
    list_resp = client.get("/api/firmware")
    assert list_resp.status_code == 200
    assert list_resp.json()["count"] == 1

    # Device latest endpoints
    get_resp = client.get("/api/firmware/ESP32-TEST-01")
    assert get_resp.status_code == 200
    assert get_resp.json()["sha256_hash"] == expected_hash

    dev_resp = client.get("/api/devices/ESP32-TEST-01/firmware/latest")
    assert dev_resp.status_code == 200
    assert dev_resp.json()["sha256_hash"] == expected_hash


def test_upload_rejects_duplicate_device_and_version(client: TestClient):
    payload_bytes = b"\xe9\x02\x00\x20DUP_TEST"
    for expected_status in (201, 409):
        resp = client.post(
            "/api/firmware/upload",
            headers=_admin_headers(),
            data={"device_id": "ESP32-DUP-01", "firmware_version": "1.0.0"},
            files={"file": ("dup.bin", payload_bytes, "application/octet-stream")},
        )
        assert resp.status_code == expected_status


def test_upload_rejects_invalid_extension_and_empty_file(client: TestClient):
    bad_ext = client.post(
        "/api/firmware/upload",
        headers=_admin_headers(),
        data={"device_id": "ESP32-BAD-01", "firmware_version": "1.0.0"},
        files={"file": ("malware.txt", b"not a bin", "text/plain")},
    )
    assert bad_ext.status_code == 400

    empty_bin = client.post(
        "/api/firmware/upload",
        headers=_admin_headers(),
        data={"device_id": "ESP32-BAD-01", "firmware_version": "1.0.0"},
        files={"file": ("empty.bin", b"", "application/octet-stream")},
    )
    assert empty_bin.status_code == 400


def test_upload_rejects_invalid_metadata_and_missing_api_key(client: TestClient):
    no_key = client.post(
        "/api/firmware/upload",
        data={"device_id": "ESP32-AUTH-01", "firmware_version": "1.0.0"},
        files={"file": ("fw.bin", b"1234", "application/octet-stream")},
    )
    assert no_key.status_code == 401

    bad_semver = client.post(
        "/api/firmware/upload",
        headers=_admin_headers(),
        data={"device_id": "ESP32-AUTH-01", "firmware_version": "v1.0"},
        files={"file": ("fw.bin", b"1234", "application/octet-stream")},
    )
    assert bad_semver.status_code == 422


def test_pin_to_ipfs_fails_cleanly_when_credentials_missing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("app.services.ipfs.settings.PINATA_JWT", "")
    resp = client.post(
        "/api/firmware/upload",
        headers=_admin_headers(),
        data={
            "device_id": "ESP32-IPFS-01",
            "firmware_version": "1.0.0",
            "pin_to_ipfs": "true",
        },
        files={"file": ("ipfs_missing.bin", b"esp32-bin", "application/octet-stream")},
    )
    assert resp.status_code == 503
    assert "PINATA_JWT" in resp.json()["detail"]


def test_pin_and_download_from_ipfs_with_mocked_pinata(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    payload_bytes = b"\xe9\x04\x00\x20IPFS_VERIFIED_BIN"
    sample_cid = "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"

    def fake_upload(**_kwargs):
        return {
            "cid": sample_cid,
            "pin_size": len(payload_bytes),
            "timestamp": "2026-11-30T00:00:00Z",
            "gateway_url": f"https://gateway.pinata.cloud/ipfs/{sample_cid}",
        }

    monkeypatch.setattr("app.api.firmware.upload_firmware_to_pinata", fake_upload)
    monkeypatch.setattr("app.api.firmware.retrieve_firmware_from_ipfs", lambda cid: payload_bytes)

    up = client.post(
        "/api/firmware/upload",
        headers=_admin_headers(),
        data={
            "device_id": "ESP32-IPFS-02",
            "firmware_version": "1.0.0",
            "pin_to_ipfs": "true",
        },
        files={"file": ("ipfs_ok.bin", payload_bytes, "application/octet-stream")},
    )
    assert up.status_code == 201, up.text
    assert up.json()["ipfs_cid"] == sample_cid
    assert up.json()["pinata_pin_status"] == "PINNED"

    dl = client.get("/api/firmware/ESP32-IPFS-02/download")
    assert dl.status_code == 200
    assert dl.content == payload_bytes
    assert dl.headers["X-IPFS-CID"] == sample_cid
    assert dl.headers["X-Firmware-SHA256"] == hashlib.sha256(payload_bytes).hexdigest().lower()

    # Verify corrupted bytes from gateway are rejected
    monkeypatch.setattr("app.api.firmware.retrieve_firmware_from_ipfs", lambda cid: b"CORRUPTED")
    bad_dl = client.get("/api/firmware/ESP32-IPFS-02/download")
    assert bad_dl.status_code == 502

