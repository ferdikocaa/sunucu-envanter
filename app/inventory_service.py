import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "inventory.db"

_scheduler_thread: Optional[threading.Thread] = None
_scheduler_stop = threading.Event()


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    with _conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inv_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute("INSERT OR IGNORE INTO inv_settings (key, value) VALUES ('auto_scan_enabled', '1')")
        conn.execute("INSERT OR IGNORE INTO inv_settings (key, value) VALUES ('auto_scan_minutes', '30')")
        conn.execute("INSERT OR IGNORE INTO inv_settings (key, value) VALUES ('disk_alert_pct', '85')")
        conn.execute("INSERT OR IGNORE INTO inv_settings (key, value) VALUES ('ram_alert_pct', '90')")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inv_servers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                group_name TEXT DEFAULT 'Genel',
                conn_type TEXT DEFAULT 'ssh' NOT NULL, -- ssh_linux, ssh_windows, local
                host TEXT NOT NULL,
                port INTEGER DEFAULT 22 NOT NULL,
                username TEXT DEFAULT 'root',
                key_path TEXT,
                status TEXT DEFAULT 'pending', -- online, warning, critical, offline, pending
                os_name TEXT,
                kernel TEXT,
                uptime TEXT,
                cpu_cores INTEGER,
                cpu_pct INTEGER,
                cpu_load TEXT,
                ram_total_mb INTEGER,
                ram_used_mb INTEGER,
                ram_pct INTEGER,
                disk_total_gb REAL,
                disk_used_gb REAL,
                disk_pct INTEGER,
                ip_addresses TEXT,
                open_ports TEXT,
                services_json TEXT,
                top_processes_json TEXT,
                pending_updates INTEGER,
                alerts_json TEXT,
                last_error TEXT,
                last_scanned_at TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        cols = [r[1] for r in conn.execute("PRAGMA table_info(inv_servers)").fetchall()]
        if "cpu_pct" not in cols:
            conn.execute("ALTER TABLE inv_servers ADD COLUMN cpu_pct INTEGER")
        if "top_processes_json" not in cols:
            conn.execute("ALTER TABLE inv_servers ADD COLUMN top_processes_json TEXT")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inv_metrics_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                server_id INTEGER NOT NULL REFERENCES inv_servers(id) ON DELETE CASCADE,
                cpu_pct INTEGER,
                ram_pct INTEGER,
                disk_pct INTEGER,
                recorded_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def get_settings() -> Dict[str, Any]:
    with _conn() as conn:
        rows = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM inv_settings").fetchall()}
    return {
        "auto_scan_enabled": rows.get("auto_scan_enabled", "1") == "1",
        "auto_scan_minutes": int(rows.get("auto_scan_minutes", "30") or "30"),
        "disk_alert_pct": int(rows.get("disk_alert_pct", "85") or "85"),
        "ram_alert_pct": int(rows.get("ram_alert_pct", "90") or "90"),
    }


def update_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    cur = get_settings()
    enabled = bool(payload.get("auto_scan_enabled", cur["auto_scan_enabled"]))
    minutes = max(1, min(1440, int(payload.get("auto_scan_minutes", cur["auto_scan_minutes"]))))
    disk_pct = max(50, min(99, int(payload.get("disk_alert_pct", cur["disk_alert_pct"]))))
    ram_pct = max(50, min(99, int(payload.get("ram_alert_pct", cur["ram_alert_pct"]))))

    pairs = [
        ("auto_scan_enabled", "1" if enabled else "0"),
        ("auto_scan_minutes", str(minutes)),
        ("disk_alert_pct", str(disk_pct)),
        ("ram_alert_pct", str(ram_pct)),
    ]
    with _conn() as conn:
        for k, v in pairs:
            conn.execute(
                "INSERT INTO inv_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, v),
            )
        conn.commit()
    return get_settings()


def _jload(raw: Optional[str], default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _row_to_server(r: sqlite3.Row, history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "group_name": r["group_name"] or "Genel",
        "conn_type": r["conn_type"],
        "host": r["host"],
        "port": r["port"],
        "username": r["username"],
        "key_path": r["key_path"],
        "status": r["status"] or "pending",
        "os_name": r["os_name"],
        "kernel": r["kernel"],
        "uptime": r["uptime"],
        "cpu_cores": r["cpu_cores"],
        "cpu_pct": r["cpu_pct"],
        "cpu_load": r["cpu_load"],
        "ram_total_mb": r["ram_total_mb"],
        "ram_used_mb": r["ram_used_mb"],
        "ram_pct": r["ram_pct"],
        "disk_total_gb": r["disk_total_gb"],
        "disk_used_gb": r["disk_used_gb"],
        "disk_pct": r["disk_pct"],
        "ip_addresses": _jload(r["ip_addresses"], []),
        "open_ports": _jload(r["open_ports"], []),
        "services": _jload(r["services_json"], {}),
        "top_processes": _jload(r["top_processes_json"], []),
        "history": history if history is not None else [],
        "pending_updates": r["pending_updates"],
        "alerts": _jload(r["alerts_json"], []),
        "last_error": r["last_error"],
        "last_scanned_at": r["last_scanned_at"],
        "created_at": r["created_at"],
    }


def list_servers() -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM inv_servers ORDER BY id DESC").fetchall()
        res = []
        for r in rows:
            hrows = conn.execute(
                "SELECT cpu_pct, ram_pct, disk_pct, recorded_at FROM inv_metrics_history WHERE server_id = ? ORDER BY id DESC LIMIT 20",
                (r["id"],),
            ).fetchall()
            hist = [dict(h) for h in reversed(hrows)]
            res.append(_row_to_server(r, hist))
    return res


def create_server(payload: Dict[str, Any]) -> Dict[str, Any]:
    name = (payload.get("name") or "").strip()
    group_name = (payload.get("group_name") or "Genel").strip() or "Genel"
    conn_type = (payload.get("conn_type") or "ssh_linux").strip().lower()
    host = (payload.get("host") or "").strip()
    port = int(payload.get("port") or 22)
    username = (payload.get("username") or "root").strip()
    key_path = (payload.get("key_path") or "").strip() or None

    if conn_type == "local":
        if not name:
            name = socket.gethostname() or "Yerel Makine"
        host = "127.0.0.1"
    if not name or not host:
        raise ValueError("Sunucu adı ve Host/IP zorunludur.")
    if conn_type not in ("ssh_linux", "ssh_windows", "local"):
        raise ValueError("Bağlantı tipi ssh_linux, ssh_windows veya local olmalıdır.")

    now = datetime.now(timezone.utc).isoformat()
    with _conn() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO inv_servers (name, group_name, conn_type, host, port, username, key_path, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (name, group_name, conn_type, host, port, username, key_path, now),
            )
            conn.commit()
            sid = cur.lastrowid
        except sqlite3.IntegrityError:
            raise ValueError("Bu isimde bir sunucu zaten kayıtlı.")
        row = conn.execute("SELECT * FROM inv_servers WHERE id = ?", (sid,)).fetchone()
    return _row_to_server(row)


def bulk_import_servers(raw_text: str, group_name: str = "Genel", conn_type: str = "ssh_linux", username: str = "root", key_path: Optional[str] = None) -> List[Dict[str, Any]]:
    added = []
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[,;\s]+", line) if p.strip()]
        if not parts:
            continue
        if len(parts) == 1:
            host = parts[0]
            name = host
            port = 22
        else:
            name = parts[0]
            host = parts[1]
            port = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 22
        try:
            srv = create_server({
                "name": name, "group_name": group_name, "conn_type": conn_type,
                "host": host, "port": port, "username": username, "key_path": key_path,
            })
            added.append(srv)
        except ValueError:
            continue
    return added


def delete_server(server_id: int) -> bool:
    with _conn() as conn:
        cur = conn.execute("DELETE FROM inv_servers WHERE id = ?", (server_id,))
        conn.commit()
        return cur.rowcount > 0


def _run_ssh(srv: sqlite3.Row, remote_cmd: str, timeout: int = 20) -> Tuple[int, str, str]:
    cmd = [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=8",
        "-p", str(srv["port"] or 22),
    ]
    kp = (srv["key_path"] or "").strip()
    if kp:
        cmd.extend(["-i", str(Path(kp).expanduser())])
    cmd.append(f"{srv['username']}@{srv['host']}")
    cmd.append(remote_cmd)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return -1, "", "SSH zaman aşımına uğradı."
    except Exception as e:
        return -1, "", str(e)


def _collect_local() -> Dict[str, Any]:
    """Bu makinenin gerçek sistem bilgilerini (macOS / Linux) sıfır bağımlılıkla toplar."""
    sys_name = platform.system()
    os_name = f"{sys_name} {platform.mac_ver()[0] or platform.release()}".strip()
    kernel = platform.release()
    cpu_cores = os.cpu_count() or 1
    try:
        la = os.getloadavg()
        cpu_load = f"{la[0]:.2f} / {la[1]:.2f} / {la[2]:.2f}"
    except Exception:
        cpu_load = "-"

    # Disk
    usage = shutil.disk_usage("/")
    disk_total_gb = round(usage.total / (1024 ** 3), 1)
    disk_used_gb = round(usage.used / (1024 ** 3), 1)
    disk_pct = int(round((usage.used / usage.total) * 100)) if usage.total else 0

    # RAM (macOS sysctl/vm_stat veya Linux /proc/meminfo)
    ram_total_mb = None
    ram_used_mb = None
    ram_pct = None
    try:
        if sys_name == "Darwin":
            tot = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
            ram_total_mb = tot // (1024 * 1024)
            vm = subprocess.check_output(["vm_stat"], text=True)
            page_size = 16384 if "16384" in vm else 4096
            m_act = re.search(r"Pages active:\s+(\d+)", vm)
            m_wir = re.search(r"Pages wired down:\s+(\d+)", vm)
            m_cmp = re.search(r"Pages occupied by compressor:\s+(\d+)", vm)
            used_pages = sum(int(m.group(1)) for m in (m_act, m_wir, m_cmp) if m)
            ram_used_mb = (used_pages * page_size) // (1024 * 1024)
            ram_pct = min(100, int(round((ram_used_mb / ram_total_mb) * 100))) if ram_total_mb else 0
        elif Path("/proc/meminfo").exists():
            mem = Path("/proc/meminfo").read_text()
            mt = int(re.search(r"MemTotal:\s+(\d+)", mem).group(1)) // 1024
            ma = int(re.search(r"MemAvailable:\s+(\d+)", mem).group(1)) // 1024
            ram_total_mb = mt
            ram_used_mb = max(0, mt - ma)
            ram_pct = int(round((ram_used_mb / mt) * 100)) if mt else 0
    except Exception:
        pass

    # Uptime
    uptime = "-"
    try:
        up_out = subprocess.check_output(["uptime"], text=True).strip()
        m_up = re.search(r"up\s+([^,]+(?:,\s+\d+:\d+|\s+\d+\s+mins?)?)", up_out)
        uptime = m_up.group(1).strip() if m_up else up_out[:40]
    except Exception:
        pass

    # IP adresleri
    ips: List[str] = []
    try:
        if sys_name == "Darwin":
            ip = subprocess.check_output(["ipconfig", "getifaddr", "en0"], text=True, stderr=subprocess.DEVNULL).strip()
            if ip:
                ips.append(ip)
    except Exception:
        pass
    if not ips:
        ips.append("127.0.0.1")

    # Açık portlar (hızlı lsof/ss)
    ports: List[str] = []
    try:
        if sys_name == "Darwin":
            out = subprocess.check_output(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"], text=True, stderr=subprocess.DEVNULL, timeout=4)
            seen = set()
            for line in out.splitlines()[1:]:
                m = re.search(r":(\d+)\s+\(LISTEN\)", line)
                if m:
                    p = m.group(1)
                    proc_name = line.split()[0]
                    tag = f"{p}/{proc_name}"
                    if tag not in seen:
                        seen.add(tag)
                        ports.append(tag)
    except Exception:
        pass

    # Aktif CPU % ve Top 5 İşlem
    cpu_pct = None
    top_processes: List[Dict[str, Any]] = []
    try:
        ps_out = subprocess.check_output(
            ["ps", "-Arcwwwxo", "pid=,pcpu=,pmem=,comm="] if sys_name == "Darwin" else ["ps", "-eo", "pid=,pcpu=,pmem=,comm=", "--sort=-pcpu"],
            text=True,
            timeout=4,
        )
        total_cpu = 0.0
        for line in ps_out.splitlines():
            parts = line.strip().split(None, 3)
            if len(parts) < 4:
                continue
            try:
                pcpu = float(parts[1].replace(",", "."))
                pmem = float(parts[2].replace(",", "."))
                total_cpu += pcpu
                if len(top_processes) < 5:
                    top_processes.append({
                        "pid": parts[0],
                        "cpu": round(pcpu, 1),
                        "mem": round(pmem, 1),
                        "name": Path(parts[3]).name[:32],
                    })
            except ValueError:
                continue
        cpu_pct = min(100, int(round(total_cpu / max(1, cpu_cores))))
    except Exception:
        pass

    return {
        "os_name": os_name,
        "kernel": kernel,
        "uptime": uptime,
        "cpu_cores": cpu_cores,
        "cpu_pct": cpu_pct,
        "cpu_load": cpu_load,
        "ram_total_mb": ram_total_mb,
        "ram_used_mb": ram_used_mb,
        "ram_pct": ram_pct,
        "disk_total_gb": disk_total_gb,
        "disk_used_gb": disk_used_gb,
        "disk_pct": disk_pct,
        "ip_addresses": ips,
        "open_ports": ports[:20],
        "services": {"python3": "active"},
        "top_processes": top_processes,
        "pending_updates": 0,
    }


def _collect_ssh_linux(srv: sqlite3.Row) -> Dict[str, Any]:
    script = r"""
OS=$(. /etc/os-release 2>/dev/null && echo "${PRETTY_NAME:-$ID}" || uname -s)
KERNEL=$(uname -r)
UPTIME=$(uptime -p 2>/dev/null || uptime | sed 's/.*up //' | cut -d',' -f1)
CORES=$(nproc 2>/dev/null || echo 1)
LOAD=$(awk '{print $1" / "$2" / "$3}' /proc/loadavg 2>/dev/null || echo "-")
CPUPCT=$(awk '/^cpu / {u=$2+$4; t=$2+$4+$5; if(t>0) printf "%d", (u*100)/t}' /proc/stat 2>/dev/null || echo "0")
TOPPS=$(ps -eo pid=,pcpu=,pmem=,comm= --sort=-pcpu 2>/dev/null | head -5 | awk '{printf "%s|%s|%s|%s;", $1,$2,$3,$4}')
RAM=$(free -m 2>/dev/null | awk '/Mem:/ {print $2" "$3}')
DISK=$(df -BG / 2>/dev/null | awk 'NR==2 {gsub("G",""); gsub("%",""); print $2" "$3" "$5}')
IPS=$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -v '^$' | head -4 | tr '\n' ',')
PORTS=$(ss -tulnp 2>/dev/null | awk 'NR>1 {print $5}' | sed 's/.*://' | sort -un | head -20 | tr '\n' ',')
SVCS=""
for s in nginx apache2 httpd docker postgresql mysql mariadb redis-server sshd; do
  if systemctl is-active "$s" >/dev/null 2>&1; then SVCS="${SVCS}${s}:active,"; fi
done
UPDATES="-1"
if command -v apt-get >/dev/null 2>&1; then
  UPDATES=$(apt list --upgradable 2>/dev/null | grep -c upgradable || echo 0)
elif command -v dnf >/dev/null 2>&1; then
  UPDATES=$(dnf check-update -q 2>/dev/null | grep -cE '^[a-zA-Z0-9]' || echo 0)
fi
echo "OS=$OS"
echo "KERNEL=$KERNEL"
echo "UPTIME=$UPTIME"
echo "CORES=$CORES"
echo "CPUPCT=$CPUPCT"
echo "LOAD=$LOAD"
echo "TOPPS=$TOPPS"
echo "RAM=$RAM"
echo "DISK=$DISK"
echo "IPS=$IPS"
echo "PORTS=$PORTS"
echo "SVCS=$SVCS"
echo "UPDATES=$UPDATES"
"""
    code, out, err = _run_ssh(srv, script, timeout=25)
    if code != 0 and not out:
        raise RuntimeError(err or f"SSH bağlantı hatası (kod {code})")

    kv: Dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()

    ram_parts = kv.get("RAM", "").split()
    ram_total = int(ram_parts[0]) if len(ram_parts) >= 2 and ram_parts[0].isdigit() else None
    ram_used = int(ram_parts[1]) if len(ram_parts) >= 2 and ram_parts[1].isdigit() else None
    ram_pct = int(round((ram_used / ram_total) * 100)) if ram_total and ram_used is not None else None

    disk_parts = kv.get("DISK", "").split()
    disk_total = float(disk_parts[0]) if len(disk_parts) >= 3 else None
    disk_used = float(disk_parts[1]) if len(disk_parts) >= 3 else None
    disk_pct = int(disk_parts[2]) if len(disk_parts) >= 3 and disk_parts[2].isdigit() else None

    services = {}
    for pair in kv.get("SVCS", "").split(","):
        if ":" in pair:
            sn, st = pair.split(":", 1)
            services[sn] = st

    top_processes = []
    for entry in kv.get("TOPPS", "").split(";"):
        p = entry.split("|")
        if len(p) == 4:
            try:
                top_processes.append({"pid": p[0], "cpu": float(p[1]), "mem": float(p[2]), "name": p[3][:32]})
            except ValueError:
                pass

    upd_raw = kv.get("UPDATES", "-1")
    pending_updates = int(upd_raw) if upd_raw.isdigit() else None
    cpu_pct = int(kv.get("CPUPCT", "0")) if kv.get("CPUPCT", "").isdigit() else None

    return {
        "os_name": kv.get("OS") or "Linux",
        "kernel": kv.get("KERNEL") or "-",
        "uptime": kv.get("UPTIME") or "-",
        "cpu_cores": int(kv.get("CORES", "1")) if kv.get("CORES", "").isdigit() else 1,
        "cpu_pct": cpu_pct,
        "cpu_load": kv.get("LOAD") or "-",
        "ram_total_mb": ram_total,
        "ram_used_mb": ram_used,
        "ram_pct": ram_pct,
        "disk_total_gb": disk_total,
        "disk_used_gb": disk_used,
        "disk_pct": disk_pct,
        "ip_addresses": [x for x in kv.get("IPS", "").split(",") if x],
        "open_ports": [x for x in kv.get("PORTS", "").split(",") if x],
        "services": services,
        "top_processes": top_processes,
        "pending_updates": pending_updates,
    }


def _collect_ssh_windows(srv: sqlite3.Row) -> Dict[str, Any]:
    ps = r"""
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"
$up = (Get-Date) - $os.LastBootUpTime
$ramTot = [int]([math]::Round($os.TotalVisibleMemorySize / 1024))
$ramFree = [int]([math]::Round($os.FreePhysicalMemory / 1024))
$ramUsed = $ramTot - $ramFree
$diskTot = [math]::Round($disk.Size / 1GB, 1)
$diskUsed = [math]::Round(($disk.Size - $disk.FreeSpace) / 1GB, 1)
$diskPct = if ($disk.Size -gt 0) { [int]([math]::Round((($disk.Size - $disk.FreeSpace) / $disk.Size) * 100)) } else { 0 }
$ips = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -First 4 -ExpandProperty IPAddress) -join ','
$ports = (Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty LocalPort -Unique | Sort-Object | Select-Object -First 15) -join ','
$svcs = (Get-Service -Name W3SVC,MSSQLSERVER,sshd,WinRM -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Running' } | ForEach-Object { $_.Name + ':active' }) -join ','
$cpuPct = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
$topPs = (Get-Process | Sort-Object CPU -Descending | Select-Object -First 5 | ForEach-Object { "$($_.Id)|$([math]::Round($_.CPU,1))|$([math]::Round($_.WorkingSet64/1MB,0))MB|$($_.ProcessName)" }) -join ';'
Write-Output ("OS=" + $os.Caption)
Write-Output ("KERNEL=" + $os.Version)
Write-Output ("UPTIME=" + $up.Days + "g " + $up.Hours + "s")
Write-Output ("CORES=" + $cs.NumberOfLogicalProcessors)
Write-Output ("CPUPCT=" + [int]$cpuPct)
Write-Output ("LOAD=CPU %" + [int]$cpuPct)
Write-Output ("TOPPS=" + $topPs)
Write-Output ("RAM=" + $ramTot + " " + $ramUsed)
Write-Output ("DISK=" + $diskTot + " " + $diskUsed + " " + $diskPct)
Write-Output ("IPS=" + $ips)
Write-Output ("PORTS=" + $ports)
Write-Output ("SVCS=" + $svcs)
"""
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    code, out, err = _run_ssh(srv, f"powershell -NoProfile -NonInteractive -EncodedCommand {enc}", timeout=25)
    if code != 0 and not out:
        raise RuntimeError(err or f"Windows SSH bağlantı hatası (kod {code})")

    kv: Dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()

    ram_parts = kv.get("RAM", "").split()
    ram_total = int(ram_parts[0]) if len(ram_parts) >= 2 and ram_parts[0].isdigit() else None
    ram_used = int(ram_parts[1]) if len(ram_parts) >= 2 and ram_parts[1].isdigit() else None
    ram_pct = int(round((ram_used / ram_total) * 100)) if ram_total and ram_used is not None else None

    disk_parts = kv.get("DISK", "").split()
    disk_total = float(disk_parts[0].replace(",", ".")) if len(disk_parts) >= 3 else None
    disk_used = float(disk_parts[1].replace(",", ".")) if len(disk_parts) >= 3 else None
    disk_pct = int(disk_parts[2]) if len(disk_parts) >= 3 and disk_parts[2].isdigit() else None

    services = {}
    for pair in kv.get("SVCS", "").split(","):
        if ":" in pair:
            sn, st = pair.split(":", 1)
            services[sn] = st

    top_processes = []
    for entry in kv.get("TOPPS", "").split(";"):
        p = entry.split("|")
        if len(p) == 4:
            top_processes.append({"pid": p[0], "cpu": p[1], "mem": p[2], "name": p[3][:32]})

    cpu_pct = int(kv.get("CPUPCT", "0")) if kv.get("CPUPCT", "").isdigit() else None

    return {
        "os_name": kv.get("OS") or "Windows Server",
        "kernel": kv.get("KERNEL") or "-",
        "uptime": kv.get("UPTIME") or "-",
        "cpu_cores": int(kv.get("CORES", "1")) if kv.get("CORES", "").isdigit() else 1,
        "cpu_pct": cpu_pct,
        "cpu_load": kv.get("LOAD") or "-",
        "ram_total_mb": ram_total,
        "ram_used_mb": ram_used,
        "ram_pct": ram_pct,
        "disk_total_gb": disk_total,
        "disk_used_gb": disk_used,
        "disk_pct": disk_pct,
        "ip_addresses": [x for x in kv.get("IPS", "").split(",") if x],
        "open_ports": [x for x in kv.get("PORTS", "").split(",") if x],
        "services": services,
        "top_processes": top_processes,
        "pending_updates": None,
    }


def scan_server(server_id: int) -> Optional[Dict[str, Any]]:
    with _conn() as conn:
        srv = conn.execute("SELECT * FROM inv_servers WHERE id = ?", (server_id,)).fetchone()
        if not srv:
            return None

    settings = get_settings()
    now = datetime.now(timezone.utc).isoformat()
    try:
        if srv["conn_type"] == "local":
            data = _collect_local()
        elif srv["conn_type"] == "ssh_windows":
            data = _collect_ssh_windows(srv)
        else:
            data = _collect_ssh_linux(srv)

        alerts: List[str] = []
        status = "online"
        if data["disk_pct"] is not None and data["disk_pct"] >= settings["disk_alert_pct"]:
            alerts.append(f"Disk kritik: %{data['disk_pct']} dolu")
            status = "critical"
        if data["ram_pct"] is not None and data["ram_pct"] >= settings["ram_alert_pct"]:
            alerts.append(f"RAM yüksek: %{data['ram_pct']} kullanımda")
            if status != "critical":
                status = "warning"
        if data["pending_updates"] and data["pending_updates"] >= 10:
            alerts.append(f"{data['pending_updates']} bekleyen güncelleme")
            if status == "online":
                status = "warning"

        with _conn() as conn:
            conn.execute(
                """
                UPDATE inv_servers SET
                    status=?, os_name=?, kernel=?, uptime=?, cpu_cores=?, cpu_pct=?, cpu_load=?,
                    ram_total_mb=?, ram_used_mb=?, ram_pct=?,
                    disk_total_gb=?, disk_used_gb=?, disk_pct=?,
                    ip_addresses=?, open_ports=?, services_json=?, top_processes_json=?, pending_updates=?,
                    alerts_json=?, last_error=NULL, last_scanned_at=?
                WHERE id=?
                """,
                (
                    status, data["os_name"], data["kernel"], data["uptime"], data["cpu_cores"],
                    data.get("cpu_pct"), data["cpu_load"],
                    data["ram_total_mb"], data["ram_used_mb"], data["ram_pct"],
                    data["disk_total_gb"], data["disk_used_gb"], data["disk_pct"],
                    json.dumps(data["ip_addresses"]), json.dumps(data["open_ports"]),
                    json.dumps(data["services"]), json.dumps(data.get("top_processes", [])),
                    data["pending_updates"],
                    json.dumps(alerts, ensure_ascii=False), now, server_id,
                ),
            )
            conn.execute(
                "INSERT INTO inv_metrics_history (server_id, cpu_pct, ram_pct, disk_pct, recorded_at) VALUES (?, ?, ?, ?, ?)",
                (server_id, data.get("cpu_pct"), data["ram_pct"], data["disk_pct"], now),
            )
            # Sunucu başına son 60 ölçümü sakla
            conn.execute(
                "DELETE FROM inv_metrics_history WHERE server_id = ? AND id NOT IN (SELECT id FROM inv_metrics_history WHERE server_id = ? ORDER BY id DESC LIMIT 60)",
                (server_id, server_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM inv_servers WHERE id = ?", (server_id,)).fetchone()
            hrows = conn.execute(
                "SELECT cpu_pct, ram_pct, disk_pct, recorded_at FROM inv_metrics_history WHERE server_id = ? ORDER BY id DESC LIMIT 20",
                (server_id,),
            ).fetchall()
        return _row_to_server(updated, [dict(h) for h in reversed(hrows)])
    except Exception as e:
        with _conn() as conn:
            conn.execute(
                "UPDATE inv_servers SET status='offline', alerts_json=?, last_error=?, last_scanned_at=? WHERE id=?",
                (json.dumps(["Sunucuya erişilemiyor"], ensure_ascii=False), str(e), now, server_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM inv_servers WHERE id = ?", (server_id,)).fetchone()
        return _row_to_server(updated)


def scan_all_servers() -> List[Dict[str, Any]]:
    with _conn() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM inv_servers").fetchall()]
    results = []
    if not ids:
        return results
    with ThreadPoolExecutor(max_workers=min(10, len(ids))) as pool:
        futs = [pool.submit(scan_server, sid) for sid in ids]
        for f in as_completed(futs):
            res = f.result()
            if res:
                results.append(res)
    return results


def export_csv() -> str:
    rows = list_servers()
    lines = ["Ad,Grup,Tip,Host,Durum,OS,CPU,RAM %,Disk %,Acik Portlar,Bekleyen Guncelleme,Uyarilar,Son Tarama"]
    for s in rows:
        vals = [
            s["name"], s["group_name"], s["conn_type"], s["host"], s["status"],
            s["os_name"] or "", str(s["cpu_cores"] or ""), str(s["ram_pct"] or ""),
            str(s["disk_pct"] or ""), " ".join(s["open_ports"]),
            str(s["pending_updates"] if s["pending_updates"] is not None else ""),
            " | ".join(s["alerts"]), s["last_scanned_at"] or "",
        ]
        escaped = ['"' + v.replace('"', '""') + '"' for v in vals]
        lines.append(",".join(escaped))
    return "\n".join(lines)


def _scheduler_loop():
    last_run = 0.0
    while not _scheduler_stop.is_set():
        try:
            cfg = get_settings()
            interval_sec = max(60, cfg["auto_scan_minutes"] * 60)
            if cfg["auto_scan_enabled"] and (time.time() - last_run) >= interval_sec:
                scan_all_servers()
                last_run = time.time()
        except Exception:
            pass
        _scheduler_stop.wait(15)


def start_background_scheduler():
    global _scheduler_thread
    if _scheduler_thread and _scheduler_thread.is_alive():
        return
    _scheduler_stop.clear()
    _scheduler_thread = threading.Thread(target=_scheduler_loop, daemon=True)
    _scheduler_thread.start()
