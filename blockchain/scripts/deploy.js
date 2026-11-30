const fs = require("fs");
const path = require("path");
const hre = require("hardhat");

async function main() {
  const [deployer] = await hre.ethers.getSigners();
  const network = await hre.ethers.provider.getNetwork();
  const networkName = hre.network.name;

  console.log(`Deploying FirmwareRegistry to network: ${networkName} (chainId=${network.chainId})`);
  console.log(`Deployer/Owner account: ${deployer.address}`);

  const FirmwareRegistry = await hre.ethers.getContractFactory("FirmwareRegistry");
  const contract = await FirmwareRegistry.deploy(deployer.address);
  await contract.waitForDeployment();

  const contractAddress = await contract.getAddress();
  const deployTx = contract.deploymentTransaction();

  console.log(`FirmwareRegistry deployed at: ${contractAddress}`);
  if (deployTx) {
    console.log(`Deployment tx hash: ${deployTx.hash}`);
  }

  const artifact = await hre.artifacts.readArtifact("FirmwareRegistry");
  const deploymentsDir = path.join(__dirname, "..", "deployments");
  fs.mkdirSync(deploymentsDir, { recursive: true });

  const exportPayload = {
    contractName: "FirmwareRegistry",
    network: networkName,
    chainId: Number(network.chainId),
    contractAddress,
    ownerAddress: deployer.address,
    deploymentTxHash: deployTx ? deployTx.hash : null,
    deployedAt: new Date().toISOString(),
    abi: artifact.abi,
  };

  const fileName =
    networkName === "localhost" || networkName === "hardhat"
      ? "local-deployment.json"
      : `${networkName}-deployment.json`;

  const outputPath = path.join(deploymentsDir, fileName);
  fs.writeFileSync(outputPath, JSON.stringify(exportPayload, null, 2), "utf8");
  console.log(`Saved ABI and deployment metadata to: ${outputPath}`);
}

main().catch((error) => {
  console.error("Deployment failed:", error);
  process.exitCode = 1;
});
