"""FastAPI application entry point for the Firmware Integrity Verification System."""

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.blockchain import router as blockchain_router
from app.api.firmware import router as firmware_router
from app.api.verification import router as verification_router
from app.core.config import FRONTEND_DIR, configure_logging, settings
from app.database.connection import check_db_health, init_db
from app.database.schemas import (
    DatabaseHealth,
    HealthResponse,
    ServicesConfigHealth,
)

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize required resources when the server starts."""
    logger.info("Starting %s (%s)", settings.APP_NAME, settings.APP_ENV)
    init_db()
    yield
    logger.info("Shutting down %s", settings.APP_NAME)


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    description=(
        "Backend API for Firmware Integrity Verification using ESP32, SHA-256, "
        "IPFS (Pinata), and an Ethereum-compatible FirmwareRegistry smart contract."
    ),
    lifespan=lifespan,
)

app.include_router(firmware_router)
app.include_router(blockchain_router)
app.include_router(verification_router)

if (FRONTEND_DIR / "css").exists():
    app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="frontend-css")
if (FRONTEND_DIR / "js").exists():
    app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="frontend-js")


@app.get("/", include_in_schema=False)
def root():
    """Serve the NEXMATRIX Admin Dashboard UI, or API metadata if unavailable."""
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {
        "message": "Firmware Integrity Verification System API is running.",
        "health": "/api/health",
        "docs": "/docs",
    }


@app.get("/api/info", tags=["System"])
def api_info() -> dict[str, str]:
    """Return basic API entry points."""
    return {
        "message": "Firmware Integrity Verification System API is running.",
        "health": "/api/health",
        "docs": "/docs",
        "dashboard": "/",
    }


@app.get(
    "/api/health",
    response_model=HealthResponse,
    tags=["System"],
    summary="Check backend and SQLite database health",
)
def health_check() -> HealthResponse | JSONResponse:
    """Verify the FastAPI server and SQLite connection are healthy."""
    db_ok, db_error = check_db_health()
    payload = HealthResponse(
        status="healthy" if db_ok else "unhealthy",
        app_name=settings.APP_NAME,
        environment=settings.APP_ENV,
        database=DatabaseHealth(
            connected=db_ok,
            engine="sqlite",
            error=db_error,
        ),
        services=ServicesConfigHealth(
            ipfs_configured=settings.is_ipfs_configured,
            blockchain_configured=settings.is_blockchain_configured,
        ),
        timestamp=datetime.now(timezone.utc),
    )

    if not db_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(mode="json"),
        )
    return payload
