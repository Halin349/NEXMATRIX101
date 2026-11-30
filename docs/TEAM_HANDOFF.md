# Team Integration & ESP32 Handoff Contract

This document is the single source of truth for **Member 1** (ESP32 DevKit V1, DHT11, Wi-Fi, HTTP) and **Member 2** (ESP32-side SHA-256 verification, Red/Green LED, Buzzer).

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

## 2. Backend Base URL (Local Wi-Fi / Hotspot Demo)

- Run the FastAPI backend on the team laptop listening on `0.0.0.0:8000`.
- ESP32 connects to the **same Wi-Fi network or mobile hotspot** as the laptop.
- Base URL on ESP32: `http://<LAPTOP_LAN_IP>:8000` (example: `http://192.168.1.25:8000`).
- **Do NOT put** Pinata JWTs, RPC URLs, or wallet private keys in ESP32 firmware. The ESP32 talks **only** to FastAPI.

---

## 3. Endpoints for Member 1 (Connectivity, Metadata & Firmware Download)

### A. Health Check — `GET /api/health` *(Live in Phase 1)*
Use on ESP32 boot to verify Wi-Fi + FastAPI reachability.

**Response (`200 OK`):**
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
    "blockchain_configured": false
  },
  "timestamp": "2026-11-30T07:15:00Z"
}
```

### B. Get Latest Firmware Metadata — `GET /api/firmware/{device_id}` *(Planned: Phase 2)*
Returns the latest firmware metadata stored for this `device_id`.

**Response (`200 OK`):**
```json
{
  "device_id": "ESP32-NODE-01",
  "firmware_version": "1.0.0",
  "file_name": "sensor_node_v1.0.0.bin",
  "file_size_bytes": 245760,
  "sha256_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "ipfs_cid": "QmExampleCid...",
  "registration_status": "BLOCKCHAIN_VERIFIED",
  "blockchain_verified": true,
  "tx_hash": "0x...",
  "created_at": "2026-11-30T07:15:00Z"
}
```

### C. Download Firmware Binary — `GET /api/firmware/{device_id}/download` *(Planned: Phase 3)*
Downloads the raw `.bin` bytes from IPFS via the backend (optional query param `?version=1.0.0`; defaults to latest version).
- **Response**: `200 OK`, `Content-Type: application/octet-stream`, raw `.bin` bytes.
- Also returns header `X-Firmware-SHA256` and `X-Firmware-Version`.

### D. Get Blockchain-Trusted Metadata — `GET /api/blockchain/metadata/{device_id}` *(Planned: Phase 6)*
Reads the trusted record directly from the `FirmwareRegistry` smart contract.

**Response (`200 OK`):**
```json
{
  "device_id": "ESP32-NODE-01",
  "firmware_version": "1.0.0",
  "sha256_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "ipfs_cid": "QmExampleCid...",
  "registered_at": 1796022900,
  "registered_by": "0x...",
  "is_registered": true
}
```

---

## 4. Endpoints for Member 2 (Hash Verification & LED/Buzzer Decision)

### Submit Verification Result — `POST /api/verification-status` *(Planned: Phase 6)*
Even if the ESP32 performs a local check and sends `"device_reported_status": "SUCCESS"`, **the backend independently compares `reported_hash` against the blockchain-trusted hash**.

**Request JSON:**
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

### How Member 2 Should Drive Hardware Indicators
- **Green LED ON, Buzzer OFF**: Only when HTTP status is `200` **AND** `"is_verified": true` (`"backend_verified_status": "VERIFIED"`).
- **Red LED ON + Buzzer Alert**: Whenever `"is_verified": false` (`"MISMATCH"`, `"UNREGISTERED"`, or `"BLOCKCHAIN_UNAVAILABLE"`) or if the HTTP call fails.

---

## 5. Phase Implementation Tracker

- [x] **Phase 1**: `GET /api/health` + SQLite schema live
- [ ] **Phase 2**: `POST /api/firmware/upload`, `GET /api/firmware`, `GET /api/firmware/{device_id}`
- [ ] **Phase 3**: Pinata/IPFS upload + `GET /api/firmware/{device_id}/download`
- [ ] **Phase 6**: `POST /api/verification-status`, `GET /api/verification-status/{device_id}`, `GET /api/blockchain/metadata/{device_id}`
