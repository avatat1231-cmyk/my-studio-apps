"""공영주차 도우미 PWA 웹 서버 (Python 표준 라이브러리 기반)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import socket
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from apps.parking_helper.icon import ensure_pwa_icons
from apps.parking_helper.models import AppConfig
from apps.parking_helper.providers import query_nearby_parking, search_destination
from shared.runtime import ensure_utf8_console

STATIC_DIR = Path(__file__).resolve().parent / "static"


def detect_lan_ip() -> str:
    """같은 Wi-Fi의 스마트폰에서 접속할 수 있는 현재 PC의 로컬 IP를 반환합니다."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return str(sock.getsockname()[0])
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


class ParkingRequestHandler(BaseHTTPRequestHandler):
    """정적 PWA 파일 서빙 및 주차장/목적지/설정 REST API 핸들러."""

    config_path: Path | None = None

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return  # 콘솔 로그 노이즈 최소화

    def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / clean).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".webmanifest":
            ctype = "application/manifest+json; charset=utf-8"
        elif ctype and ctype.startswith(("text/", "application/javascript")):
            ctype = f"{ctype}; charset=utf-8"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json({"ok": True})
            return

        if path == "/api/config":
            cfg = AppConfig.load(self.config_path)
            self._send_json(cfg.to_dict())
            return

        if path == "/api/parking":
            try:
                lat = float(qs.get("lat", ["37.5663"])[0])
                lng = float(qs.get("lng", ["126.9779"])[0])
                radius = float(qs.get("radius", ["2000"])[0])
            except ValueError:
                self._send_json({"error": "잘못된 좌표 또는 반경 값입니다."}, HTTPStatus.BAD_REQUEST)
                return
            sort_by = qs.get("sort", ["distance"])[0]
            cfg = AppConfig.load(self.config_path)
            result = query_nearby_parking(
                lat,
                lng,
                radius_m=max(200.0, min(radius, 20000.0)),
                sort_by=sort_by,
                config=cfg,
            )
            self._send_json(result)
            return

        if path == "/api/geocode":
            q = qs.get("q", [""])[0]
            cfg = AppConfig.load(self.config_path)
            items = search_destination(q, config=cfg)
            self._send_json({"query": q, "results": items})
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/config":
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            self._send_json({"error": "JSON 형식이 올바르지 않습니다."}, HTTPStatus.BAD_REQUEST)
            return

        cfg = AppConfig.load(self.config_path)
        if "seoul_api_key" in body:
            cfg.seoul_api_key = str(body["seoul_api_key"] or "").strip()
        if "public_data_key" in body:
            cfg.public_data_key = str(body["public_data_key"] or "").strip()
        if "kakao_rest_key" in body:
            cfg.kakao_rest_key = str(body["kakao_rest_key"] or "").strip()
        if "default_navi" in body and body["default_navi"] in (
            "kakaonavi",
            "tmap",
            "naver",
            "kakaomap",
            "google",
        ):
            cfg.default_navi = str(body["default_navi"])
        cfg.save(self.config_path)
        self._send_json({"saved": True, "config": cfg.to_dict()})


def create_server(host: str = "0.0.0.0", port: int = 8765) -> ThreadingHTTPServer:
    ensure_pwa_icons(STATIC_DIR)
    return ThreadingHTTPServer((host, port), ParkingRequestHandler)


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="공영주차 도우미 PWA 서버를 실행합니다.")
    parser.add_argument("--host", default="0.0.0.0", help="바인딩 호스트 (기본: 0.0.0.0)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8765")),
        help="포트 번호 (기본: PORT 환경변수 또는 8765)",
    )
    args = parser.parse_args(argv)

    server = create_server(args.host, args.port)
    lan_ip = detect_lan_ip()
    print("=" * 60)
    print("  공영주차 도우미 (안드로이드 PWA) 서버가 시작되었습니다!")
    print("=" * 60)
    print(f"  PC 브라우저 접속     : http://localhost:{args.port}")
    print(f"  안드로이드 폰 접속   : http://{lan_ip}:{args.port}")
    print("  (같은 Wi-Fi 연결 후 크롬에서 열고 '홈 화면에 추가'를 누르세요)")
    print("  종료하려면 Ctrl+C를 누르세요.")
    print("=" * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 종료합니다.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
