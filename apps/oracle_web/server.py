"""초지능 AI 오라클 웹 서버 (PC · 스마트폰 겸용 HTTP 서버)."""

from __future__ import annotations

import json
import socket
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from apps.oracle_web.engine import METHOD_CATALOG, load_settings, run_oracle_reading, save_settings
from apps.oracle_web.pdf_export import build_oracle_result_pdf

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 12 * 1024 * 1024  # 12MB (사진 업로드 포함)


def get_lan_ip() -> str:
    """같은 Wi-Fi 스마트폰 접속용 로컬 LAN IP 탐색."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        sock.close()


class OracleRequestHandler(BaseHTTPRequestHandler):
    """정적 HTML + JSON API 요청 처리기."""

    server_version = "OracleWeb/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        # 테스트 및 콘솔 출력 깔끔하게 유지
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

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValueError("요청 본문이 너무 큽니다 (최대 12MB).")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON 객체 형식이 필요합니다.")
        return data

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send_html(STATIC_DIR / "index.html")
            return
        if path == "/api/status":
            settings = load_settings()
            port = self.server.server_address[1]
            lan_ip = get_lan_ip()
            self._send_json(
                {
                    "ok": True,
                    "has_api_key": bool(settings.get("gemini_api_key")),
                    "model": settings.get("model"),
                    "lan_url": f"http://{lan_ip}:{port}",
                    "local_url": f"http://localhost:{port}",
                    "methods": METHOD_CATALOG,
                }
            )
            return
        self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/read":
            try:
                result = run_oracle_reading(body)
                self._send_json(result, HTTPStatus.OK)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/settings":
            api_key = str(body.get("gemini_api_key") or "")
            model = str(body.get("model") or "gemini-3.5-flash")
            res = save_settings(api_key=api_key, model=model)
            self._send_json({"ok": True, **res}, HTTPStatus.OK)
            return

        if path == "/api/export_pdf":
            try:
                pdf_bytes = build_oracle_result_pdf(body)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", 'attachment; filename="oracle_result.pdf"')
                self.send_header("Content-Length", str(len(pdf_bytes)))
                self.end_headers()
                self.wfile.write(pdf_bytes)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)


def create_server(host: str = "0.0.0.0", port: int = 8765) -> ThreadingHTTPServer:
    """ThreadingHTTPServer 인스턴스 생성."""
    return ThreadingHTTPServer((host, port), OracleRequestHandler)
