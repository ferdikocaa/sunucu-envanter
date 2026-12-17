from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
from urllib.parse import urlparse

from app.inventory_service import (
    bulk_import_servers,
    create_server,
    delete_server,
    export_csv,
    get_settings,
    init_db,
    list_servers,
    scan_all_servers,
    scan_server,
    start_background_scheduler,
    update_settings,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
SRV_ID_RE = re.compile(r"^/api/servers/(\d+)$")
SRV_SCAN_RE = re.compile(r"^/api/servers/(\d+)/scan$")


class Handler(BaseHTTPRequestHandler):
    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, file_path: Path):
        if not file_path.exists() or not file_path.is_file():
            self.send_error(404, "Not Found")
            return
        ctype, _ = mimetypes.guess_type(str(file_path))
        body = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._send_file(STATIC_DIR / "index.html")
        if path.startswith("/static/"):
            target = (STATIC_DIR / path[len("/static/"):]).resolve()
            if str(target).startswith(str(STATIC_DIR.resolve())):
                return self._send_file(target)
            return self.send_error(403)
        if path == "/api/servers":
            return self._send_json(list_servers())
        if path == "/api/settings":
            return self._send_json(get_settings())
        if path == "/api/export.csv":
            body = export_csv().encode("utf-8-sig")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=sunucu-envanter.csv")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404, "Not Found")

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/settings":
            return self._send_json(update_settings(self._read_json()))

        if path == "/api/servers":
            try:
                srv = create_server(self._read_json())
                scanned = scan_server(srv["id"]) or srv
                return self._send_json(scanned, status=201)
            except ValueError as e:
                return self._send_json({"detail": str(e)}, status=400)

        if path == "/api/servers/bulk":
            p = self._read_json()
            added = bulk_import_servers(
                raw_text=p.get("raw_text") or "",
                group_name=p.get("group_name") or "Genel",
                conn_type=p.get("conn_type") or "ssh_linux",
                username=p.get("username") or "root",
                key_path=p.get("key_path") or None,
            )
            return self._send_json({"added_count": len(added), "servers": added}, status=201)

        if path == "/api/servers/scan-all":
            res = scan_all_servers()
            return self._send_json({"scanned": len(res), "servers": res})

        m = SRV_SCAN_RE.match(path)
        if m:
            res = scan_server(int(m.group(1)))
            if not res:
                return self._send_json({"detail": "Sunucu bulunamadı."}, status=404)
            return self._send_json(res)

        self.send_error(404, "Not Found")

    def do_DELETE(self):
        path = urlparse(self.path).path
        m = SRV_ID_RE.match(path)
        if m:
            if not delete_server(int(m.group(1))):
                return self._send_json({"detail": "Sunucu bulunamadı."}, status=404)
            return self._send_json({"status": "deleted"})
        self.send_error(404, "Not Found")


def run(host: str = "0.0.0.0", port: int = 8090):
    init_db()
    start_background_scheduler()
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Sunucu Envanter Paneli çalışıyor: http://{host}:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    run()
