"""벽돌깨기 게임 스테이지 난이도 및 HTTP 서버 단위 테스트."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from apps.brick_breaker.levels import add_ranking_entry, get_stage_config, load_rankings
from apps.brick_breaker.server import create_server


class TestBrickBreaker(unittest.TestCase):
    def test_stage_difficulty_scales_up(self) -> None:
        s1 = get_stage_config(1)
        s3 = get_stage_config(3)
        s6 = get_stage_config(6)
        self.assertLess(s1["ball_speed"], s3["ball_speed"])
        self.assertLess(s3["ball_speed"], s6["ball_speed"])
        self.assertGreater(s1["paddle_width"], s3["paddle_width"])
        self.assertGreater(s3["paddle_width"], s6["paddle_width"])
        flat_s3 = [v for row in s3["layout"] for v in row]
        self.assertIn(9, flat_s3)
        self.assertIn(2, flat_s3)

    def test_rankings_sort_and_http_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rpath = Path(td) / "rankings.json"
            add_ranking_entry("김철수", 2, 1200, path=rpath)
            add_ranking_entry("이영희", 4, 3500, path=rpath)
            top = load_rankings(rpath)
            self.assertEqual(top[0]["name"], "이영희")
            self.assertEqual(top[0]["stage"], 4)
            self.assertEqual(top[0]["score"], 3500)

            with patch("apps.brick_breaker.levels.RANKINGS_PATH", rpath):
                server = create_server(host="127.0.0.1", port=0)
                port = server.server_address[1]
                t = threading.Thread(target=server.serve_forever, daemon=True)
                t.start()
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                try:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/rankings",
                        data=json.dumps({"name": "박민수", "stage": 5, "score": 5000}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with opener.open(req, timeout=5) as resp:
                        res = json.loads(resp.read().decode("utf-8"))
                        self.assertTrue(res["ok"])
                        self.assertEqual(res["rankings"][0]["name"], "박민수")
                finally:
                    server.shutdown()
                    server.server_close()

    def test_http_server_roundtrip(self) -> None:
        server = create_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("BREAKOUT ARCADE", resp.read().decode("utf-8"))

            with opener.open(f"http://127.0.0.1:{port}/api/stage?stage=4", timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(data["ok"])
                self.assertEqual(data["config"]["stage"], 4)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
