/* NEXMATRIX Admin Dashboard — Vanilla JS Frontend */

const API_KEY_STORAGE_KEY = "nexmatrix_admin_api_key";

const state = {
  firmware: [],
  devices: [],
  transactions: [],
  verifications: [],
  summary: null,
  health: null,
  refreshTimer: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function shortHex(hex, head = 10, tail = 8) {
  if (!hex) return "—";
  const str = String(hex);
  if (str.length <= head + tail + 3) return str;
  return `${str.slice(0, head)}…${str.slice(-tail)}`;
}

function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDate(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  return date.toLocaleString();
}

function renderHashPill(value) {
  if (!value) return `<span class="muted-text">—</span>`;
  const escaped = escapeHtml(value);
  return `<span class="hash-pill" title="${escaped}">${escapeHtml(shortHex(value))}<button class="copy-btn" type="button" data-copy="${escaped}" title="Copy full value">⧉</button></span>`;
}

function statusBadge(status) {
  const s = String(status || "").toUpperCase();
  if (["VERIFIED", "BLOCKCHAIN_VERIFIED", "CONFIRMED", "PINNED", "CONNECTED"].includes(s)) {
    return `<span class="badge badge-ok">${escapeHtml(s)}</span>`;
  }
  if (["MISMATCH", "FAILED", "ERROR", "OFFLINE"].includes(s)) {
    return `<span class="badge badge-err">${escapeHtml(s)}</span>`;
  }
  if (["PENDING", "UNREGISTERED", "BLOCKCHAIN_UNAVAILABLE", "LOCAL_ONLY", "EXTERNAL_CID"].includes(s)) {
    return `<span class="badge badge-warn">${escapeHtml(s)}</span>`;
  }
  return `<span class="badge badge-neutral">${escapeHtml(s || "UNKNOWN")}</span>`;
}

function showToast(message, isError = false) {
  const container = $("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${isError ? "toast-err" : "toast-ok"}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4500);
}

function getAdminApiKey() {
  return sessionStorage.getItem(API_KEY_STORAGE_KEY) || "";
}

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.requireAdmin) {
    const key = getAdminApiKey();
    if (!key) {
      throw new Error("Admin X-API-Key is required. Enter it in the top bar and click 'Set Key'.");
    }
    headers["X-API-Key"] = key;
  }

  const resp = await fetch(path, { ...options, headers });
  const contentType = resp.headers.get("content-type") || "";
  const body = contentType.includes("application/json") ? await resp.json() : await resp.text();

  if (!resp.ok) {
    const detail = typeof body === "object" && body !== null ? body.detail || JSON.stringify(body) : body;
    throw new Error(detail || `HTTP ${resp.status}`);
  }
  return body;
}

/* ---------- Rendering Functions ---------- */

function renderTopPills(health, summary) {
  const apiPill = $("pill-api");
  if (health && health.status === "healthy") {
    apiPill.className = "status-pill pill-ok";
    apiPill.textContent = "API & SQLite: Online";
  } else {
    apiPill.className = "status-pill pill-err";
    apiPill.textContent = "API: Degraded";
  }

  const bc = summary?.blockchain_status;
  const chainPill = $("pill-chain");
  if (bc?.connected && bc?.contract_deployed) {
    chainPill.className = "status-pill pill-ok";
    chainPill.textContent = `Blockchain: Block #${bc.latest_block}`;
  } else if (bc?.connected) {
    chainPill.className = "status-pill pill-warn";
    chainPill.textContent = "Blockchain: Contract Missing";
  } else {
    chainPill.className = "status-pill pill-err";
    chainPill.textContent = "Blockchain: Offline";
  }

  const ipfsPill = $("pill-ipfs");
  if (summary?.ipfs_configured) {
    ipfsPill.className = "status-pill pill-ok";
    ipfsPill.textContent = "IPFS/Pinata: Configured";
  } else {
    ipfsPill.className = "status-pill pill-warn";
    ipfsPill.textContent = "IPFS/Pinata: Not Configured";
  }
}

function renderOverview(summary) {
  if (!summary) return;
  $("kpi-devices").textContent = summary.total_devices;
  $("kpi-firmware").textContent = summary.total_firmware_versions;
  $("kpi-onchain").textContent = summary.total_blockchain_registrations;
  $("kpi-verified").textContent = summary.successful_verifications;
  $("kpi-failed").textContent = summary.failed_verifications;
  $("last-updated-label").textContent = `Last synced: ${new Date().toLocaleTimeString()}`;

  const events = [];
  state.verifications.slice(0, 5).forEach((v) => {
    events.push({
      ts: new Date(v.verified_at).getTime(),
      label: `Verification ${v.device_id} v${v.firmware_version}`,
      detail: v.notes || v.backend_verified_status,
      badge: v.backend_verified_status,
      when: v.verified_at,
    });
  });
  state.transactions.slice(0, 4).forEach((tx) => {
    events.push({
      ts: new Date(tx.created_at).getTime(),
      label: `Blockchain Tx ${tx.device_id} v${tx.firmware_version}`,
      detail: `Tx ${shortHex(tx.tx_hash)}`,
      badge: tx.status,
      when: tx.created_at,
    });
  });
  state.firmware.slice(0, 4).forEach((fw) => {
    events.push({
      ts: new Date(fw.created_at).getTime(),
      label: `Firmware Upload ${fw.device_id} v${fw.firmware_version}`,
      detail: `${fw.file_name} (${formatBytes(fw.file_size_bytes)})`,
      badge: fw.registration_status,
      when: fw.created_at,
    });
  });

  events.sort((a, b) => b.ts - a.ts);
  const feed = $("recent-activity-list");
  if (events.length === 0) {
    feed.innerHTML = `<div class="empty-state">No firmware, transaction, or verification activity yet.</div>`;
    return;
  }

  feed.innerHTML = events
    .slice(0, 8)
    .map(
      (ev) => `
      <div class="activity-item">
        <div>
          <strong>${escapeHtml(ev.label)}</strong>
          <div class="muted-text">${escapeHtml(ev.detail)}</div>
        </div>
        <div style="display:flex;align-items:center;gap:10px;">
          ${statusBadge(ev.badge)}
          <span class="muted-mono">${escapeHtml(formatDate(ev.when))}</span>
        </div>
      </div>`
    )
    .join("");
}

function renderFirmwareTable() {
  $("firmware-count-badge").textContent = `${state.firmware.length} records`;
  const tbody = $("firmware-table-body");
  if (state.firmware.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">No firmware uploaded yet. Use the form above to upload a .bin binary.</td></tr>`;
    return;
  }

  tbody.innerHTML = state.firmware
    .map((fw) => {
      const canPin = !fw.ipfs_cid;
      const canRegister = !fw.blockchain_verified;
      return `
      <tr>
        <td><strong>${escapeHtml(fw.device_id)}</strong></td>
        <td><span class="badge badge-info">v${escapeHtml(fw.firmware_version)}</span></td>
        <td>
          <div>${escapeHtml(fw.file_name)}</div>
          <div class="muted-mono">${escapeHtml(formatBytes(fw.file_size_bytes))}</div>
        </td>
        <td>${renderHashPill(fw.sha256_hash)}</td>
        <td>
          ${fw.ipfs_cid ? renderHashPill(fw.ipfs_cid) : `<span class="muted-text">None</span>`}
          <div style="margin-top:4px;">${statusBadge(fw.pinata_pin_status)}</div>
        </td>
        <td>
          ${statusBadge(fw.registration_status)}
          ${fw.tx_hash ? `<div style="margin-top:4px;">${renderHashPill(fw.tx_hash)}</div>` : ""}
        </td>
        <td>
          <div class="action-group">
            ${
              canPin
                ? `<button class="btn btn-secondary btn-sm js-pin-btn" data-device="${escapeHtml(fw.device_id)}" data-version="${escapeHtml(fw.firmware_version)}">Pin IPFS</button>`
                : ""
            }
            ${
              canRegister
                ? `<button class="btn btn-cyan btn-sm js-reg-btn" data-device="${escapeHtml(fw.device_id)}" data-version="${escapeHtml(fw.firmware_version)}" data-has-cid="${fw.ipfs_cid ? "1" : "0"}">Register On-Chain</button>`
                : ""
            }
            <button class="btn btn-ghost btn-sm js-prefill-verify-btn" data-device="${escapeHtml(fw.device_id)}" data-version="${escapeHtml(fw.firmware_version)}" data-hash="${escapeHtml(fw.sha256_hash)}">Test Verify</button>
          </div>
        </td>
      </tr>`;
    })
    .join("");
}

function renderDevicesTable() {
  $("devices-count-badge").textContent = `${state.devices.length} devices`;
  const tbody = $("devices-table-body");
  if (state.devices.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">No devices registered yet. Devices are created automatically on firmware upload.</td></tr>`;
    return;
  }

  tbody.innerHTML = state.devices
    .map(
      (dev) => `
      <tr>
        <td><strong>${escapeHtml(dev.device_id)}</strong></td>
        <td>${escapeHtml(dev.device_name || "—")}</td>
        <td>${escapeHtml(dev.hardware_type)}</td>
        <td>${dev.latest_version ? `<span class="badge badge-info">v${escapeHtml(dev.latest_version)}</span>` : "—"}</td>
        <td class="muted-mono">${escapeHtml(formatDate(dev.created_at))}</td>
        <td class="muted-mono">${escapeHtml(formatDate(dev.updated_at))}</td>
        <td>
          <button class="btn btn-secondary btn-sm js-filter-history-btn" data-device="${escapeHtml(dev.device_id)}">View Logs</button>
        </td>
      </tr>`
    )
    .join("");
}

function renderBlockchainSection(summary) {
  const bc = summary?.blockchain_status;
  if (!bc) return;

  $("bc-rpc").textContent = bc.rpc_url || "—";
  $("bc-chain-id").textContent = bc.chain_id ?? "—";
  $("bc-block").textContent = bc.latest_block ?? "—";
  $("bc-contract").innerHTML = bc.contract_address ? renderHashPill(bc.contract_address) : "—";
  $("bc-owner").innerHTML = bc.owner_address ? renderHashPill(bc.owner_address) : "—";
  $("bc-total").textContent = bc.total_registrations ?? "—";

  const badge = $("chain-badge-status");
  const errBox = $("bc-error-box");
  if (bc.connected && bc.contract_deployed) {
    badge.className = "badge badge-ok";
    badge.textContent = "CONNECTED";
    errBox.classList.add("hidden");
  } else {
    badge.className = "badge badge-err";
    badge.textContent = "UNAVAILABLE";
    errBox.textContent = bc.error || "Hardhat node or FirmwareRegistry contract is unreachable.";
    errBox.classList.remove("hidden");
  }

  $("tx-count-badge").textContent = `${state.transactions.length} transactions`;
  const tbody = $("tx-table-body");
  if (state.transactions.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">No smart contract transactions recorded yet.</td></tr>`;
    return;
  }

  tbody.innerHTML = state.transactions
    .map(
      (tx) => `
      <tr>
        <td><strong>${escapeHtml(tx.device_id)}</strong> <span class="badge badge-info">v${escapeHtml(tx.firmware_version)}</span></td>
        <td>${renderHashPill(tx.tx_hash)}</td>
        <td>${statusBadge(tx.status)}</td>
        <td class="muted-mono">${tx.block_number ?? "—"}</td>
        <td class="muted-mono">${tx.gas_used ?? "—"}</td>
        <td>${escapeHtml(tx.network)} (${tx.chain_id})</td>
        <td class="muted-mono">${escapeHtml(formatDate(tx.confirmed_at || tx.created_at))}</td>
      </tr>`
    )
    .join("");
}

function renderLatestVerification() {
  const panel = $("latest-verify-panel");
  const badge = $("latest-verify-badge");
  if (state.verifications.length === 0) {
    badge.className = "badge badge-neutral";
    badge.textContent = "No Checks";
    panel.innerHTML = `<div class="empty-state">No verification attempts recorded yet.</div>`;
    return;
  }

  const latest = state.verifications[0];
  badge.className = `badge ${latest.is_verified ? "badge-ok" : "badge-err"}`;
  badge.textContent = latest.backend_verified_status;

  panel.innerHTML = `
    <div class="spotlight-grid">
      <div class="spotlight-row">
        <span class="muted-text">Device / Version</span>
        <strong>${escapeHtml(latest.device_id)} v${escapeHtml(latest.firmware_version)}</strong>
      </div>
      <div class="spotlight-row">
        <span class="muted-text">Backend Verdict</span>
        <span>${statusBadge(latest.backend_verified_status)}</span>
      </div>
      <div class="spotlight-row">
        <span class="muted-text">Trusted SHA-256 (${escapeHtml(latest.trusted_hash_source)})</span>
        <span>${renderHashPill(latest.trusted_hash)}</span>
      </div>
      <div class="spotlight-row">
        <span class="muted-text">ESP32 Reported SHA-256</span>
        <span>${renderHashPill(latest.reported_hash)}</span>
      </div>
      <div class="spotlight-row">
        <span class="muted-text">Device Claimed Status</span>
        <span>${statusBadge(latest.device_reported_status)}</span>
      </div>
      <div class="spotlight-row">
        <span class="muted-text">Timestamp</span>
        <span class="muted-mono">${escapeHtml(formatDate(latest.verified_at))}</span>
      </div>
      <div class="spotlight-row">
        <span class="muted-text">Assessment</span>
        <span>${escapeHtml(latest.notes || "—")}</span>
      </div>
    </div>`;
}

function renderHistoryTable() {
  const deviceFilter = $("history-device-filter").value.trim().toUpperCase();
  const statusFilter = $("history-status-filter").value.trim().toUpperCase();

  const filtered = state.verifications.filter((item) => {
    if (deviceFilter && !item.device_id.toUpperCase().includes(deviceFilter)) return false;
    if (statusFilter && item.backend_verified_status.toUpperCase() !== statusFilter) return false;
    return true;
  });

  const tbody = $("history-table-body");
  if (filtered.length === 0) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">No matching verification records found.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .map(
      (item) => `
      <tr>
        <td>
          <strong>${escapeHtml(item.device_id)}</strong>
          <div><span class="badge badge-info">v${escapeHtml(item.firmware_version)}</span></div>
        </td>
        <td>${renderHashPill(item.reported_hash)}</td>
        <td>${renderHashPill(item.trusted_hash)}</td>
        <td>${statusBadge(item.device_reported_status)}</td>
        <td>
          ${statusBadge(item.backend_verified_status)}
          <div class="muted-text" style="font-size:11px;margin-top:4px;">${escapeHtml(item.notes || "")}</div>
        </td>
        <td class="muted-mono">${escapeHtml(formatDate(item.verified_at))}</td>
      </tr>`
    )
    .join("");
}

/* ---------- Data Loading ---------- */

async function loadAllData(silent = false) {
  const banner = $("global-error-banner");
  const refreshBtn = $("refresh-all-btn");
  refreshBtn.disabled = true;
  refreshBtn.textContent = "Syncing…";

  try {
    const [health, summary, fwData, devData, txData, verData] = await Promise.all([
      apiFetch("/api/health"),
      apiFetch("/api/dashboard/summary"),
      apiFetch("/api/firmware"),
      apiFetch("/api/devices"),
      apiFetch("/api/blockchain/transactions"),
      apiFetch("/api/verifications"),
    ]);

    state.health = health;
    state.summary = summary;
    state.firmware = fwData.items || [];
    state.devices = devData.items || [];
    state.transactions = txData.items || [];
    state.verifications = verData.items || [];

    renderTopPills(health, summary);
    renderOverview(summary);
    renderFirmwareTable();
    renderDevicesTable();
    renderBlockchainSection(summary);
    renderLatestVerification();
    renderHistoryTable();

    banner.classList.add("hidden");
    if (!silent) showToast("Dashboard data synchronized.");
  } catch (err) {
    banner.textContent = `Backend sync error: ${err.message}`;
    banner.classList.remove("hidden");
  } finally {
    refreshBtn.disabled = false;
    refreshBtn.textContent = "↻ Refresh";
  }
}

/* ---------- Event Handlers ---------- */

async function handleFirmwareUpload(e) {
  e.preventDefault();
  const btn = $("upload-submit-btn");
  const resultBox = $("upload-result-box");
  const form = e.target;
  const formData = new FormData(form);
  formData.set("pin_to_ipfs", $("upload-pin-ipfs").checked ? "true" : "false");

  btn.disabled = true;
  btn.textContent = "Uploading…";
  resultBox.classList.add("hidden");

  try {
    const fw = await apiFetch("/api/firmware/upload", {
      method: "POST",
      body: formData,
      requireAdmin: true,
    });
    resultBox.innerHTML = `
      <strong>Uploaded ${escapeHtml(fw.device_id)} v${escapeHtml(fw.firmware_version)}</strong><br/>
      SHA-256: <code>${escapeHtml(fw.sha256_hash)}</code><br/>
      IPFS Status: ${escapeHtml(fw.pinata_pin_status)} ${fw.ipfs_cid ? `(${escapeHtml(fw.ipfs_cid)})` : ""}`;
    resultBox.classList.remove("hidden");
    $("reg-device-id").value = fw.device_id;
    $("reg-version").value = fw.firmware_version;
    showToast(`Uploaded ${fw.device_id} v${fw.firmware_version}`);
    form.reset();
    $("upload-hw-type").value = "ESP32-DevKit-V1";
    await loadAllData(true);
  } catch (err) {
    showToast(`Upload failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Upload & Compute SHA-256";
  }
}

async function registerFirmwareOnChain(deviceId, version, ipfsCid = null) {
  const resultBox = $("register-result-box");
  const payload = { firmware_version: version };
  if (ipfsCid && ipfsCid.trim()) {
    payload.ipfs_cid = ipfsCid.trim();
  }

  const resp = await apiFetch(`/api/firmware/${encodeURIComponent(deviceId)}/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    requireAdmin: true,
  });
  resultBox.innerHTML = `
    <strong>Registered ${escapeHtml(resp.firmware.device_id)} v${escapeHtml(resp.firmware.firmware_version)}</strong><br/>
    Tx Hash: <code>${escapeHtml(resp.transaction.tx_hash)}</code><br/>
    Block #${resp.transaction.block_number} · Gas Used: ${resp.transaction.gas_used}`;
  resultBox.classList.remove("hidden");
  showToast(`Registered ${deviceId} v${version} on-chain!`);
  await loadAllData(true);
}

async function handleManualRegister(e) {
  e.preventDefault();
  const btn = $("manual-register-btn");
  btn.disabled = true;
  btn.textContent = "Submitting Tx…";
  try {
    await registerFirmwareOnChain(
      $("reg-device-id").value.trim(),
      $("reg-version").value.trim(),
      $("reg-cid").value.trim()
    );
  } catch (err) {
    showToast(`Registration failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Register Firmware on Blockchain";
  }
}

async function handleOnchainLookup(e) {
  e.preventDefault();
  const device = $("lookup-device-id").value.trim();
  const version = $("lookup-version").value.trim();
  const output = $("onchain-lookup-result");
  output.classList.add("hidden");

  try {
    const data = await apiFetch(
      `/api/blockchain/firmware/${encodeURIComponent(device)}/${encodeURIComponent(version)}`
    );
    output.textContent = JSON.stringify(data, null, 2);
    output.classList.remove("hidden");
  } catch (err) {
    showToast(`On-chain lookup failed: ${err.message}`, true);
  }
}

async function handleVerificationSubmit(e) {
  e.preventDefault();
  const btn = $("verify-submit-btn");
  const resultBox = $("verify-result-box");
  const device = $("verify-device-id").value.trim();
  const version = $("verify-version").value.trim();
  const reportedHash = $("verify-hash").value.trim();
  const deviceStatus = $("verify-device-status").value;

  btn.disabled = true;
  btn.textContent = "Verifying…";
  resultBox.classList.add("hidden");

  try {
    const res = await apiFetch(`/api/devices/${encodeURIComponent(device)}/verification`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        firmware_version: version,
        reported_hash: reportedHash,
        device_reported_status: deviceStatus,
      }),
    });
    resultBox.innerHTML = `
      <strong>Verdict: ${escapeHtml(res.backend_verified_status)}</strong> (is_verified=${res.is_verified})<br/>
      ${escapeHtml(res.notes || "")}`;
    resultBox.classList.remove("hidden");
    showToast(`Verification complete: ${res.backend_verified_status}`, !res.is_verified);
    await loadAllData(true);
  } catch (err) {
    showToast(`Verification error: ${err.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Verify Against Blockchain";
  }
}

function setupDelegatedTableActions() {
  document.body.addEventListener("click", async (e) => {
    const copyBtn = e.target.closest("[data-copy]");
    if (copyBtn) {
      try {
        await navigator.clipboard.writeText(copyBtn.dataset.copy);
        showToast("Copied to clipboard.");
      } catch {
        showToast("Clipboard copy unavailable.", true);
      }
      return;
    }

    const pinBtn = e.target.closest(".js-pin-btn");
    if (pinBtn) {
      const { device, version } = pinBtn.dataset;
      pinBtn.disabled = true;
      pinBtn.textContent = "Pinning…";
      try {
        await apiFetch(
          `/api/firmware/${encodeURIComponent(device)}/ipfs?version=${encodeURIComponent(version)}`,
          { method: "POST", requireAdmin: true }
        );
        showToast(`Pinned ${device} v${version} to IPFS.`);
        await loadAllData(true);
      } catch (err) {
        showToast(`IPFS pin failed: ${err.message}`, true);
      } finally {
        pinBtn.disabled = false;
        pinBtn.textContent = "Pin IPFS";
      }
      return;
    }

    const regBtn = e.target.closest(".js-reg-btn");
    if (regBtn) {
      const { device, version, hasCid } = regBtn.dataset;
      if (hasCid !== "1") {
        $("reg-device-id").value = device;
        $("reg-version").value = version;
        $("reg-cid").focus();
        showToast("No IPFS CID stored yet. Enter a CID in the Registration Helper or configure Pinata.", true);
        return;
      }
      regBtn.disabled = true;
      regBtn.textContent = "Registering…";
      try {
        await registerFirmwareOnChain(device, version);
      } catch (err) {
        showToast(`Registration failed: ${err.message}`, true);
      } finally {
        regBtn.disabled = false;
        regBtn.textContent = "Register On-Chain";
      }
      return;
    }

    const prefillBtn = e.target.closest(".js-prefill-verify-btn");
    if (prefillBtn) {
      $("verify-device-id").value = prefillBtn.dataset.device;
      $("verify-version").value = prefillBtn.dataset.version;
      $("verify-hash").value = prefillBtn.dataset.hash;
      $("section-verification").scrollIntoView({ behavior: "smooth" });
      showToast("Prefilled verification form with firmware SHA-256.");
      return;
    }

    const histBtn = e.target.closest(".js-filter-history-btn");
    if (histBtn) {
      $("history-device-filter").value = histBtn.dataset.device;
      renderHistoryTable();
      $("section-history").scrollIntoView({ behavior: "smooth" });
    }
  });
}

function setupNavigationHighlight() {
  const navLinks = document.querySelectorAll(".nav-item");
  navLinks.forEach((link) => {
    link.addEventListener("click", () => {
      navLinks.forEach((n) => n.classList.remove("active"));
      link.classList.add("active");
    });
  });
}

function configureAutoRefresh() {
  if (state.refreshTimer) clearInterval(state.refreshTimer);
  if ($("auto-refresh-checkbox").checked) {
    state.refreshTimer = setInterval(() => loadAllData(true), 15000);
  }
}

function initDashboard() {
  const savedKey = getAdminApiKey();
  if (savedKey) {
    $("admin-api-key-input").value = savedKey;
  }

  $("save-api-key-btn").addEventListener("click", () => {
    const val = $("admin-api-key-input").value.trim();
    if (val) {
      sessionStorage.setItem(API_KEY_STORAGE_KEY, val);
      showToast("Admin API key stored in sessionStorage for this tab.");
    } else {
      sessionStorage.removeItem(API_KEY_STORAGE_KEY);
      showToast("Cleared Admin API key from sessionStorage.");
    }
  });

  $("refresh-all-btn").addEventListener("click", () => loadAllData(false));
  $("auto-refresh-checkbox").addEventListener("change", configureAutoRefresh);
  $("firmware-upload-form").addEventListener("submit", handleFirmwareUpload);
  $("manual-register-form").addEventListener("submit", handleManualRegister);
  $("onchain-lookup-form").addEventListener("submit", handleOnchainLookup);
  $("verify-test-form").addEventListener("submit", handleVerificationSubmit);
  $("history-device-filter").addEventListener("input", renderHistoryTable);
  $("history-status-filter").addEventListener("change", renderHistoryTable);
  $("history-filter-clear").addEventListener("click", () => {
    $("history-device-filter").value = "";
    $("history-status-filter").value = "";
    renderHistoryTable();
  });

  setupDelegatedTableActions();
  setupNavigationHighlight();
  configureAutoRefresh();
  loadAllData(true);
}

document.addEventListener("DOMContentLoaded", initDashboard);
