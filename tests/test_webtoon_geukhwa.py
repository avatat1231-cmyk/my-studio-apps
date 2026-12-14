"""Webtoon Studio 80년대 고전 극화체(80s_geukhwa) 스타일 단위 테스트."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from apps.webtoon_studio.ai_engine import STYLE_PROMPT_MAP
from apps.webtoon_studio.models import ART_STYLES, PanelItem, SpeechBubble
from apps.webtoon_studio.stylizer import export_vertical_scroll_png


class TestWebtoonGeukhwaStyle(unittest.TestCase):
    def test_geukhwa_style_registered_in_models_and_prompts(self) -> None:
        keys = [k for k, _ in ART_STYLES]
        self.assertIn("80s_geukhwa", keys)
        self.assertIn("80s_geukhwa", STYLE_PROMPT_MAP)
        self.assertIn("Geukhwa", STYLE_PROMPT_MAP["80s_geukhwa"])

    def test_geukhwa_vertical_scroll_export_with_banner_and_numbers(self) -> None:
        panels = [
            PanelItem(index=1, title="1컷", scene_desc="마트 앞 부부", bubbles=[SpeechBubble(speaker="아내", text="파 떨어졌네!")]),
            PanelItem(index=2, title="2컷", scene_desc="대파 코너", bubbles=[SpeechBubble(speaker="남편", text="어, 그래 가자.")]),
        ]
        with tempfile.TemporaryDirectory() as td:
            out_png = Path(td) / "geukhwa_scroll.png"
            saved = export_vertical_scroll_png(
                panels,
                out_png,
                target_width=640,
                target_size=(720, 540),
                geukhwa_mode=True,
                title="파 사러 마트 간 날",
            )
            self.assertTrue(saved.exists())
            self.assertGreater(saved.stat().st_size, 10_000)


if __name__ == "__main__":
    unittest.main()
