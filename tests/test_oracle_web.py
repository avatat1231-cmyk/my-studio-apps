"""초지능 AI 오라클 웹앱 단위 테스트."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.request
from unittest.mock import MagicMock, patch

from apps.oracle_web.engine import run_oracle_reading
from apps.oracle_web.fortune_calc import (
    TAROT_DECK,
    analyze_physiognomy_offline,
    analyze_spiritual_offline,
    calc_daily_fortune,
    calc_numerology,
    calc_saju_palja,
    calc_tojeong_bigyeol,
    calc_western_astrology,
    calc_ziwei_doushu,
    cast_iching_hexagram,
    draw_oracle_card,
    draw_runes,
    draw_tarot,
)
from apps.oracle_web.server import create_server


class TestFortuneCalc(unittest.TestCase):
    def test_saju_palja_structure(self) -> None:
        res = calc_saju_palja(1990, 5, 15, 14, 30, "solar", "male")
        self.assertEqual(len(res["pillars"]), 4)
        self.assertEqual(sum(res["ohaeng_counts"].values()), 8)
        self.assertIn("순행", res["daewoon_direction"])

    def test_saju_lunar_1969_giyu_rooster(self) -> None:
        res = calc_saju_palja(1969, 2, 2, 6, 0, "lunar", "female")
        self.assertEqual(res["solar_date"], "1969-03-19")
        self.assertEqual(res["zodiac_animal"], "닭")
        self.assertEqual(res["pillars"][0]["hangul"], "기유")
        self.assertEqual(res["pillars"][0]["hanja"], "己酉")

    def test_tojeong_astrology_ziwei_numerology(self) -> None:
        tj = calc_tojeong_bigyeol(1990, 5, 15, target_year=2026)
        self.assertEqual(len(tj["monthly_flow"]), 12)
        self.assertEqual(len(tj["gua_code"]), 3)
        self.assertGreater(len({m["label"] for m in tj["monthly_flow"]}), 1)

        ast = calc_western_astrology(1990, 5, 15, 14, 30)
        self.assertIn("황소자리", ast["sun_sign"])

        zw = calc_ziwei_doushu(1990, 5, 15, 14)
        self.assertEqual(len(zw["palaces_order"]), 12)

        num = calc_numerology(1990, 5, 15, "홍길동")
        self.assertGreaterEqual(num["life_path_number"], 1)
        self.assertIsNotNone(num["name_number"])

    def test_daily_fortune_keywords_and_caution(self) -> None:
        import datetime
        daily = calc_daily_fortune(1969, 2, 2, "lunar", target_date=datetime.date(2026, 12, 8))
        self.assertEqual(daily["date"], "2026-12-08")
        self.assertTrue(len(daily["active_keywords"]) >= 3)
        self.assertTrue(len(daily["caution_patterns"]) >= 2)
        self.assertTrue(60 <= daily["score"] <= 100)

    def test_tools_divination(self) -> None:
        self.assertEqual(len(TAROT_DECK), 78)
        tarot = draw_tarot("이직운", count=3, seed=42)
        self.assertEqual(len(tarot["cards"]), 3)

        iching = cast_iching_hexagram("선택", seed=42)
        self.assertEqual(len(iching["lines"]), 6)

        runes = draw_runes("조언", count=3, seed=42)
        self.assertEqual(len(runes["runes"]), 3)

        oracle = draw_oracle_card("오늘", seed=42)
        self.assertTrue(oracle["card_title"])

    def test_appearance_and_spiritual_offline(self) -> None:
        face = analyze_physiognomy_offline("face", notes="이마가 넓음", has_image=True)
        self.assertTrue(face["image_attached"])

        dream = analyze_spiritual_offline("dream", question="용이 하늘로 올라가는 꿈")
        symbols = [s["symbol"] for s in dream["matched_symbols"]]
        self.assertIn("용", symbols)
        self.assertIn("하늘", symbols)


class TestOracleEngineAndServer(unittest.TestCase):
    def test_engine_offline_mode(self) -> None:
        res = run_oracle_reading(
            {
                "methods": ["saju", "tarot", "dream"],
                "name": "테스터",
                "year": 1992,
                "month": 8,
                "day": 20,
                "question": "용 꿈을 꿨습니다",
                "use_ai": False,
                "seed": 7,
            }
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["ai_mode"], "offline")
        self.assertIn("saju", res["calculations"])
        self.assertIn("tarot", res["calculations"])
        self.assertIn("dream", res["calculations"])
        self.assertIn("테스터", res["reading"])

    def test_engine_mocked_gemini_with_image(self) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "## AI 관상 판독\n균형 잡힌 기운입니다."}]}}]
        }
        mock_resp.raise_for_status.return_value = None

        with (
            patch("apps.oracle_web.engine.load_settings", return_value={"gemini_api_key": "fake-key", "model": "gemini-3.5-flash"}),
            patch("apps.oracle_web.engine.requests.post", return_value=mock_resp) as post_mock,
        ):
            res = run_oracle_reading(
                {
                    "methods": ["face"],
                    "use_ai": True,
                    "image_base64": "data:image/png;base64,AAAA",
                }
            )
            self.assertEqual(res["ai_mode"], "gemini (gemini-3.5-flash-lite)")
            self.assertIn("AI 관상 판독", res["reading"])
            sent_parts = post_mock.call_args.kwargs["json"]["contents"][0]["parts"]
            self.assertEqual(len(sent_parts), 2)
            self.assertEqual(sent_parts[1]["inline_data"]["mime_type"], "image/png")

    def test_http_server_roundtrip(self) -> None:
        server = create_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                html = resp.read().decode("utf-8")
                self.assertIn("초지능 AI 오라클", html)

            with opener.open(f"http://127.0.0.1:{port}/api/status", timeout=5) as resp:
                status_data = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(status_data["ok"])
                self.assertIn("saju", status_data["methods"])

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/read",
                data=json.dumps(
                    {"methods": ["saju", "iching", "shinjeom"], "use_ai": False, "seed": 1}
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(req, timeout=5) as resp:
                read_data = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(read_data["ok"])
                self.assertIn("iching", read_data["calculations"])

            req_pdf = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/export_pdf",
                data=json.dumps(
                    {
                        "name": "테스터",
                        "ai_mode": "offline",
                        "calculations": read_data["calculations"],
                        "reading": read_data["reading"],
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(req_pdf, timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                pdf_bytes = resp.read()
                self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
