"""Tiny file server for the voice-pack tests. Serves one directory, logs every request with headers.

  q7_serve.py --bind <this host's address> --port 443 --dir ~/.config/roborock-q7b/serve [--tls CERT KEY]

Only GET/HEAD of plain file names inside the directory; everything else is 404 (and logged).
"""
from __future__ import annotations

import argparse, json, os, ssl, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOG = Path.home() / ".config" / "roborock-q7b" / "serve.log"


def make_handler(root: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "nginx"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def _log(self, status, sent):
            entry = {"t": time.strftime("%H:%M:%S"), "peer": self.client_address[0], "method": self.command,
                     "path": self.path, "http": self.request_version, "status": status, "sent": sent,
                     "headers": dict(self.headers.items())}
            line = json.dumps(entry, ensure_ascii=False)
            fd = os.open(LOG, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as out:
                out.write(line + "\n")
            print(line, flush=True)

        def _serve(self, body: bool):
            name = self.path.split("?", 1)[0].lstrip("/")
            target = root / name
            if not name or "/" in name or name.startswith(".") or not target.is_file():
                self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()
                self._log(404, 0); return
            data = target.read_bytes()
            start, end, status = 0, len(data) - 1, 200
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                a, _, b = rng[6:].partition("-")
                if a.isdigit():
                    start = int(a); end = int(b) if b.isdigit() else end; status = 206
            chunk = data[start:end + 1]
            self.send_response(status)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(chunk)))
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            self.end_headers()
            sent = 0
            if body:
                try:
                    self.wfile.write(chunk); sent = len(chunk)
                except OSError:
                    sent = -1
            self._log(status, sent)

        def do_GET(self): self._serve(True)
        def do_HEAD(self): self._serve(False)

        def do_POST(self):
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); self._log(404, 0)

        def log_message(self, *args):  # the JSON line above is the log
            pass

    return Handler


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--bind", required=True); p.add_argument("--port", type=int, required=True)
    p.add_argument("--dir", type=Path, required=True); p.add_argument("--tls", nargs=2, metavar=("CERT", "KEY"))
    a = p.parse_args()
    httpd = ThreadingHTTPServer((a.bind, a.port), make_handler(a.dir.expanduser().resolve()))
    if a.tls:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(a.tls[0], a.tls[1])
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    print(f"serving {a.dir} on {a.bind}:{a.port} tls={'yes' if a.tls else 'no'}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
