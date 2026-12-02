"""ESP32 hardware software-side simulator for NEXMATRIX verification testing.

Simulates an ESP32 node checking backend health, fetching firmware/blockchain
metadata, computing SHA-256 of a firmware binary (or tampering with it),
submitting verification requests to FastAPI, and driving virtual LED/buzzer state.

Usage examples:
  python scripts/esp32_simulator.py --device ESP32-NODE-01 --version 1.0.0 --mode authentic
  python scripts/esp32_simulator.py --device ESP32-NODE-01 --version 1.0.0 --mode tampered
  python scripts/esp32_simulator.py --device ESP32-NODE-01 --version 1.0.0 --file path/to/fw.bin
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path
import urllib.error
import urllib.request


def _request_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {"detail": body}


def _sha256_file(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def main() -> int:
    parser = argparse.ArgumentParser(description="NEXMATRIX ESP32 Verification Simulator")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="FastAPI backend URL")
    parser.add_argument("--device", default="ESP32-NODE-01", help="Canonical device ID")
    parser.add_argument("--version", default="1.0.0", help="Firmware SemVer version")
    parser.add_argument(
        "--mode",
        choices=["authentic", "tampered"],
        default="authentic",
        help="Simulation mode when --file is not supplied",
    )
    parser.add_argument("--file", type=Path, default=None, help="Optional local .bin path to hash")
    parser.add_argument(
        "--claim-success",
        action="store_true",
        help="Send device_reported_status=SUCCESS even when tampered (tests backend independence)",
    )
    args = parser.parse_args()

    base = args.base_url.rstrip("/")

    # 1. Health check
    health_code, health = _request_json(f"{base}/api/health")
    print(f"[1/4] GET /api/health -> HTTP {health_code} ({health.get('status')})")
    if health_code != 200:
        print("Backend unhealthy or unreachable. Hardware fallback: RED LED ON + BUZZER ALERT")
        return 1

    # 2. Fetch trusted metadata from backend/blockchain
    meta_code, meta = _request_json(
        f"{base}/api/blockchain/metadata/{args.device}?version={args.version}"
    )
    print(f"[2/4] GET /api/blockchain/metadata/{args.device} -> HTTP {meta_code}")
    if meta_code == 200:
        print(f"      On-chain trusted SHA-256: {meta['sha256_hash']}")
    else:
        print(f"      Metadata notice: {meta.get('detail', meta)}")

    # 3. Determine ESP32-reported SHA-256
    if args.file:
        reported_hash = _sha256_file(args.file)
        print(f"[3/4] Computed SHA-256 from {args.file}: {reported_hash}")
    elif meta_code == 200 and args.mode == "authentic":
        reported_hash = meta["sha256_hash"]
        print(f"[3/4] Simulating authentic flash SHA-256: {reported_hash}")
    else:
        reported_hash = hashlib.sha256(
            f"TAMPERED-{args.device}-{args.version}".encode("utf-8")
        ).hexdigest().lower()
        print(f"[3/4] Simulating tampered flash SHA-256:  {reported_hash}")

    device_status = "SUCCESS" if (args.mode == "authentic" or args.claim_success) else "FAILED"

    # 4. Submit verification result to backend
    v_code, v_body = _request_json(
        f"{base}/api/devices/{args.device}/verification",
        method="POST",
        payload={
            "firmware_version": args.version,
            "reported_hash": reported_hash,
            "device_reported_status": device_status,
        },
    )
    print(f"[4/4] POST /api/devices/{args.device}/verification -> HTTP {v_code}")
    print(json.dumps(v_body, indent=2))

    if v_code == 200 and v_body.get("is_verified") is True:
        print("\n[HARDWARE INDICATOR] GREEN LED: ON | RED LED: OFF | BUZZER: OFF (VERIFIED)")
        return 0

    print("\n[HARDWARE INDICATOR] GREEN LED: OFF | RED LED: ON | BUZZER: ALERT (NOT VERIFIED)")
    return 2


if __name__ == "__main__":
    sys.exit(main())
