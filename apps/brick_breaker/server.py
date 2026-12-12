"""벽돌깨기 웹앱 HTTP 서버."""

from __future__ import annotations

import json
import socket
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from apps.brick_breaker.levels import add_ranking_entry, get_stage_config, load_rankings

STATIC_DIR = Path(__file__).resolve().parent / "static"


def get_lan_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        sock.close()


class BrickBreakerHandler(BaseHTTPRequestHandler):
    server_version = "BrickBreaker/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send_json(self, data: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, path: Path) -> None:
        if not path.exists():
            self._send_json({"ok": False, "error": "UI 파일을 찾을 수 없습니다."}, HTTPStatus.NOT_FOUND)
            return
        raw = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        path, _, query = self.path.partition("?")
        if path in ("/", "/index.html"):
            self._send_html(STATIC_DIR / "index.html")
            return
        if path == "/api/stage":
            stage = 1
            for part in query.split("&"):
                if part.startswith("stage="):
                    try:
                        stage = max(1, int(part.split("=", 1)[1]))
                    except ValueError:
                        stage = 1
            self._send_json({"ok": True, "config": get_stage_config(stage)})
            return
        if path == "/api/status":
            port = self.server.server_address[1]
            self._send_json({"ok": True, "lan_url": f"http://{get_lan_ip()}:{port}"})
            return
        if path == "/api/rankings":
            self._send_json({"ok": True, "rankings": load_rankings()})
            return
        self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path != "/api/rankings":
            self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
            name = str(body.get("name") or "").strip()
            stage = int(body.get("stage") or 1)
            score = int(body.get("score") or 0)
            rankings = add_ranking_entry(name, stage, score)
            self._send_json({"ok": True, "rankings": rankings})
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)


def create_server(host: str = "0.0.0.0", port: int = 8767) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), BrickBreakerHandler)
