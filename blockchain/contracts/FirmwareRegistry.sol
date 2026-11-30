// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "@openzeppelin/contracts/access/Ownable.sol";

/**
 * @title FirmwareRegistry
 * @notice Stores tamper-proof SHA-256 hashes and IPFS CIDs for IoT/ESP32 firmware versions.
 * @dev Only the contract owner (admin backend wallet) can register new firmware versions.
 */
contract FirmwareRegistry is Ownable {
    struct FirmwareMetadata {
        string deviceId;
        string firmwareVersion;
        bytes32 sha256Hash;
        string ipfsCid;
        uint256 registeredAt;
        address registeredBy;
        bool exists;
    }

    // deviceId => firmwareVersion => metadata
    mapping(string => mapping(string => FirmwareMetadata)) private _firmwareByDeviceAndVersion;

    // deviceId => ordered list of registered firmware versions
    mapping(string => string[]) private _deviceVersions;

    // deviceId => most recently registered firmware version
    mapping(string => string) private _latestVersion;

    // Total number of firmware versions registered across all devices
    uint256 public totalRegistrations;

    event FirmwareRegistered(
        bytes32 indexed deviceIdHash,
        string deviceId,
        string firmwareVersion,
        bytes32 sha256Hash,
        string ipfsCid,
        uint256 registeredAt,
        address indexed registeredBy
    );

    constructor(address initialOwner) Ownable(initialOwner) {}

    /**
     * @notice Register a new firmware version for a device.
     * @param deviceId Canonical device identifier (e.g. "ESP32-NODE-01")
     * @param firmwareVersion SemVer string (e.g. "1.0.0")
     * @param sha256Hash 32-byte SHA-256 digest of the .bin firmware binary
     * @param ipfsCid IPFS Content Identifier returned by Pinata
     */
    function registerFirmware(
        string calldata deviceId,
        string calldata firmwareVersion,
        bytes32 sha256Hash,
        string calldata ipfsCid
    ) external onlyOwner {
        require(bytes(deviceId).length > 0, "FirmwareRegistry: deviceId cannot be empty");
        require(bytes(firmwareVersion).length > 0, "FirmwareRegistry: firmwareVersion cannot be empty");
        require(sha256Hash != bytes32(0), "FirmwareRegistry: sha256Hash cannot be zero");
        require(bytes(ipfsCid).length > 0, "FirmwareRegistry: ipfsCid cannot be empty");

        require(
            !_firmwareByDeviceAndVersion[deviceId][firmwareVersion].exists,
            "FirmwareRegistry: firmware version already registered for device"
        );

        uint256 timestamp = block.timestamp;

        _firmwareByDeviceAndVersion[deviceId][firmwareVersion] = FirmwareMetadata({
            deviceId: deviceId,
            firmwareVersion: firmwareVersion,
            sha256Hash: sha256Hash,
            ipfsCid: ipfsCid,
            registeredAt: timestamp,
            registeredBy: msg.sender,
            exists: true
        });

        _deviceVersions[deviceId].push(firmwareVersion);
        _latestVersion[deviceId] = firmwareVersion;
        totalRegistrations += 1;

        emit FirmwareRegistered(
            keccak256(bytes(deviceId)),
            deviceId,
            firmwareVersion,
            sha256Hash,
            ipfsCid,
            timestamp,
            msg.sender
        );
    }

    /**
     * @notice Check whether a specific device firmware version is registered on-chain.
     */
    function isFirmwareRegistered(
        string calldata deviceId,
        string calldata firmwareVersion
    ) external view returns (bool) {
        return _firmwareByDeviceAndVersion[deviceId][firmwareVersion].exists;
    }

    /**
     * @notice Retrieve firmware metadata for a specific device and version.
     */
    function getFirmware(
        string calldata deviceId,
        string calldata firmwareVersion
    ) external view returns (FirmwareMetadata memory) {
        FirmwareMetadata memory record = _firmwareByDeviceAndVersion[deviceId][firmwareVersion];
        require(record.exists, "FirmwareRegistry: firmware version not found");
        return record;
    }

    /**
     * @notice Retrieve the most recently registered firmware metadata for a device.
     */
    function getLatestFirmware(
        string calldata deviceId
    ) external view returns (FirmwareMetadata memory) {
        string memory latest = _latestVersion[deviceId];
        require(bytes(latest).length > 0, "FirmwareRegistry: no firmware registered for device");
        return _firmwareByDeviceAndVersion[deviceId][latest];
    }

    /**
     * @notice List all registered firmware version strings for a device.
     */
    function getDeviceVersions(
        string calldata deviceId
    ) external view returns (string[] memory) {
        return _deviceVersions[deviceId];
    }
}
