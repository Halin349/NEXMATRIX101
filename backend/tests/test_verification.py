"""Mocked API tests for Phase 6 blockchain registration and ESP32 firmware verification."""

import hashlib
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.database.connection import Base, get_db
from app.database.models import BlockchainTransaction, FirmwareRecord, VerificationLog
from app.main import app
from app.services.blockchain import (
    BlockchainConnectionError,
    BlockchainNotFoundError,
    BlockchainTransactionError,
)

SAMPLE_CID = "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"
SAMPLE_CONTRACT = "0x5FbDB2315678afecb367f032d93F642f64180aa3"
SAMPLE_OWNER = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
SAMPLE_TX_HASH = "0x" + "ab" * 32


@pytest.fixture()
def db_session_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create an isolated SQLite test database and return (client, SessionLocal)."""
    monkeypatch.setattr("app.api.firmware.LOCAL_STORAGE_DIR", tmp_path / "storage")
    db_file = tmp_path / "test_phase6.db"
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
        yield test_client, TestingSessionLocal
    app.dependency_overrides.clear()
    test_engine.dispose()


def _admin_headers() -> dict[str, str]:
    return {"X-API-Key": settings.ADMIN_API_KEY}


def _upload_sample_firmware(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    device_id: str = "ESP32-NODE-01",
    version: str = "1.0.0",
    payload: bytes = b"\xe9\x02\x00\x20ESP32_GENUINE_FW",
    pin_to_ipfs: bool = True,
) -> tuple[dict, str]:
    sha = hashlib.sha256(payload).hexdigest().lower()
    if pin_to_ipfs:
        monkeypatch.setattr(
            "app.api.firmware.upload_firmware_to_pinata",
            lambda **_kwargs: {
                "cid": SAMPLE_CID,
                "pin_size": len(payload),
                "timestamp": "2026-11-30T10:00:00Z",
                "gateway_url": f"https://gateway.pinata.cloud/ipfs/{SAMPLE_CID}",
            },
        )
    resp = client.post(
        "/api/firmware/upload",
        headers=_admin_headers(),
        data={
            "device_id": device_id,
            "firmware_version": version,
            "pin_to_ipfs": "true" if pin_to_ipfs else "false",
        },
        files={"file": (f"fw_{version}.bin", payload, "application/octet-stream")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json(), sha


def test_valid_firmware_registration_persists_sqlite_records(
    db_session_factory, monkeypatch: pytest.MonkeyPatch
):
    client, SessionLocal = db_session_factory
    _uploaded, sha = _upload_sample_firmware(client, monkeypatch)

    def fake_submit(device_id, firmware_version, sha256_hash, ipfs_cid, on_tx_submitted=None):
        if on_tx_submitted:
            on_tx_submitted(SAMPLE_TX_HASH, 31337, SAMPLE_CONTRACT, "localhost")
        return {
            "tx_hash": SAMPLE_TX_HASH,
            "chain_id": 31337,
            "network": "localhost",
            "contract_address": SAMPLE_CONTRACT,
            "block_number": 5,
            "gas_used": 285000,
            "onchain_metadata": {
                "device_id": device_id,
                "firmware_version": firmware_version,
                "sha256_hash": sha256_hash,
                "ipfs_cid": ipfs_cid,
                "registered_at": 1796033751,
                "registered_by": SAMPLE_OWNER,
                "is_registered": True,
            },
        }

    monkeypatch.setattr("app.api.blockchain.submit_firmware_registration", fake_submit)

    reg = client.post(
        "/api/firmware/ESP32-NODE-01/register",
        headers=_admin_headers(),
        json={"firmware_version": "1.0.0"},
    )
    assert reg.status_code == 200, reg.text
    body = reg.json()
    assert body["firmware"]["blockchain_verified"] is True
    assert body["firmware"]["registration_status"] == "BLOCKCHAIN_VERIFIED"
    assert body["firmware"]["tx_hash"] == SAMPLE_TX_HASH
    assert body["transaction"]["status"] == "CONFIRMED"
    assert body["transaction"]["block_number"] == 5
    assert body["transaction"]["gas_used"] == 285000

    with SessionLocal() as db:
        fw = db.query(FirmwareRecord).filter_by(device_id="ESP32-NODE-01").first()
        tx = db.query(BlockchainTransaction).filter_by(tx_hash=SAMPLE_TX_HASH).first()
        assert fw is not None and fw.blockchain_verified is True
        assert tx is not None and tx.status == "CONFIRMED"


def test_duplicate_registration_returns_conflict(
    db_session_factory, monkeypatch: pytest.MonkeyPatch
):
    client, _ = db_session_factory
    _upload_sample_firmware(client, monkeypatch)

    def fake_submit(device_id, firmware_version, sha256_hash, ipfs_cid, on_tx_submitted=None):
        if on_tx_submitted:
            on_tx_submitted(SAMPLE_TX_HASH, 31337, SAMPLE_CONTRACT, "localhost")
        return {
            "tx_hash": SAMPLE_TX_HASH,
            "chain_id": 31337,
            "network": "localhost",
            "contract_address": SAMPLE_CONTRACT,
            "block_number": 2,
            "gas_used": 250000,
            "onchain_metadata": {
                "device_id": device_id,
                "firmware_version": firmware_version,
                "sha256_hash": sha256_hash,
                "ipfs_cid": ipfs_cid,
                "registered_at": 1796033751,
                "registered_by": SAMPLE_OWNER,
                "is_registered": True,
            },
        }

    monkeypatch.setattr("app.api.blockchain.submit_firmware_registration", fake_submit)

    first = client.post(
        "/api/firmware/ESP32-NODE-01/register",
        headers=_admin_headers(),
    )
    assert first.status_code == 200

    second = client.post(
        "/api/firmware/ESP32-NODE-01/register",
        headers=_admin_headers(),
    )
    assert second.status_code == 409


def test_registration_rejects_missing_cid_and_invalid_metadata(
    db_session_factory, monkeypatch: pytest.MonkeyPatch
):
    client, _ = db_session_factory
    _upload_sample_firmware(client, monkeypatch, pin_to_ipfs=False)

    # No CID stored and none provided
    no_cid = client.post(
        "/api/firmware/ESP32-NODE-01/register",
        headers=_admin_headers(),
        json={"firmware_version": "1.0.0"},
    )
    assert no_cid.status_code == 409

    # Invalid CID override
    bad_cid = client.post(
        "/api/firmware/ESP32-NODE-01/register",
        headers=_admin_headers(),
        json={"firmware_version": "1.0.0", "ipfs_cid": "not-a-cid"},
    )
    assert bad_cid.status_code == 422

    # Invalid device ID / SemVer / missing API key
    assert (
        client.post(
            "/api/firmware/ESP32-NODE-01/register",
            json={"firmware_version": "1.0.0"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/blockchain/register",
            headers=_admin_headers(),
            json={"device_id": "bad id!", "firmware_version": "1.0.0"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/blockchain/register",
            headers=_admin_headers(),
            json={"device_id": "ESP32-NODE-01", "firmware_version": "v1.0"},
        ).status_code
        == 422
    )


def test_blockchain_unavailable_handling_on_register_and_verify(
    db_session_factory, monkeypatch: pytest.MonkeyPatch
):
    client, SessionLocal = db_session_factory
    _uploaded, sha = _upload_sample_firmware(client, monkeypatch)

    monkeypatch.setattr(
        "app.api.blockchain.submit_firmware_registration",
        lambda **_kwargs: (_ for _ in ()).throw(
            BlockchainConnectionError("Hardhat RPC offline")
        ),
    )
    reg_fail = client.post(
        "/api/firmware/ESP32-NODE-01/register",
        headers=_admin_headers(),
    )
    assert reg_fail.status_code == 503

    monkeypatch.setattr(
        "app.api.verification.get_onchain_firmware_metadata",
        lambda *_args: (_ for _ in ()).throw(
            BlockchainConnectionError("Hardhat RPC offline")
        ),
    )
    verify_resp = client.post(
        "/api/devices/ESP32-NODE-01/verification",
        json={
            "firmware_version": "1.0.0",
            "reported_hash": sha,
            "device_reported_status": "SUCCESS",
        },
    )
    assert verify_resp.status_code == 200
    body = verify_resp.json()
    assert body["is_verified"] is False
    assert body["backend_verified_status"] == "BLOCKCHAIN_UNAVAILABLE"
    assert body["trusted_hash"] is None

    with SessionLocal() as db:
        assert db.query(VerificationLog).count() == 1


def test_successful_verification_and_hash_mismatch_ignores_device_claim(
    db_session_factory, monkeypatch: pytest.MonkeyPatch
):
    client, _ = db_session_factory
    trusted_sha = hashlib.sha256(b"trusted-binary").hexdigest().lower()
    tampered_sha = hashlib.sha256(b"tampered-binary").hexdigest().lower()

    monkeypatch.setattr(
        "app.api.verification.get_onchain_firmware_metadata",
        lambda device_id, version: {
            "device_id": device_id,
            "firmware_version": version,
            "sha256_hash": trusted_sha,
            "ipfs_cid": SAMPLE_CID,
            "registered_at": 1796033751,
            "registered_by": SAMPLE_OWNER,
            "is_registered": True,
        },
    )

    # Authentic hash (even if device claims UNKNOWN) -> VERIFIED
    ok_resp = client.post(
        "/api/devices/ESP32-NODE-01/verification",
        json={
            "firmware_version": "1.0.0",
            "reported_hash": trusted_sha.upper(),
            "device_reported_status": "UNKNOWN",
        },
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["is_verified"] is True
    assert ok_resp.json()["backend_verified_status"] == "VERIFIED"
    assert ok_resp.json()["trusted_hash"] == trusted_sha
    assert ok_resp.json()["trusted_hash_source"] == "BLOCKCHAIN"

    # Tampered hash claiming SUCCESS -> backend must reject as MISMATCH
    bad_resp = client.post(
        "/api/verification-status",
        json={
            "device_id": "ESP32-NODE-01",
            "firmware_version": "1.0.0",
            "reported_hash": tampered_sha,
            "device_reported_status": "SUCCESS",
        },
    )
    assert bad_resp.status_code == 200
    bad_body = bad_resp.json()
    assert bad_body["is_verified"] is False
    assert bad_body["backend_verified_status"] == "MISMATCH"
    assert bad_body["device_reported_status"] == "SUCCESS"


def test_unknown_device_and_unknown_version_verification(
    db_session_factory, monkeypatch: pytest.MonkeyPatch
):
    client, _ = db_session_factory

    def fake_lookup(device_id, version):
        raise BlockchainNotFoundError(f"Missing {device_id} v{version}")

    monkeypatch.setattr(
        "app.api.verification.get_onchain_firmware_metadata", fake_lookup
    )

    unknown_dev = client.post(
        "/api/devices/ESP32-UNKNOWN-99/verification",
        json={"firmware_version": "1.0.0", "reported_hash": "a" * 64},
    )
    assert unknown_dev.status_code == 200
    assert unknown_dev.json()["is_verified"] is False
    assert unknown_dev.json()["backend_verified_status"] == "UNREGISTERED"

    unknown_ver = client.post(
        "/api/devices/ESP32-NODE-01/verification",
        json={"firmware_version": "9.9.9", "reported_hash": "b" * 64},
    )
    assert unknown_ver.status_code == 200
    assert unknown_ver.json()["is_verified"] is False
    assert unknown_ver.json()["backend_verified_status"] == "UNREGISTERED"


def test_verification_history_latest_status_and_invalid_requests(
    db_session_factory, monkeypatch: pytest.MonkeyPatch
):
    client, _ = db_session_factory
    trusted_sha = hashlib.sha256(b"fw-v1").hexdigest().lower()
    tampered_sha = hashlib.sha256(b"fw-tampered").hexdigest().lower()

    monkeypatch.setattr(
        "app.api.verification.get_onchain_firmware_metadata",
        lambda device_id, version: {
            "device_id": device_id,
            "firmware_version": version,
            "sha256_hash": trusted_sha,
            "ipfs_cid": SAMPLE_CID,
            "registered_at": 1796033751,
            "registered_by": SAMPLE_OWNER,
            "is_registered": True,
        },
    )

    # First authentic check, then tampered check
    client.post(
        "/api/devices/ESP32-HIST-01/verification",
        json={"firmware_version": "1.0.0", "reported_hash": trusted_sha},
    )
    client.post(
        "/api/devices/ESP32-HIST-01/verification",
        json={"firmware_version": "1.0.0", "reported_hash": tampered_sha},
    )

    latest = client.get("/api/devices/ESP32-HIST-01/verification-status")
    assert latest.status_code == 200
    assert latest.json()["backend_verified_status"] == "MISMATCH"

    latest_alias = client.get("/api/verification-status/ESP32-HIST-01")
    assert latest_alias.status_code == 200
    assert latest_alias.json()["id"] == latest.json()["id"]

    history = client.get("/api/devices/ESP32-HIST-01/verification-history")
    assert history.status_code == 200
    assert history.json()["count"] == 2
    assert history.json()["items"][0]["backend_verified_status"] == "MISMATCH"
    assert history.json()["items"][1]["backend_verified_status"] == "VERIFIED"

    # Invalid requests
    bad_hash = client.post(
        "/api/devices/ESP32-HIST-01/verification",
        json={"firmware_version": "1.0.0", "reported_hash": "0x" + trusted_sha},
    )
    assert bad_hash.status_code == 422

    mismatch_id = client.post(
        "/api/devices/ESP32-HIST-01/verification",
        json={
            "device_id": "ESP32-OTHER-02",
            "firmware_version": "1.0.0",
            "reported_hash": trusted_sha,
        },
    )
    assert mismatch_id.status_code == 422

    missing_latest = client.get("/api/devices/ESP32-NO-LOGS/verification-status")
    assert missing_latest.status_code == 404


def test_failed_blockchain_tx_updates_sqlite_transaction_log(
    db_session_factory, monkeypatch: pytest.MonkeyPatch
):
    client, SessionLocal = db_session_factory
    _upload_sample_firmware(client, monkeypatch)

    def failing_submit(device_id, firmware_version, sha256_hash, ipfs_cid, on_tx_submitted=None):
        if on_tx_submitted:
            on_tx_submitted(SAMPLE_TX_HASH, 31337, SAMPLE_CONTRACT, "localhost")
        raise BlockchainTransactionError(
            "Transaction reverted on-chain",
            tx_hash=SAMPLE_TX_HASH,
            block_number=9,
            gas_used=50000,
        )

    monkeypatch.setattr("app.api.blockchain.submit_firmware_registration", failing_submit)

    resp = client.post(
        "/api/firmware/ESP32-NODE-01/register",
        headers=_admin_headers(),
    )
    assert resp.status_code == 502

    with SessionLocal() as db:
        tx = db.query(BlockchainTransaction).filter_by(tx_hash=SAMPLE_TX_HASH).first()
        fw = db.query(FirmwareRecord).filter_by(device_id="ESP32-NODE-01").first()
        assert tx is not None and tx.status == "FAILED" and tx.block_number == 9
        assert fw is not None and fw.registration_status == "FAILED"


def test_dashboard_ui_and_inventory_endpoints_served(db_session_factory):
    client, _ = db_session_factory

    home = client.get("/")
    assert home.status_code == 200
    assert "NEXMATRIX" in home.text

    css = client.get("/css/styles.css")
    assert css.status_code == 200

    js = client.get("/js/app.js")
    assert js.status_code == 200

    info = client.get("/api/info")
    assert info.status_code == 200

    assert client.get("/api/devices").status_code == 200
    assert client.get("/api/verifications").status_code == 200
    assert client.get("/api/blockchain/transactions").status_code == 200
    assert client.get("/api/dashboard/summary").status_code == 200
