<<<<<<< HEAD
# NEXMATRIX — Firmware Integrity Verification System

**NEXMATRIX** is an end-to-end firmware integrity verification system built to protect ESP32-based IoT devices from unauthorized, corrupted, or tampered firmware using **SHA-256 cryptographic hashing**, **IPFS/Pinata decentralized storage**, **Ethereum-compatible smart contracts (Solidity + Hardhat)**, **FastAPI**, **SQLite**, and a **cybersecurity-themed Admin Dashboard**.

---

## Architecture Overview

```
+-------------------+      HTTPS / Pinata API      +---------------------+
|  Admin Dashboard  | ---------------------------> |  IPFS / Pinata      |
|  (HTML/CSS/JS)    |                              |  (Firmware .bin)    |
+---------+---------+                              +----------+----------+
          |                                                   ^
          | REST API (X-API-Key for Admin writes)             | CID
          v                                                   |
+---------+---------------------------------------------------+----------+
|                         FastAPI Backend                                |
|  - SHA-256 Hashing & Constant-Time Comparison                          |
|  - Firmware Upload, Validation (.bin, SemVer, Device ID)               |
|  - SQLite Persistence (devices, firmware, txs, verification_logs)      |
|  - web3.py Smart Contract Integration                                  |
+---------+---------------------------------------------------+----------+
          |                                                   ^
          | JSON-RPC (web3.py)                                | HTTP REST
          v                                                   |
+---------+-------------------+                    +----------+----------+
|  FirmwareRegistry.sol       |                    |  ESP32 Hardware     |
|  (Hardhat Local EVM Node)   |                    |  (Members 1 & 2)    |
+-----------------------------+                    +---------------------+
```

### Core Verification Workflow

1. **Upload & Hash**: Admin uploads a compiled `.bin` firmware file; FastAPI validates the metadata and calculates the SHA-256 digest.
2. **Decentralized Storage (Optional)**: FastAPI pins the `.bin` binary to IPFS via Pinata and stores the returned CID.
3. **On-Chain Registration**: FastAPI signs and submits `registerFirmware(deviceId, version, sha256Hash, ipfsCid)` to `FirmwareRegistry.sol` and confirms the transaction receipt.
4. **Device Verification**: An ESP32 device independently hashes its firmware and submits `reported_hash` to FastAPI. The backend **never trusts** a device-reported `SUCCESS` flag—it queries the trusted hash from `FirmwareRegistry.sol`, performs constant-time comparison, logs the result in SQLite, and returns an authoritative `VERIFIED` or `MISMATCH` verdict.

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend API** | Python 3.14, FastAPI, Uvicorn, SQLAlchemy, Pydantic, httpx, web3.py |
| **Database** | SQLite (`devices`, `firmware_records`, `blockchain_transactions`, `verification_logs`) |
| **Blockchain** | Solidity 0.8.24, OpenZeppelin Contracts (`Ownable`), Hardhat, Ethers.js |
| **Decentralized Storage** | IPFS via Pinata API & Gateway |
| **Frontend Dashboard** | HTML5, CSS3, Vanilla JavaScript (served by FastAPI) |
| **Testing** | Pytest (`TestClient`), Hardhat Chai/Mocha test suite |

---

## Project Structure

```
firmware-integrity-system/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routers (firmware, blockchain, verification)
│   │   ├── core/           # Environment configuration & admin API key auth
│   │   ├── database/       # SQLAlchemy engine, ORM models, Pydantic schemas
│   │   ├── services/       # Hashing, Pinata/IPFS, and web3.py blockchain services
│   │   ├── utils/          # Input validators (device ID, SemVer, SHA-256, .bin)
│   │   └── main.py         # FastAPI entry point & static dashboard mount
│   ├── tests/              # Pytest unit, API, and integration tests
│   ├── .env.example        # Backend environment template
│   └── requirements.txt    # Python dependencies
├── blockchain/
│   ├── contracts/          # FirmwareRegistry.sol
│   ├── scripts/            # Hardhat deployment script (deploy.js)
│   ├── test/               # Hardhat Solidity unit tests
│   ├── deployments/        # Exported ABI and contract address JSON (git-tracked or local)
│   ├── hardhat.config.js   # Solidity 0.8.24 & network configuration
│   ├── package.json        # Node dependencies
│   └── .env.example        # Blockchain environment template
├── frontend/               # Admin Dashboard (HTML, CSS, Vanilla JS)
├── docs/
│   └── TEAM_HANDOFF.md     # Hardware/Software integration contract for ESP32 team
├── scripts/
│   └── esp32_simulator.py  # Software-side ESP32 verification simulator
├── .gitignore
└── README.md
```

---

## Team Responsibilities

- **Members 1 & 2 — Hardware Team**: ESP32 DevKit setup, Wi-Fi connectivity, HTTP client integration with FastAPI, device-side SHA-256 calculation, and LED/buzzer indicators.
- **Members 3 & 4 — Software Team**: FastAPI backend, SQLite database, SHA-256 hashing & verification, Pinata/IPFS integration, `FirmwareRegistry.sol` smart contract, Hardhat deployment, `web3.py` integration, Admin Dashboard, testing, and documentation.

---

## Local Setup Instructions

### 1. Environment Templates

Copy the example environment files and populate local development values (never commit `.env` files):

```bash
cp backend/.env.example backend/.env
cp blockchain/.env.example blockchain/.env
```

### 2. Blockchain Setup (Hardhat)

```bash
cd blockchain
npm install
npx hardhat compile
npx hardhat test
```

Start a persistent local Hardhat node in a dedicated terminal:

```bash
npx hardhat node
```

In another terminal, deploy `FirmwareRegistry.sol` to the local node:

```bash
npm run deploy:local
```

### 3. Backend Setup (FastAPI)

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
pytest -v
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 4. Access

- **Admin Dashboard**: `http://127.0.0.1:8000/`
- **Interactive API Docs (Swagger)**: `http://127.0.0.1:8000/docs`
- **Health Check**: `http://127.0.0.1:8000/api/health`

---

## Security Notes

- Never commit `.env`, private keys, `PINATA_JWT`, or real API keys.
- Local Hardhat accounts are strictly for local development and testing—never use them on public mainnets.
- All admin write endpoints require the `X-API-Key` header matching `ADMIN_API_KEY`.
- The ESP32 device communicates exclusively with FastAPI and never stores wallet keys or Pinata credentials.
=======
# NexMatrix
>>>>>>> origin/main
