const invState = {
  servers: [],
  scanningIds: new Set(),
  expandedIds: new Set(),
  liveMode: false,
  liveTimer: null,
};

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function showToast(msg) {
  const c = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = "toast-item";
  el.textContent = msg;
  c.appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; setTimeout(() => el.remove(), 250); }, 2800);
}

function statusChip(st) {
  if (st === "online") return `<span class="chip chip-ok">Online</span>`;
  if (st === "warning") return `<span class="chip chip-amber">Uyarı</span>`;
  if (st === "critical") return `<span class="chip chip-err">Kritik</span>`;
  if (st === "offline") return `<span class="chip chip-err">Offline</span>`;
  return `<span class="chip">Bekliyor</span>`;
}

function meterBar(label, pct, subText) {
  if (pct === null || pct === undefined) return `<span class="muted">-</span>`;
  const cls = pct >= 90 ? "red" : pct >= 75 ? "amber" : "blue";
  const txtCls = pct >= 90 ? "amber-text" : "navy-text";
  return `
    <div class="vol-row">
      <div class="vol-head">
        <span class="muted">${escapeHtml(label)}</span>
        <strong class="${txtCls}">%${pct}</strong>
      </div>
      <div class="vol-track"><div class="vol-fill ${cls}" style="width:${Math.min(100, Math.max(4, pct))}%"></div></div>
      ${subText ? `<div class="muted" style="font-size:0.65rem;">${escapeHtml(subText)}</div>` : ""}
    </div>`;
}

function renderSparkline(history, key, color) {
  const pts = (history || []).map((h) => h[key]).filter((v) => v !== null && v !== undefined);
  if (pts.length < 2) {
    return `<div class="muted" style="font-size:0.68rem;">Grafik için en az 2 tarama gerekli</div>`;
  }
  const w = 185, h = 44, step = w / Math.max(1, pts.length - 1);
  const coords = pts.map((v, i) => `${(i * step).toFixed(1)},${(h - (Math.min(100, Math.max(0, v)) / 100) * (h - 6) - 3).toFixed(1)}`);
  return `
    <svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="display:block;background:#f8fafd;border:1px solid #e3ebf6;border-radius:8px;">
      <polyline fill="none" stroke="${color}" stroke-width="2.2" points="${coords.join(" ")}" />
    </svg>`;
}

function renderInventory() {
  const q = document.getElementById("inv-search").value.trim().toLowerCase();
  const sf = document.getElementById("inv-status-filter").value;

  const all = invState.servers;
  const totalPorts = all.reduce((acc, s) => acc + (s.open_ports || []).length, 0);
  const cpus = all.map((s) => s.cpu_pct).filter((v) => v !== null && v !== undefined);
  const rams = all.map((s) => s.ram_pct).filter((v) => v !== null && v !== undefined);
  const avgCpu = cpus.length ? Math.round(cpus.reduce((a, b) => a + b, 0) / cpus.length) : null;
  const avgRam = rams.length ? Math.round(rams.reduce((a, b) => a + b, 0) / rams.length) : null;

  document.getElementById("kpi-total").textContent = String(all.length);
  document.getElementById("kpi-online").textContent = String(all.filter((s) => s.status === "online").length);
  document.getElementById("kpi-ports").textContent = String(totalPorts);
  document.getElementById("kpi-warn").textContent = String(all.filter((s) => s.status === "warning" || s.status === "critical").length);
  document.getElementById("kpi-offline").textContent = String(all.filter((s) => s.status === "offline").length);
  document.getElementById("kpi-avg-sub").textContent = avgCpu !== null
    ? `Ort. CPU %${avgCpu} • Ort. RAM %${avgRam ?? "-"}`
    : "Tarama bekleniyor";

  const list = all.filter((s) => {
    if (sf === "online" && s.status !== "online") return false;
    if (sf === "alert" && !["warning", "critical", "offline"].includes(s.status)) return false;
    if (q) {
      const hay = `${s.name} ${s.group_name} ${s.host} ${s.os_name || ""} ${(s.open_ports || []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const wrap = document.getElementById("inv-table-wrap");
  if (!all.length) {
    wrap.innerHTML = `<div class="text-center muted text-xs" style="padding:3rem;">
      Henüz sunucu eklenmedi. Hemen test etmek için üstten <strong>+ Bu Makineyi Tara</strong> butonuna tıklayın veya soldan sunucu ekleyin.
    </div>`;
    return;
  }
  if (!list.length) {
    wrap.innerHTML = `<div class="text-center muted text-xs" style="padding:2.5rem;">Filtreye uygun sunucu bulunamadı.</div>`;
    return;
  }

  wrap.innerHTML = `
    <div class="table-wrap">
      <table class="radar-table">
        <thead>
          <tr>
            <th>Sunucu &amp; OS</th>
            <th>Durum / Uyarı</th>
            <th>CPU &amp; RAM</th>
            <th>Disk</th>
            <th>Portlar &amp; Servisler</th>
            <th class="text-right">İşlem</th>
          </tr>
        </thead>
        <tbody>
          ${list
            .map((s) => {
              const scanning = invState.scanningIds.has(s.id);
              const expanded = invState.expandedIds.has(s.id);
              const ramSub = s.ram_total_mb ? `${(s.ram_used_mb / 1024).toFixed(1)} / ${(s.ram_total_mb / 1024).toFixed(1)} GB` : "";
              const diskSub = s.disk_total_gb ? `${s.disk_used_gb} / ${s.disk_total_gb} GB` : "";
              const cpuSub = `${s.cpu_cores || "-"} çekirdek • Load: ${s.cpu_load || "-"}`;
              const portsHtml = (s.open_ports || []).slice(0, 4).map((p) => `<span class="chip font-mono">${escapeHtml(p)}</span>`).join(" ");
              const extraPorts = (s.open_ports || []).length > 4 ? `<span class="chip chip-blue">+${s.open_ports.length - 4} port</span>` : "";
              const svcsHtml = Object.keys(s.services || {}).map((k) => `<span class="chip chip-ok">${escapeHtml(k)}</span>`).join(" ");
              const alertsHtml = (s.alerts || []).map((a) => `<div class="amber-text" style="font-size:0.7rem;margin-top:3px;font-weight:600;">• ${escapeHtml(a)}</div>`).join("");

              const detailRow = expanded
                ? `
                <tr class="detail-row">
                  <td colspan="6" style="padding:1rem 1.2rem;">
                    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:0.9rem;">
                      <div class="detail-card stack-sm">
                        <strong class="navy-text text-xs">Canlı Trend (Son ${(s.history || []).length} ölçüm)</strong>
                        <div class="flex flex-wrap gap-3">
                          <div>
                            <div class="muted" style="font-size:0.68rem;margin-bottom:3px;">CPU % (${s.cpu_pct ?? "-"}%)</div>
                            ${renderSparkline(s.history, "cpu_pct", "#1673c2")}
                          </div>
                          <div>
                            <div class="muted" style="font-size:0.68rem;margin-bottom:3px;">RAM % (${s.ram_pct ?? "-"}%)</div>
                            ${renderSparkline(s.history, "ram_pct", "#e68a00")}
                          </div>
                        </div>
                      </div>

                      <div class="detail-card stack-sm">
                        <strong class="navy-text text-xs">En Çok Kaynak Tüketen İşlemler (Top 5)</strong>
                        ${
                          (s.top_processes || []).length
                            ? `<div style="border:1px solid var(--border);border-radius:8px;overflow:hidden;font-size:0.71rem;">
                                ${s.top_processes
                                  .map(
                                    (p) => `<div class="flex items-center justify-between gap-2" style="padding:5px 8px;border-bottom:1px solid var(--border);">
                                      <span class="navy-text font-mono">${escapeHtml(p.name)} <span class="muted">(${escapeHtml(p.pid)})</span></span>
                                      <span class="font-mono"><strong class="blue-text">CPU ${escapeHtml(p.cpu)}%</strong> • <span class="amber-text">RAM ${escapeHtml(p.mem)}%</span></span>
                                    </div>`
                                  )
                                  .join("")}
                              </div>`
                            : `<div class="muted text-xs">İşlem verisi yok.</div>`
                        }
                      </div>

                      <div class="detail-card stack-sm">
                        <strong class="navy-text text-xs">Tüm Açık Dinleyen Portlar (${(s.open_ports || []).length})</strong>
                        <div class="flex flex-wrap gap-1">
                          ${(s.open_ports || []).map((p) => `<span class="chip font-mono">${escapeHtml(p)}</span>`).join("") || "<span class='muted'>Port yok</span>"}
                        </div>
                        <div class="muted" style="font-size:0.68rem;">IP'ler: ${escapeHtml((s.ip_addresses || []).join(", ") || "-")}</div>
                      </div>
                    </div>
                  </td>
                </tr>`
                : "";

              return `
              <tr>
                <td>
                  <div class="flex flex-wrap items-center gap-2">
                    <strong class="navy-text text-sm">${escapeHtml(s.name)}</strong>
                    <span class="chip chip-blue">${escapeHtml(s.group_name)}</span>
                  </div>
                  <div class="font-mono muted" style="font-size:0.71rem;margin-top:2px;">${escapeHtml(s.host)} • ${escapeHtml(s.os_name || "-")}</div>
                  <div class="muted" style="font-size:0.68rem;">Uptime: ${escapeHtml(s.uptime || "-")} ${s.pending_updates !== null && s.pending_updates !== undefined ? `• Yama: ${s.pending_updates}` : ""}</div>
                </td>
                <td>
                  ${statusChip(s.status)}
                  ${alertsHtml}
                  ${s.last_error ? `<div style="color:#dc2626;font-size:0.68rem;margin-top:3px;max-width:190px;">${escapeHtml(s.last_error)}</div>` : ""}
                </td>
                <td>
                  <div class="stack-sm">
                    ${meterBar("CPU", s.cpu_pct, cpuSub)}
                    ${meterBar("RAM", s.ram_pct, ramSub)}
                  </div>
                </td>
                <td>${meterBar("Disk", s.disk_pct, diskSub)}</td>
                <td>
                  <div class="flex flex-wrap gap-1">${portsHtml || "<span class='muted'>-</span>"} ${extraPorts}</div>
                  ${svcsHtml ? `<div class="flex flex-wrap gap-1" style="margin-top:4px;">${svcsHtml}</div>` : ""}
                </td>
                <td class="text-right" style="white-space:nowrap;">
                  <div class="inline-flex flex-wrap justify-end gap-1">
                    <button type="button" onclick="toggleDetail(${s.id})" class="btn ${expanded ? "btn-primary" : "btn-soft"} btn-sm">${expanded ? "Gizle" : "Detay"}</button>
                    <button type="button" onclick="scanOne(${s.id})" ${scanning ? "disabled" : ""} class="btn btn-soft btn-sm">${scanning ? "..." : "Tara"}</button>
                    <button type="button" onclick="removeServer(${s.id}, '${escapeHtml(s.name)}')" class="btn btn-danger btn-sm">Sil</button>
                  </div>
                </td>
              </tr>${detailRow}`;
            })
            .join("")}
        </tbody>
      </table>
    </div>`;
}

async function fetchServers() {
  const res = await fetch("/api/servers");
  if (!res.ok) return;
  invState.servers = await res.json();
  renderInventory();
}

async function fetchSettings() {
  const res = await fetch("/api/settings");
  if (!res.ok) return;
  const s = await res.json();
  document.getElementById("set-enabled").checked = s.auto_scan_enabled;
  document.getElementById("set-minutes").value = String(s.auto_scan_minutes);
  document.getElementById("set-disk").value = String(s.disk_alert_pct);
  document.getElementById("set-ram").value = String(s.ram_alert_pct);
  document.getElementById("auto-label").textContent = s.auto_scan_enabled
    ? `Otomatik Tarama: ${s.auto_scan_minutes} dk`
    : "Otomatik Tarama: Kapalı";
}

document.getElementById("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    auto_scan_enabled: document.getElementById("set-enabled").checked,
    auto_scan_minutes: parseInt(document.getElementById("set-minutes").value, 10),
    disk_alert_pct: parseInt(document.getElementById("set-disk").value, 10),
    ram_alert_pct: parseInt(document.getElementById("set-ram").value, 10),
  };
  const res = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  if (res.ok) {
    await fetchSettings();
    document.getElementById("settings-panel").classList.add("hidden");
    showToast("Otomatik tarama ayarları kaydedildi.");
  }
});

document.getElementById("single-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    name: document.getElementById("s-name").value.trim(),
    group_name: document.getElementById("s-group").value.trim() || "Genel",
    host: document.getElementById("s-host").value.trim(),
    port: parseInt(document.getElementById("s-port").value, 10) || 22,
    conn_type: document.getElementById("s-type").value,
    username: document.getElementById("s-user").value.trim() || "root",
    key_path: document.getElementById("s-key").value.trim() || null,
  };
  showToast(`${payload.name} ekleniyor ve taranıyor...`);
  const res = await fetch("/api/servers", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await res.json();
  if (!res.ok) showToast(data.detail || "Eklenemedi.");
  else {
    document.getElementById("s-name").value = "";
    document.getElementById("s-host").value = "";
    showToast(`${data.name} tarandı (${data.status}).`);
    await fetchServers();
  }
});

document.getElementById("bulk-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    raw_text: document.getElementById("b-raw").value,
    group_name: document.getElementById("b-group").value.trim() || "Genel",
    conn_type: document.getElementById("b-type").value,
    username: document.getElementById("b-user").value.trim() || "root",
    key_path: document.getElementById("b-key").value.trim() || null,
  };
  const res = await fetch("/api/servers/bulk", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await res.json();
  showToast(`${data.added_count} sunucu içe aktarıldı.`);
  document.getElementById("b-raw").value = "";
  await fetchServers();
});

document.getElementById("btn-add-local").addEventListener("click", async () => {
  showToast("Bu makine taranıyor...");
  const res = await fetch("/api/servers", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "Yerel Makine (Bu PC)", group_name: "Lokal", conn_type: "local", host: "127.0.0.1" }),
  });
  const data = await res.json();
  if (!res.ok) showToast(data.detail || "Zaten ekli.");
  else showToast("Yerel makine tarandı!");
  await fetchServers();
});

document.getElementById("btn-scan-all").addEventListener("click", async () => {
  showToast("Tüm sunucular paralel taranıyor...");
  const res = await fetch("/api/servers/scan-all", { method: "POST" });
  if (res.ok) {
    const d = await res.json();
    showToast(`${d.scanned} sunucu tarandı.`);
    await fetchServers();
  }
});

window.scanOne = async function (id) {
  invState.scanningIds.add(id);
  renderInventory();
  try {
    await fetch(`/api/servers/${id}/scan`, { method: "POST" });
    await fetchServers();
    showToast("Tarama tamamlandı.");
  } finally {
    invState.scanningIds.delete(id);
    renderInventory();
  }
};

window.removeServer = async function (id, name) {
  if (!confirm(`'${name}' envanterden silinsin mi?`)) return;
  await fetch(`/api/servers/${id}`, { method: "DELETE" });
  await fetchServers();
};

window.toggleDetail = function (id) {
  if (invState.expandedIds.has(id)) invState.expandedIds.delete(id);
  else invState.expandedIds.add(id);
  renderInventory();
};

document.getElementById("btn-live-toggle").addEventListener("click", () => {
  invState.liveMode = !invState.liveMode;
  const btn = document.getElementById("btn-live-toggle");
  const dot = document.getElementById("live-dot");
  const lbl = document.getElementById("live-label");
  if (invState.liveMode) {
    btn.classList.add("active-live");
    dot.style.background = "#16a34a";
    lbl.textContent = "Canlı İzleme (5sn): AKTİF";
    showToast("Canlı izleme açıldı (her 5 saniyede bir güncellenir).");
    const tick = async () => {
      await fetch("/api/servers/scan-all", { method: "POST" });
      await fetchServers();
    };
    tick();
    invState.liveTimer = setInterval(tick, 5000);
  } else {
    btn.classList.remove("active-live");
    dot.style.background = "#94a3b8";
    lbl.textContent = "Canlı İzleme (5sn): Kapalı";
    if (invState.liveTimer) clearInterval(invState.liveTimer);
    invState.liveTimer = null;
    showToast("Canlı izleme durduruldu.");
  }
});

document.getElementById("btn-auto-settings").addEventListener("click", () => document.getElementById("settings-panel").classList.toggle("hidden"));
document.getElementById("close-settings").addEventListener("click", () => document.getElementById("settings-panel").classList.add("hidden"));
document.getElementById("mode-single-btn").addEventListener("click", () => {
  document.getElementById("single-form").classList.remove("hidden");
  document.getElementById("bulk-form").classList.add("hidden");
  document.getElementById("mode-single-btn").className = "btn btn-primary flex-1 btn-sm";
  document.getElementById("mode-bulk-btn").className = "btn btn-soft flex-1 btn-sm";
});
document.getElementById("mode-bulk-btn").addEventListener("click", () => {
  document.getElementById("bulk-form").classList.remove("hidden");
  document.getElementById("single-form").classList.add("hidden");
  document.getElementById("mode-bulk-btn").className = "btn btn-primary flex-1 btn-sm";
  document.getElementById("mode-single-btn").className = "btn btn-soft flex-1 btn-sm";
});
document.getElementById("inv-search").addEventListener("input", renderInventory);
document.getElementById("inv-status-filter").addEventListener("change", renderInventory);

fetchSettings();
fetchServers();
