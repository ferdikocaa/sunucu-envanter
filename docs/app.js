const demoServers = [
  {
    id: 1, name: "Prod-Web-01", group_name: "Prod", host: "10.0.1.10", os_name: "Ubuntu 24.04 LTS",
    uptime: "42 gün", cpu_cores: 8, cpu_pct: 34, cpu_load: "1.42 / 1.28 / 1.15",
    ram_total_mb: 16384, ram_used_mb: 9830, ram_pct: 60, disk_total_gb: 250, disk_used_gb: 132.4, disk_pct: 53,
    status: "online", pending_updates: 3, alerts: [], ip_addresses: ["10.0.1.10"],
    open_ports: ["22/sshd", "80/nginx", "443/nginx", "8080/node", "9100/exporter"],
    services: { nginx: "active", docker: "active", sshd: "active" },
    top_processes: [
      { pid: "1420", name: "nginx", cpu: 14.2, mem: 6.4 },
      { pid: "2188", name: "node", cpu: 11.8, mem: 18.2 },
      { pid: "910", name: "dockerd", cpu: 4.1, mem: 8.5 },
      { pid: "442", name: "systemd-journal", cpu: 1.4, mem: 1.9 },
    ],
    history: [
      { cpu_pct: 28, ram_pct: 58 }, { cpu_pct: 31, ram_pct: 59 }, { cpu_pct: 36, ram_pct: 60 },
      { cpu_pct: 32, ram_pct: 59 }, { cpu_pct: 34, ram_pct: 60 },
    ],
  },
  {
    id: 2, name: "Prod-DB-01", group_name: "Veritabanı", host: "10.0.1.20", os_name: "AlmaLinux 9.4",
    uptime: "118 gün", cpu_cores: 16, cpu_pct: 68, cpu_load: "4.85 / 4.20 / 3.95",
    ram_total_mb: 32768, ram_used_mb: 27850, ram_pct: 85, disk_total_gb: 1000, disk_used_gb: 910.2, disk_pct: 91,
    status: "critical", pending_updates: 14, alerts: ["Disk kritik: %91 dolu", "14 bekleyen güncelleme"],
    ip_addresses: ["10.0.1.20"],
    open_ports: ["22/sshd", "5432/postgres", "6379/redis"],
    services: { postgresql: "active", "redis-server": "active", sshd: "active" },
    top_processes: [
      { pid: "3012", name: "postgres", cpu: 44.6, mem: 52.1 },
      { pid: "3104", name: "postgres: wal", cpu: 12.1, mem: 14.0 },
      { pid: "1840", name: "redis-server", cpu: 7.4, mem: 11.5 },
    ],
    history: [
      { cpu_pct: 62, ram_pct: 83 }, { cpu_pct: 65, ram_pct: 84 }, { cpu_pct: 71, ram_pct: 85 },
      { cpu_pct: 66, ram_pct: 84 }, { cpu_pct: 68, ram_pct: 85 },
    ],
  },
  {
    id: 3, name: "Win-ERP-IIS", group_name: "Windows", host: "10.0.2.15", os_name: "Windows Server 2022",
    uptime: "19g 6s", cpu_cores: 8, cpu_pct: 41, cpu_load: "CPU %41",
    ram_total_mb: 16384, ram_used_mb: 11796, ram_pct: 72, disk_total_gb: 500, disk_used_gb: 312.0, disk_pct: 62,
    status: "online", pending_updates: null, alerts: [], ip_addresses: ["10.0.2.15"],
    open_ports: ["22", "80", "443", "1433", "3389"],
    services: { W3SVC: "active", MSSQLSERVER: "active", sshd: "active" },
    top_processes: [
      { pid: "4120", name: "sqlservr", cpu: 22.5, mem: 38.0 },
      { pid: "5880", name: "w3wp", cpu: 13.4, mem: 19.2 },
    ],
    history: [
      { cpu_pct: 38, ram_pct: 70 }, { cpu_pct: 42, ram_pct: 71 }, { cpu_pct: 39, ram_pct: 72 },
      { cpu_pct: 44, ram_pct: 72 }, { cpu_pct: 41, ram_pct: 72 },
    ],
  },
  {
    id: 4, name: "Backup-Node-02", group_name: "Yedekleme", host: "10.0.3.50", os_name: "Debian 12",
    uptime: "-", cpu_cores: 4, cpu_pct: null, cpu_load: "-",
    ram_total_mb: 8192, ram_used_mb: null, ram_pct: null, disk_total_gb: 2000, disk_used_gb: null, disk_pct: null,
    status: "offline", pending_updates: null, alerts: ["Sunucuya erişilemiyor"], last_error: "SSH zaman aşımına uğradı.",
    ip_addresses: ["10.0.3.50"], open_ports: [], services: {}, top_processes: [], history: [],
  },
];

const expandedIds = new Set([2]);
let liveActive = true;
let liveTimer = null;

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
  setTimeout(() => { el.style.opacity = "0"; setTimeout(() => el.remove(), 250); }, 2500);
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
  return `
    <div class="vol-row">
      <div class="vol-head">
        <span class="muted">${escapeHtml(label)}</span>
        <strong class="${pct >= 90 ? "amber-text" : "navy-text"}">%${pct}</strong>
      </div>
      <div class="vol-track"><div class="vol-fill ${cls}" style="width:${Math.min(100, Math.max(4, pct))}%"></div></div>
      ${subText ? `<div class="muted" style="font-size:0.65rem;">${escapeHtml(subText)}</div>` : ""}
    </div>`;
}

function renderSparkline(history, key, color) {
  const pts = (history || []).map((h) => h[key]).filter((v) => v !== null && v !== undefined);
  if (pts.length < 2) return `<div class="muted" style="font-size:0.68rem;">Veri yok</div>`;
  const w = 185, h = 44, step = w / Math.max(1, pts.length - 1);
  const coords = pts.map((v, i) => `${(i * step).toFixed(1)},${(h - (Math.min(100, Math.max(0, v)) / 100) * (h - 6) - 3).toFixed(1)}`);
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="display:block;background:#f8fafd;border:1px solid #e3ebf6;border-radius:8px;"><polyline fill="none" stroke="${color}" stroke-width="2.2" points="${coords.join(" ")}" /></svg>`;
}

function render() {
  const q = document.getElementById("inv-search").value.trim().toLowerCase();
  const sf = document.getElementById("inv-status-filter").value;

  const totalPorts = demoServers.reduce((acc, s) => acc + s.open_ports.length, 0);
  const cpus = demoServers.map((s) => s.cpu_pct).filter((v) => v !== null);
  const rams = demoServers.map((s) => s.ram_pct).filter((v) => v !== null);
  const avgCpu = Math.round(cpus.reduce((a, b) => a + b, 0) / cpus.length);
  const avgRam = Math.round(rams.reduce((a, b) => a + b, 0) / rams.length);

  document.getElementById("kpi-total").textContent = String(demoServers.length);
  document.getElementById("kpi-online").textContent = String(demoServers.filter((s) => s.status === "online").length);
  document.getElementById("kpi-ports").textContent = String(totalPorts);
  document.getElementById("kpi-warn").textContent = String(demoServers.filter((s) => s.status === "warning" || s.status === "critical").length);
  document.getElementById("kpi-offline").textContent = String(demoServers.filter((s) => s.status === "offline").length);
  document.getElementById("kpi-avg-sub").textContent = `Ort. CPU %${avgCpu} • Ort. RAM %${avgRam}`;

  const list = demoServers.filter((s) => {
    if (sf === "online" && s.status !== "online") return false;
    if (sf === "alert" && !["warning", "critical", "offline"].includes(s.status)) return false;
    if (q && !`${s.name} ${s.group_name} ${s.host} ${s.os_name} ${s.open_ports.join(" ")}`.toLowerCase().includes(q)) return false;
    return true;
  });

  document.getElementById("inv-table-wrap").innerHTML = `
    <div class="table-wrap">
      <table class="radar-table">
        <thead>
          <tr>
            <th>Sunucu &amp; OS</th>
            <th>Durum / Uyarı</th>
            <th>CPU &amp; RAM</th>
            <th>Disk</th>
            <th>Açık Portlar &amp; Servisler</th>
            <th class="text-right">Detay</th>
          </tr>
        </thead>
        <tbody>
          ${list.map((s) => {
            const exp = expandedIds.has(s.id);
            const ramSub = s.ram_used_mb ? `${(s.ram_used_mb / 1024).toFixed(1)} / ${(s.ram_total_mb / 1024).toFixed(1)} GB` : "";
            const diskSub = s.disk_used_gb ? `${s.disk_used_gb} / ${s.disk_total_gb} GB` : "";
            const cpuSub = `${s.cpu_cores} çekirdek • ${s.cpu_load}`;
            const detail = exp ? `
              <tr class="detail-row">
                <td colspan="6" style="padding:1rem 1.2rem;">
                  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:0.9rem;">
                    <div class="detail-card stack-sm">
                      <strong class="navy-text text-xs">Canlı Trend (Son ${s.history.length} ölçüm)</strong>
                      <div class="flex flex-wrap gap-3">
                        <div><div class="muted" style="font-size:0.68rem;margin-bottom:3px;">CPU % (${s.cpu_pct ?? "-"}%)</div>${renderSparkline(s.history, "cpu_pct", "#1673c2")}</div>
                        <div><div class="muted" style="font-size:0.68rem;margin-bottom:3px;">RAM % (${s.ram_pct ?? "-"}%)</div>${renderSparkline(s.history, "ram_pct", "#e68a00")}</div>
                      </div>
                    </div>
                    <div class="detail-card stack-sm">
                      <strong class="navy-text text-xs">En Çok Kaynak Tüketen İşlemler</strong>
                      <div style="border:1px solid var(--border);border-radius:8px;overflow:hidden;font-size:0.71rem;">
                        ${s.top_processes.map((p) => `<div class="flex items-center justify-between gap-2" style="padding:5px 8px;border-bottom:1px solid var(--border);"><span class="navy-text font-mono">${escapeHtml(p.name)} <span class="muted">(${p.pid})</span></span><span class="font-mono"><strong class="blue-text">CPU ${p.cpu}%</strong> • <span class="amber-text">RAM ${p.mem}%</span></span></div>`).join("") || "<div class='muted' style='padding:8px;'>Veri yok</div>"}
                      </div>
                    </div>
                    <div class="detail-card stack-sm">
                      <strong class="navy-text text-xs">Tüm Açık Portlar (${s.open_ports.length})</strong>
                      <div class="flex flex-wrap gap-1">${s.open_ports.map((p) => `<span class="chip font-mono">${escapeHtml(p)}</span>`).join("") || "<span class='muted'>-</span>"}</div>
                    </div>
                  </div>
                </td>
              </tr>` : "";

            return `
            <tr>
              <td>
                <div class="flex flex-wrap items-center gap-2"><strong class="navy-text text-sm">${escapeHtml(s.name)}</strong><span class="chip chip-blue">${escapeHtml(s.group_name)}</span></div>
                <div class="font-mono muted" style="font-size:0.71rem;margin-top:2px;">${escapeHtml(s.host)} • ${escapeHtml(s.os_name)}</div>
                <div class="muted" style="font-size:0.68rem;">Uptime: ${escapeHtml(s.uptime)} ${s.pending_updates !== null ? `• Yama: ${s.pending_updates}` : ""}</div>
              </td>
              <td>${statusChip(s.status)}${s.alerts.map((a) => `<div class="amber-text" style="font-size:0.7rem;margin-top:3px;font-weight:600;">• ${escapeHtml(a)}</div>`).join("")}${s.last_error ? `<div style="color:#dc2626;font-size:0.68rem;margin-top:3px;">${escapeHtml(s.last_error)}</div>` : ""}</td>
              <td><div class="stack-sm">${meterBar("CPU", s.cpu_pct, cpuSub)}${meterBar("RAM", s.ram_pct, ramSub)}</div></td>
              <td>${meterBar("Disk", s.disk_pct, diskSub)}</td>
              <td>
                <div class="flex flex-wrap gap-1">${s.open_ports.slice(0, 4).map((p) => `<span class="chip font-mono">${escapeHtml(p)}</span>`).join("") || "<span class='muted'>-</span>"}</div>
                <div class="flex flex-wrap gap-1" style="margin-top:4px;">${Object.keys(s.services).map((k) => `<span class="chip chip-ok">${escapeHtml(k)}</span>`).join("")}</div>
              </td>
              <td class="text-right"><button type="button" onclick="toggleExp(${s.id})" class="btn ${exp ? "btn-primary" : "btn-soft"} btn-sm">${exp ? "Gizle" : "Detay"}</button></td>
            </tr>${detail}`;
          }).join("")}
        </tbody>
      </table>
    </div>`;
}

window.toggleExp = function (id) {
  if (expandedIds.has(id)) expandedIds.delete(id);
  else expandedIds.add(id);
  render();
};

function tickLive() {
  for (const s of demoServers) {
    if (s.status === "offline") continue;
    s.cpu_pct = Math.max(8, Math.min(96, s.cpu_pct + Math.floor(Math.random() * 9 - 4)));
    s.ram_pct = Math.max(20, Math.min(95, s.ram_pct + Math.floor(Math.random() * 5 - 2)));
    s.ram_used_mb = Math.round((s.ram_total_mb * s.ram_pct) / 100);
    s.history.push({ cpu_pct: s.cpu_pct, ram_pct: s.ram_pct });
    if (s.history.length > 16) s.history.shift();
  }
  render();
}

document.getElementById("btn-live-toggle").addEventListener("click", () => {
  liveActive = !liveActive;
  const btn = document.getElementById("btn-live-toggle");
  const dot = document.getElementById("live-dot");
  const lbl = document.getElementById("live-label");
  if (liveActive) {
    btn.classList.add("active-live");
    dot.style.background = "#16a34a";
    lbl.textContent = "Canlı Akış (3sn): AKTİF";
    liveTimer = setInterval(tickLive, 3000);
  } else {
    btn.classList.remove("active-live");
    dot.style.background = "#94a3b8";
    lbl.textContent = "Canlı Akış (3sn): Durduruldu";
    clearInterval(liveTimer);
  }
});

document.getElementById("btn-export-csv").addEventListener("click", () => {
  const lines = ["Ad,Grup,Host,Durum,OS,CPU%,RAM%,Disk%,Portlar"];
  for (const s of demoServers) {
    lines.push(`"${s.name}","${s.group_name}","${s.host}","${s.status}","${s.os_name}","${s.cpu_pct ?? ""}","${s.ram_pct ?? ""}","${s.disk_pct ?? ""}","${s.open_ports.join(" ")}"`);
  }
  const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "sunucu-envanter.csv";
  a.click();
});

document.getElementById("btn-copy-install").addEventListener("click", () => {
  navigator.clipboard?.writeText("git clone https://github.com/ferdikocaa/sunucu-envanter.git && cd sunucu-envanter && PYTHONPATH=. python3 app/server.py");
  showToast("Kurulum komutu kopyalandı.");
});

document.getElementById("inv-search").addEventListener("input", render);
document.getElementById("inv-status-filter").addEventListener("change", render);

render();
liveTimer = setInterval(tickLive, 3000);
