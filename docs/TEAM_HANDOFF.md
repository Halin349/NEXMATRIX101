# Team Integration & ESP32 Handoff Contract

This document is the single source of truth for **Member 1** (ESP32 DevKit V1, DHT11, Wi-Fi, HTTP) and **Member 2** (ESP32-side SHA-256 verification, Red/Green LED, Buzzer) integrating with the **NEXMATRIX** software backend built by **Members 3 & 4**.

> **Important Rule:** Do not change field names, casing, or hash formats without updating this document and notifying all team members.

---

## 1. Canonical Data Formats (Must Match Exactly)

| Field | Format Rule | Example |
| :--- | :--- | :--- |
| `device_id` | Uppercase letters, digits, `-` or `_` (3–64 chars, no spaces) | `"ESP32-NODE-01"` |
| `firmware_version` | Strict SemVer `MAJOR.MINOR.PATCH` (no `v` prefix) | `"1.0.0"` |
| `sha256_hash` | **64-character lowercase hex string** (no `0x` prefix in JSON) | `"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"` |
| Timestamps | ISO-8601 UTC | `"2026-11-30T07:15:00Z"` |

> **Critical Note for Member 2 (SHA-256 Calculation on ESP32):**
> Hash the **exact firmware binary byte length** downloaded from `/api/firmware/{device_id}/download`. Do **not** hash trailing `0xFF` padding bytes from an entire flash partition, or your ESP32 SHA-256 hash will differ from the uploaded `.bin` file's SHA-256 hash.

---

## 2. Backend Base URL & Authentication Rules

- Run the Hardhat local blockchain node (`npx hardhat node`) and FastAPI backend (`uvicorn app.main:app --host 0.0.0.0 --port 8000`).
- ESP32 connects to the **same Wi-Fi network or mobile hotspot** as the backend laptop.
- Base URL on ESP32: `http://<LAPTOP_LAN_IP>:8000` (configurable constant in firmware, e.g. `http://192.168.1.25:8000`).
- **Authentication**:
  - **Admin-only write endpoints** (`POST /api/firmware/upload`, `POST /api/firmware/{device_id}/ipfs`, `POST /api/firmware/{device_id}/register`, `POST /api/blockchain/register`) require the `X-API-Key` header.
  - **ESP32 device endpoints** (`GET /api/health`, `GET /api/firmware/{device_id}`, `GET /api/devices/{device_id}/firmware/latest`, `GET /api/firmware/{device_id}/download`, `GET /api/blockchain/metadata/{device_id}`, `POST /api/verification-status`, `POST /api/devices/{device_id}/verification`, `GET /api/devices/{device_id}/verification-status`) do **NOT** require `X-API-Key`.
- **Do NOT put** Pinata JWTs, RPC URLs, `ADMIN_API_KEY`, or wallet private keys in ESP32 firmware. The ESP32 talks **only** to FastAPI.

---

## 3. Endpoints for Member 1 (Connectivity, Metadata & Firmware Download)

### A. Health Check — `GET /api/health`
Use on ESP32 boot to verify Wi-Fi + FastAPI reachability.

**Response (`200 OK`, or `503` if database unhealthy):**
```json
{
  "status": "healthy",
  "app_name": "Firmware Integrity Verification System",
  "environment": "development",
  "database": {
    "connected": true,
    "engine": "sqlite",
    "error": null
  },
  "services": {
    "ipfs_configured": false,
    "blockchain_configured": true
  },
  "timestamp": "2026-11-30T07:15:00Z"
}
```

### B. Get Latest Firmware Metadata — `GET /api/firmware/{device_id}` or `GET /api/devices/{device_id}/firmware/latest`
Returns the latest firmware metadata stored in SQLite for `device_id` (optional `?version=1.0.0` on `/api/firmware/{device_id}`). Returns `404` if not found.

**Response (`200 OK`):**
```json
{
  "id": 1,
  "device_id": "ESP32-NODE-01",
  "firmware_version": "1.0.0",
  "file_name": "sensor_node_v1.0.0.bin",
  "file_size_bytes": 245760,
  "sha256_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "ipfs_cid": "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi",
  "pinata_pin_status": "PINNED",
  "tx_hash": "0x...",
  "registration_status": "BLOCKCHAIN_VERIFIED",
  "blockchain_verified": true,
  "registered_on_chain_at": "2026-11-30T07:16:00Z",
  "created_at": "2026-11-30T07:15:00Z"
}
```

### C. Download Firmware Binary — `GET /api/firmware/{device_id}/download`
Downloads the raw `.bin` bytes from IPFS via the backend (optional `?version=1.0.0`; defaults to latest).
- **Response (`200 OK`)**: `Content-Type: application/octet-stream`, raw `.bin` bytes.
- Headers returned: `X-Firmware-SHA256`, `X-Firmware-Version`, `X-IPFS-CID`.
- Error codes: `404` (firmware record not found), `409` (no IPFS CID stored yet), `502` (gateway error or SHA-256 mismatch).

### D. Get Blockchain-Trusted Metadata — `GET /api/blockchain/metadata/{device_id}` (or `GET /api/blockchain/firmware/{device_id}/{version}`)
Reads the trusted record directly from `FirmwareRegistry.sol` (optional `?version=1.0.0` on `/metadata/{device_id}`).
- Error codes: `404` (not registered on-chain), `503` (blockchain node unavailable).

**Response (`200 OK`):**
```json
{
  "device_id": "ESP32-NODE-01",
  "firmware_version": "1.0.0",
  "sha256_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "ipfs_cid": "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi",
  "registered_at": 1796022900,
  "registered_by": "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266",
  "is_registered": true
}
```

---

## 4. Endpoints for Member 2 (Hash Verification & LED/Buzzer Decision)

### Submit Verification Result
Both routes execute the identical backend verification pipeline:
- `POST /api/verification-status` *(body includes `device_id`)*
- `POST /api/devices/{device_id}/verification` *(path specifies `device_id`)*

Even if the ESP32 sends `"device_reported_status": "SUCCESS"`, **the backend independently compares `reported_hash` against the blockchain-trusted hash**.

**Request JSON (`POST /api/verification-status`):**
```json
{
  "device_id": "ESP32-NODE-01",
  "firmware_version": "1.0.0",
  "reported_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "device_reported_status": "SUCCESS"
}
```

**Response JSON (`200 OK`):**
```json
{
  "id": 1,
  "device_id": "ESP32-NODE-01",
  "firmware_version": "1.0.0",
  "trusted_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "trusted_hash_source": "BLOCKCHAIN",
  "reported_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "device_reported_status": "SUCCESS",
  "backend_verified_status": "VERIFIED",
  "is_verified": true,
  "notes": "Reported SHA-256 matches blockchain-registered firmware hash.",
  "verified_at": "2026-11-30T07:20:00Z"
}
```

**Error / Failure Verdicts:**
- `422 Unprocessable Content`: Invalid `device_id`, `firmware_version`, or malformed `reported_hash` (e.g. `0x` prefix or wrong length).
- `200 OK` with `"is_verified": false` and `"backend_verified_status"` set to:
  - `"MISMATCH"` — firmware was modified or corrupted.
  - `"UNREGISTERED"` — device/version not registered in `FirmwareRegistry.sol`.
  - `"BLOCKCHAIN_UNAVAILABLE"` — local Hardhat/RPC node offline.

### Read Verification Status & History
- `GET /api/devices/{device_id}/verification-status` (or `GET /api/verification-status/{device_id}`) — latest verification verdict (`404` if none).
- `GET /api/devices/{device_id}/verification-history` — chronological audit log (`200 OK`).

### How Member 2 Should Drive Hardware Indicators
- **Green LED ON, Buzzer OFF**: Only when HTTP status is `200` **AND** `"is_verified": true` (`"backend_verified_status": "VERIFIED"`).
- **Red LED ON + Buzzer Alert**: Whenever `"is_verified": false` (`"MISMATCH"`, `"UNREGISTERED"`, or `"BLOCKCHAIN_UNAVAILABLE"`) or if the HTTP call fails.

---

## 5. Software Integration Testing Before Hardware Integration

Members 1 & 2 can test their laptop-side HTTP workflow immediately using the Python simulator:

```bash
# Authentic firmware check (Green LED)
python scripts/esp32_simulator.py --device ESP32-NODE-01 --version 1.0.0 --mode authentic

# Tampered firmware claiming SUCCESS (Red LED + Buzzer)
python scripts/esp32_simulator.py --device ESP32-NODE-01 --version 1.0.0 --mode tampered --claim-success
```

---

## 6. Phase Implementation Tracker

- [x] **Phase 1**: `GET /api/health` + SQLite schema live
- [x] **Phase 2**: `POST /api/firmware/upload`, `GET /api/firmware`, `GET /api/firmware/{device_id}`, `GET /api/devices/{device_id}/firmware/latest`
- [x] **Phase 3**: Pinata/IPFS upload + `POST /api/firmware/{device_id}/ipfs` + `GET /api/firmware/{device_id}/download` + `GET /api/ipfs/{cid}`
- [x] **Phase 4**: `FirmwareRegistry.sol` + Hardhat test suite (6/6 passing)
- [x] **Phase 5**: Local Hardhat deployment + `web3.py` integration
- [x] **Phase 6**: On-chain registration + verification APIs + ESP32 simulator
- [x] **Phase 7**: HTML/CSS/Vanilla JS Admin Dashboard mounted at `/`
