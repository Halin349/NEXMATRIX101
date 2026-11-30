"""Application configuration loaded from backend/.env."""

import logging
import os
from pathlib import Path
from dotenv import load_dotenv

# Resolve key directories so paths work regardless of current working directory
CORE_DIR = Path(__file__).resolve().parent
APP_DIR = CORE_DIR.parent
BACKEND_DIR = APP_DIR.parent
PROJECT_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
ENV_FILE = BACKEND_DIR / ".env"

# Load environment variables from backend/.env if present
load_dotenv(dotenv_path=ENV_FILE)


def _resolve_database_url(raw_url: str) -> str:
    """Resolve relative SQLite file URLs relative to the backend directory."""
    prefix = "sqlite:///./"
    if raw_url.startswith(prefix):
        relative_path = raw_url[len(prefix):]
        db_path = (BACKEND_DIR / relative_path).resolve()
        return f"sqlite:///{db_path.as_posix()}"
    return raw_url


def _resolve_backend_relative_path(raw_path: str) -> Path:
    """Resolve a relative path against backend/ into an absolute Path."""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    return (BACKEND_DIR / candidate).resolve()


class Settings:
    """Central settings object read from environment variables."""

    def __init__(self) -> None:
        self.APP_NAME: str = os.getenv(
            "APP_NAME", "Firmware Integrity Verification System"
        )
        self.APP_ENV: str = os.getenv("APP_ENV", "development")
        self.HOST: str = os.getenv("HOST", "0.0.0.0")
        self.PORT: int = int(os.getenv("PORT", "8000"))
        self.LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()

        self.ADMIN_API_KEY: str = os.getenv("ADMIN_API_KEY", "")

        raw_db_url = os.getenv("DATABASE_URL", "sqlite:///./firmware_system.db")
        self.DATABASE_URL: str = _resolve_database_url(raw_db_url)

        self.MAX_FIRMWARE_SIZE_BYTES: int = int(
            os.getenv("MAX_FIRMWARE_SIZE_BYTES", str(16 * 1024 * 1024))
        )
        raw_exts = os.getenv("ALLOWED_FIRMWARE_EXTENSIONS", ".bin")
        self.ALLOWED_FIRMWARE_EXTENSIONS: tuple[str, ...] = tuple(
            ext.strip().lower() for ext in raw_exts.split(",") if ext.strip()
        )

        # Pinata / IPFS settings (Phase 3)
        self.PINATA_JWT: str = os.getenv("PINATA_JWT", "").strip()
        self.PINATA_API_URL: str = os.getenv(
            "PINATA_API_URL", "https://api.pinata.cloud"
        ).rstrip("/")
        self.PINATA_GATEWAY_URL: str = os.getenv(
            "PINATA_GATEWAY_URL", "https://gateway.pinata.cloud/ipfs"
        ).rstrip("/")

        # Blockchain / Web3 settings (Phase 5)
        self.BLOCKCHAIN_RPC_URL: str = os.getenv(
            "BLOCKCHAIN_RPC_URL", "http://127.0.0.1:8545"
        ).strip()
        self.CONTRACT_ADDRESS: str = os.getenv("CONTRACT_ADDRESS", "").strip()
        raw_abi_path = os.getenv(
            "CONTRACT_ABI_PATH", "../blockchain/deployments/local-deployment.json"
        )
        self.CONTRACT_ABI_PATH: Path = _resolve_backend_relative_path(raw_abi_path)
        self.ADMIN_WALLET_ADDRESS: str = os.getenv("ADMIN_WALLET_ADDRESS", "").strip()
        self.ADMIN_WALLET_PRIVATE_KEY: str = os.getenv(
            "ADMIN_WALLET_PRIVATE_KEY", ""
        ).strip()
        self.BLOCKCHAIN_CHAIN_ID: int = int(os.getenv("BLOCKCHAIN_CHAIN_ID", "31337"))

    @property
    def is_ipfs_configured(self) -> bool:
        """Return True when a Pinata JWT is supplied."""
        return bool(self.PINATA_JWT)

    @property
    def is_blockchain_configured(self) -> bool:
        """Return True when RPC URL and contract address are supplied."""
        return bool(self.BLOCKCHAIN_RPC_URL and self.CONTRACT_ADDRESS)


settings = Settings()


def configure_logging() -> None:
    """Configure consistent application-wide logging."""
    logging.basicConfig(
        level=getattr(logging, settings.LOG_LEVEL, logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
