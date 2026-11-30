const { expect } = require("chai");
const { ethers } = require("hardhat");
const { anyValue } = require("@nomicfoundation/hardhat-chai-matchers/withArgs");

describe("FirmwareRegistry", function () {
  async function deployRegistryFixture() {
    const [owner, nonOwner, otherUser] = await ethers.getSigners();
    const FirmwareRegistry = await ethers.getContractFactory("FirmwareRegistry");
    const registry = await FirmwareRegistry.deploy(owner.address);
    await registry.waitForDeployment();
    return { registry, owner, nonOwner, otherUser };
  }

  const sampleDevice = "ESP32-NODE-01";
  const sampleCidV1 = "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi";
  const sampleCidV2 = "bafybeihkoviema7g3gxyt6la7vd5ho32ictqbilu3ezgg3456abcdef1234";
  const hashV1 = ethers.keccak256(ethers.toUtf8Bytes("firmware-binary-v1"));
  const hashV2 = ethers.keccak256(ethers.toUtf8Bytes("firmware-binary-v2"));

  it("sets the deployer as contract owner", async function () {
    const { registry, owner } = await deployRegistryFixture();
    expect(await registry.owner()).to.equal(owner.address);
    expect(await registry.totalRegistrations()).to.equal(0);
  });

  it("allows owner to register firmware and emits FirmwareRegistered", async function () {
    const { registry, owner } = await deployRegistryFixture();

    await expect(
      registry.registerFirmware(sampleDevice, "1.0.0", hashV1, sampleCidV1)
    )
      .to.emit(registry, "FirmwareRegistered")
      .withArgs(
        ethers.keccak256(ethers.toUtf8Bytes(sampleDevice)),
        sampleDevice,
        "1.0.0",
        hashV1,
        sampleCidV1,
        anyValue,
        owner.address
      );

    expect(await registry.isFirmwareRegistered(sampleDevice, "1.0.0")).to.equal(true);
    expect(await registry.totalRegistrations()).to.equal(1);

    const stored = await registry.getFirmware(sampleDevice, "1.0.0");
    expect(stored.deviceId).to.equal(sampleDevice);
    expect(stored.firmwareVersion).to.equal("1.0.0");
    expect(stored.sha256Hash).to.equal(hashV1);
    expect(stored.ipfsCid).to.equal(sampleCidV1);
    expect(stored.registeredBy).to.equal(owner.address);
    expect(stored.exists).to.equal(true);
    expect(stored.registeredAt).to.be.greaterThan(0);
  });

  it("prevents unauthorized users from registering firmware", async function () {
    const { registry, nonOwner } = await deployRegistryFixture();

    await expect(
      registry
        .connect(nonOwner)
        .registerFirmware(sampleDevice, "1.0.0", hashV1, sampleCidV1)
    )
      .to.be.revertedWithCustomError(registry, "OwnableUnauthorizedAccount")
      .withArgs(nonOwner.address);

    expect(await registry.isFirmwareRegistered(sampleDevice, "1.0.0")).to.equal(false);
  });

  it("supports multiple firmware versions per device and updates latest", async function () {
    const { registry } = await deployRegistryFixture();

    await registry.registerFirmware(sampleDevice, "1.0.0", hashV1, sampleCidV1);
    await registry.registerFirmware(sampleDevice, "1.1.0", hashV2, sampleCidV2);

    const versions = await registry.getDeviceVersions(sampleDevice);
    expect(versions).to.deep.equal(["1.0.0", "1.1.0"]);
    expect(await registry.totalRegistrations()).to.equal(2);

    const v1 = await registry.getFirmware(sampleDevice, "1.0.0");
    const latest = await registry.getLatestFirmware(sampleDevice);
    expect(v1.sha256Hash).to.equal(hashV1);
    expect(latest.firmwareVersion).to.equal("1.1.0");
    expect(latest.sha256Hash).to.equal(hashV2);
    expect(latest.ipfsCid).to.equal(sampleCidV2);
  });

  it("rejects duplicate registration for the same device and version", async function () {
    const { registry } = await deployRegistryFixture();

    await registry.registerFirmware(sampleDevice, "1.0.0", hashV1, sampleCidV1);

    await expect(
      registry.registerFirmware(sampleDevice, "1.0.0", hashV2, sampleCidV2)
    ).to.be.revertedWith(
      "FirmwareRegistry: firmware version already registered for device"
    );

    const stored = await registry.getFirmware(sampleDevice, "1.0.0");
    expect(stored.sha256Hash).to.equal(hashV1);
  });

  it("rejects empty metadata or zero SHA-256 hash and reverts on missing lookup", async function () {
    const { registry } = await deployRegistryFixture();

    await expect(
      registry.registerFirmware("", "1.0.0", hashV1, sampleCidV1)
    ).to.be.revertedWith("FirmwareRegistry: deviceId cannot be empty");

    await expect(
      registry.registerFirmware(sampleDevice, "", hashV1, sampleCidV1)
    ).to.be.revertedWith("FirmwareRegistry: firmwareVersion cannot be empty");

    await expect(
      registry.registerFirmware(sampleDevice, "1.0.0", ethers.ZeroHash, sampleCidV1)
    ).to.be.revertedWith("FirmwareRegistry: sha256Hash cannot be zero");

    await expect(
      registry.registerFirmware(sampleDevice, "1.0.0", hashV1, "")
    ).to.be.revertedWith("FirmwareRegistry: ipfsCid cannot be empty");

    await expect(
      registry.getFirmware(sampleDevice, "9.9.9")
    ).to.be.revertedWith("FirmwareRegistry: firmware version not found");

    await expect(
      registry.getLatestFirmware("UNKNOWN-DEVICE")
    ).to.be.revertedWith("FirmwareRegistry: no firmware registered for device");
  });
});
