"""Live integration test against a running local Hardhat node.

These tests are explicitly separated from mocked unit/API tests and require a
running Hardhat RPC node with FirmwareRegistry deployed (configured in backend/.env).
If the local blockchain node is unreachable, the live suite skips cleanly.
"""

import hashlib
import uuid
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.database.connection import Base, get_db
from app.main import app
from app.services.blockchain import get_blockchain_status

TEST_CID = "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"


@pytest.fixture()
def live_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    status = get_blockchain_status()
    if not status["connected"] or not status["contract_deployed"]:
        pytest.skip(f"Live Hardhat node not available: {status.get('error')}")

    monkeypatch.setattr("app.api.firmware.LOCAL_STORAGE_DIR", tmp_path / "storage")
    db_file = tmp_path / "live_e2e.db"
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


def test_live_end_to_end_upload_register_and_verify(live_client: TestClient):
    unique_suffix = uuid.uuid4().hex[:6].upper()
    device_id = f"ESP32-LIVE-{unique_suffix}"
    version = "1.0.0"
    fw_bytes = f"NEXMATRIX-LIVE-E2E-{unique_suffix}".encode("utf-8")
    expected_sha = hashlib.sha256(fw_bytes).hexdigest().lower()
    tampered_sha = hashlib.sha256(fw_bytes + b"-TAMPERED").hexdigest().lower()
    headers = {"X-API-Key": settings.ADMIN_API_KEY}

    # 1. Blockchain status endpoint
    status_resp = live_client.get("/api/blockchain/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["connected"] is True
    assert status_resp.json()["contract_deployed"] is True

    # 2. Upload firmware .bin locally (Pinata not required for local chain E2E)
    up_resp = live_client.post(
        "/api/firmware/upload",
        headers=headers,
        data={"device_id": device_id, "firmware_version": version},
        files={"file": ("live_fw.bin", fw_bytes, "application/octet-stream")},
    )
    assert up_resp.status_code == 201, up_resp.text
    assert up_resp.json()["sha256_hash"] == expected_sha

    # 3. Register on live Hardhat FirmwareRegistry.sol using explicit test CID
    reg_resp = live_client.post(
        f"/api/firmware/{device_id}/register",
        headers=headers,
        json={"firmware_version": version, "ipfs_cid": TEST_CID},
    )
    assert reg_resp.status_code == 200, reg_resp.text
    reg_body = reg_resp.json()
    assert reg_body["firmware"]["blockchain_verified"] is True
    assert reg_body["transaction"]["status"] == "CONFIRMED"
    assert reg_body["transaction"]["tx_hash"].startswith("0x")

    # 4. Read back trusted metadata from blockchain API
    meta_resp = live_client.get(f"/api/blockchain/firmware/{device_id}/{version}")
    assert meta_resp.status_code == 200, meta_resp.text
    assert meta_resp.json()["sha256_hash"] == expected_sha
    assert meta_resp.json()["ipfs_cid"] == TEST_CID

    # 5. Scenario 1: Authentic firmware -> VERIFIED
    ok_verify = live_client.post(
        f"/api/devices/{device_id}/verification",
        json={
            "firmware_version": version,
            "reported_hash": expected_sha,
            "device_reported_status": "SUCCESS",
        },
    )
    assert ok_verify.status_code == 200
    assert ok_verify.json()["is_verified"] is True
    assert ok_verify.json()["backend_verified_status"] == "VERIFIED"

    # 6. Scenario 2: Tampered firmware claiming SUCCESS -> MISMATCH
    bad_verify = live_client.post(
        f"/api/devices/{device_id}/verification",
        json={
            "firmware_version": version,
            "reported_hash": tampered_sha,
            "device_reported_status": "SUCCESS",
        },
    )
    assert bad_verify.status_code == 200
    assert bad_verify.json()["is_verified"] is False
    assert bad_verify.json()["backend_verified_status"] == "MISMATCH"

    # 7. Verification history & dashboard summary
    hist_resp = live_client.get(f"/api/devices/{device_id}/verification-history")
    assert hist_resp.status_code == 200
    assert hist_resp.json()["count"] == 2

    summary_resp = live_client.get("/api/dashboard/summary")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["successful_verifications"] >= 1
    assert summary_resp.json()["failed_verifications"] >= 1
