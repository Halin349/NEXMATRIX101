"""Web3.py blockchain service for interacting with FirmwareRegistry.sol."""

import json
import logging
from pathlib import Path
from typing import Any

from web3 import Web3
from web3.exceptions import ContractLogicError

from app.core.config import settings
from app.services.hashing import bytes32_to_sha256_hex, compare_hashes, sha256_hex_to_bytes32

logger = logging.getLogger(__name__)


class BlockchainError(Exception):
    """Base error for blockchain operations."""


class BlockchainNotConfiguredError(BlockchainError):
    """Raised when ABI, contract address, or wallet credentials are missing."""


class BlockchainConnectionError(BlockchainError):
    """Raised when the RPC node is unreachable or contract is not deployed."""


class BlockchainNotFoundError(BlockchainError):
    """Raised when requested firmware metadata does not exist on-chain."""


class BlockchainTransactionError(BlockchainError):
    """Raised when a smart contract transaction reverts or fails confirmation."""

    def __init__(
        self,
        message: str,
        tx_hash: str | None = None,
        block_number: int | None = None,
        gas_used: int | None = None,
    ) -> None:
        super().__init__(message)
        self.tx_hash = tx_hash
        self.block_number = block_number
        self.gas_used = gas_used


def load_deployment_artifact() -> dict[str, Any]:
    """Load ABI and optional contract address from deployment JSON artifact."""
    abi_path: Path = settings.CONTRACT_ABI_PATH
    if not abi_path.exists():
        raise BlockchainNotConfiguredError(
            f"Contract deployment artifact not found at '{abi_path}'. "
            "Deploy FirmwareRegistry first."
        )
    try:
        data = json.loads(abi_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BlockchainNotConfiguredError(
            f"Invalid JSON in deployment artifact '{abi_path}': {exc}"
        ) from exc

    if "abi" not in data:
        raise BlockchainNotConfiguredError(
            f"Deployment artifact '{abi_path}' does not contain 'abi'."
        )
    return data


def resolve_contract_address(artifact: dict[str, Any]) -> str:
    """Resolve checksummed contract address from .env or deployment artifact."""
    raw_address = settings.CONTRACT_ADDRESS or artifact.get("contractAddress", "")
    if not raw_address:
        raise BlockchainNotConfiguredError(
            "CONTRACT_ADDRESS is not set in backend/.env or deployment artifact."
        )
    if not Web3.is_address(raw_address):
        raise BlockchainNotConfiguredError(
            f"Configured CONTRACT_ADDRESS '{raw_address}' is not a valid EVM address."
        )
    return Web3.to_checksum_address(raw_address)


def _create_web3() -> Web3:
    """Create a Web3 HTTP client and verify RPC connectivity."""
    if not settings.BLOCKCHAIN_RPC_URL:
        raise BlockchainNotConfiguredError("BLOCKCHAIN_RPC_URL is not configured.")
    w3 = Web3(Web3.HTTPProvider(settings.BLOCKCHAIN_RPC_URL, request_kwargs={"timeout": 15}))
    try:
        if not w3.is_connected():
            raise BlockchainConnectionError(
                f"Cannot connect to blockchain RPC at {settings.BLOCKCHAIN_RPC_URL}."
            )
    except BlockchainConnectionError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise BlockchainConnectionError(
            f"Failed to reach blockchain RPC at {settings.BLOCKCHAIN_RPC_URL}: {exc}"
        ) from exc
    return w3


def get_contract_client() -> tuple[Web3, Any, str, dict[str, Any]]:
    """Return (web3, contract_instance, contract_address, artifact_data)."""
    artifact = load_deployment_artifact()
    contract_address = resolve_contract_address(artifact)
    w3 = _create_web3()

    code = w3.eth.get_code(contract_address)
    if not code or code == b"\x00":
        raise BlockchainConnectionError(
            f"No smart contract bytecode found at {contract_address} on "
            f"{settings.BLOCKCHAIN_RPC_URL}. Re-deploy the contract to this node."
        )

    contract = w3.eth.contract(address=contract_address, abi=artifact["abi"])
    return w3, contract, contract_address, artifact


def get_blockchain_status() -> dict[str, Any]:
    """Inspect live RPC connectivity, contract deployment, owner, and count."""
    try:
        w3, contract, contract_address, _artifact = get_contract_client()
        owner = contract.functions.owner().call()
        total = int(contract.functions.totalRegistrations().call())
        return {
            "connected": True,
            "rpc_url": settings.BLOCKCHAIN_RPC_URL,
            "chain_id": int(w3.eth.chain_id),
            "latest_block": int(w3.eth.block_number),
            "contract_address": contract_address,
            "contract_deployed": True,
            "owner_address": owner,
            "total_registrations": total,
            "error": None,
        }
    except BlockchainError as exc:
        return {
            "connected": False,
            "rpc_url": settings.BLOCKCHAIN_RPC_URL,
            "chain_id": None,
            "latest_block": None,
            "contract_address": settings.CONTRACT_ADDRESS or None,
            "contract_deployed": False,
            "owner_address": None,
            "total_registrations": None,
            "error": str(exc),
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected error reading blockchain status")
        return {
            "connected": False,
            "rpc_url": settings.BLOCKCHAIN_RPC_URL,
            "chain_id": None,
            "latest_block": None,
            "contract_address": settings.CONTRACT_ADDRESS or None,
            "contract_deployed": False,
            "owner_address": None,
            "total_registrations": None,
            "error": str(exc),
        }


def get_onchain_firmware_metadata(
    device_id: str, firmware_version: str | None = None
) -> dict[str, Any]:
    """Read trusted firmware metadata directly from FirmwareRegistry.sol."""
    _w3, contract, _contract_address, _artifact = get_contract_client()
    try:
        if firmware_version:
            raw = contract.functions.getFirmware(device_id, firmware_version).call()
        else:
            raw = contract.functions.getLatestFirmware(device_id).call()
    except ContractLogicError as exc:
        raise BlockchainNotFoundError(
            f"On-chain firmware metadata not found for '{device_id}'"
            + (f" v{firmware_version}" if firmware_version else "")
            + f": {exc}"
        ) from exc

    # Tuple order matches FirmwareMetadata struct in FirmwareRegistry.sol
    return {
        "device_id": raw[0],
        "firmware_version": raw[1],
        "sha256_hash": bytes32_to_sha256_hex(raw[2]),
        "ipfs_cid": raw[3],
        "registered_at": int(raw[4]),
        "registered_by": raw[5],
        "is_registered": bool(raw[6]),
    }


def submit_firmware_registration(
    device_id: str,
    firmware_version: str,
    sha256_hash: str,
    ipfs_cid: str,
    on_tx_submitted=None,
) -> dict[str, Any]:
    """Register firmware on-chain, verify receipt, and read back the stored record.

    `on_tx_submitted`, if provided, is called with `(tx_hash, chain_id, contract_address, network)`
    immediately after broadcast so callers can persist a PENDING transaction row before
    receipt confirmation completes.
    """
    if not ipfs_cid or not ipfs_cid.strip():
        raise BlockchainTransactionError(
            "Cannot register firmware on-chain without a valid IPFS CID."
        )

    if not settings.ADMIN_WALLET_PRIVATE_KEY:
        raise BlockchainNotConfiguredError(
            "ADMIN_WALLET_PRIVATE_KEY is not configured in backend/.env."
        )

    w3, contract, contract_address, artifact = get_contract_client()
    account = w3.eth.account.from_key(settings.ADMIN_WALLET_PRIVATE_KEY)
    sender_address = account.address

    if settings.ADMIN_WALLET_ADDRESS:
        configured_sender = Web3.to_checksum_address(settings.ADMIN_WALLET_ADDRESS)
        if configured_sender != sender_address:
            raise BlockchainNotConfiguredError(
                "ADMIN_WALLET_ADDRESS does not match ADMIN_WALLET_PRIVATE_KEY."
            )

    hash_bytes32 = sha256_hex_to_bytes32(sha256_hash)
    chain_id = int(w3.eth.chain_id)
    network_name = str(artifact.get("network", "localhost"))

    try:
        already_registered = contract.functions.isFirmwareRegistered(
            device_id, firmware_version
        ).call()
        if already_registered:
            raise BlockchainTransactionError(
                f"Firmware {device_id} v{firmware_version} is already registered on-chain."
            )

        nonce = w3.eth.get_transaction_count(sender_address)
        tx_call = contract.functions.registerFirmware(
            device_id,
            firmware_version,
            hash_bytes32,
            ipfs_cid.strip(),
        )
        estimated_gas = tx_call.estimate_gas({"from": sender_address})
        tx = tx_call.build_transaction(
            {
                "from": sender_address,
                "nonce": nonce,
                "chainId": chain_id,
                "gas": int(estimated_gas * 1.2),
                "gasPrice": w3.eth.gas_price,
            }
        )
    except BlockchainError:
        raise
    except ContractLogicError as exc:
        raise BlockchainTransactionError(
            f"Smart contract rejected registration: {exc}"
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise BlockchainTransactionError(
            f"Failed to build registration transaction: {exc}"
        ) from exc

    signed = w3.eth.account.sign_transaction(tx, private_key=settings.ADMIN_WALLET_PRIVATE_KEY)
    raw_tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    tx_hash_hex = w3.to_hex(raw_tx_hash)

    if on_tx_submitted is not None:
        on_tx_submitted(tx_hash_hex, chain_id, contract_address, network_name)

    try:
        receipt = w3.eth.wait_for_transaction_receipt(raw_tx_hash, timeout=60)
    except Exception as exc:  # noqa: BLE001
        raise BlockchainTransactionError(
            f"Timed out or failed waiting for receipt for {tx_hash_hex}: {exc}",
            tx_hash=tx_hash_hex,
        ) from exc

    block_number = int(receipt.blockNumber)
    gas_used = int(receipt.gasUsed)

    if int(receipt.status) != 1:
        raise BlockchainTransactionError(
            f"Transaction {tx_hash_hex} reverted on-chain (status={receipt.status}).",
            tx_hash=tx_hash_hex,
            block_number=block_number,
            gas_used=gas_used,
        )

    # Confirm by reading back the on-chain record directly from the contract
    onchain = get_onchain_firmware_metadata(device_id, firmware_version)
    if not onchain["is_registered"] or not compare_hashes(onchain["sha256_hash"], sha256_hash):
        raise BlockchainTransactionError(
            "Transaction receipt succeeded, but on-chain record verification failed.",
            tx_hash=tx_hash_hex,
            block_number=block_number,
            gas_used=gas_used,
        )

    return {
        "tx_hash": tx_hash_hex,
        "chain_id": chain_id,
        "network": network_name,
        "contract_address": contract_address,
        "block_number": block_number,
        "gas_used": gas_used,
        "onchain_metadata": onchain,
    }
