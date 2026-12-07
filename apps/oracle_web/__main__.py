"""초지능 AI 오라클 웹앱 실행 진입점."""

from __future__ import annotations

import argparse
import threading
import urllib.request
import webbrowser

from apps.oracle_web.server import create_server, get_lan_ip


def _is_already_running(port: int) -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/status", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="초지능 AI 오라클 (4대 운세 통합 웹앱)")
    parser.add_argument("--host", default="0.0.0.0", help="바인딩 호스트 (기본: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8765, help="서버 포트 (기본: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저 자동 실행 안 함")
    args = parser.parse_args()

    local_url = f"http://localhost:{args.port}"
    try:
        server = create_server(host=args.host, port=args.port)
    except OSError:
        if _is_already_running(args.port):
            if not args.no_browser:
                webbrowser.open(local_url)
            return 0
        raise

    actual_port = server.server_address[1]
    local_url = f"http://localhost:{actual_port}"
    lan_url = f"http://{get_lan_ip()}:{actual_port}"

    print("=" * 56)
    print("  초지능 AI 오라클 — 4대 운세 통합 웹앱 실행 중")
    print("=" * 56)
    print(f"  [PC 브라우저]       {local_url}")
    print(f"  [스마트폰 (Wi-Fi)]  {lan_url}")
    print("  종료하려면 Ctrl+C 를 누르세요.")
    print("=" * 56)

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(local_url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 종료합니다.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
