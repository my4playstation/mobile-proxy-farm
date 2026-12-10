"""HTTP API + web panel (stdlib only).

Auth: send the API key as `Authorization: Bearer <key>` or `X-API-Key: <key>`.
Without an api_key the farm only starts on a loopback address (see config.validate).
"""
from __future__ import annotations

import hmac
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__

PANEL = Path(__file__).resolve().parent / "panel" / "index.html"
ROUTE = re.compile(r"^/api/phones/([a-z0-9-]+)(?:/(rotate|lock|unlock|reboot))?$")


def make_handler(farm):
    settings = farm.settings

    class Handler(BaseHTTPRequestHandler):
        server_version = f"mobile-proxy-farm/{__version__}"
        sys_version = ""

        def log_message(self, fmt, *args):  # quiet: the farm has its own event log
            pass

        def _send(self, code: int, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self) -> bool:
            if not settings.api_key:
                return True
            given = self.headers.get("X-API-Key") or ""
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                given = auth[7:].strip()
            return hmac.compare_digest(given.encode(), settings.api_key.encode())

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                data = json.loads(self.rfile.read(min(length, 65536)))
                return data if isinstance(data, dict) else {}
            except ValueError:
                return {}

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html") and settings.panel:
                return self._send(200, PANEL.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/health":
                return self._send(200, {"ok": True, "version": __version__, "phones": len(farm.phones),
                                        "auth": bool(settings.api_key)})
            if not self._authorized():
                return self._send(401, {"ok": False, "error": "missing or wrong API key"})
            if path == "/api/phones":
                return self._send(200, {"ok": True, "time": int(time.time()),
                                        "phones": [rt.status() for rt in farm.phones.values()]})
            m = ROUTE.match(path)
            if m and not m.group(2) and m.group(1) in farm.phones:
                return self._send(200, {"ok": True, **farm.phones[m.group(1)].status()})
            return self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if not self._authorized():
                return self._send(401, {"ok": False, "error": "missing or wrong API key"})
            m = ROUTE.match(path)
            if not m or not m.group(2):
                return self._send(404, {"ok": False, "error": "not found"})
            rt = farm.phones.get(m.group(1))
            if rt is None:
                return self._send(404, {"ok": False, "error": "unknown phone"})
            body, action = self._body(), m.group(2)
            if action == "rotate":
                res = rt.rotate(by=str(body.get("by") or "api")[:20], force=bool(body.get("force")),
                                token=str(body.get("token") or ""))
                return self._send(200 if res.get("ok") else 409, res)
            if action == "lock":
                res = rt.lock(str(body.get("owner") or "client"), int(body.get("ttl") or 600))
                return self._send(200 if res["ok"] else 409, res)
            if action == "unlock":
                res = rt.unlock(str(body.get("token") or ""))
                return self._send(200 if res["ok"] else 409, res)
            if action == "reboot":
                return self._send(200, rt.reboot())
            return self._send(404, {"ok": False, "error": "not found"})

    return Handler


def serve(farm, host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(farm))
    httpd.daemon_threads = True
    return httpd
