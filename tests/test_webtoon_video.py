"""Webtoon Studio 4가지 모드 MP4 영상 내보내기 단위 테스트."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.webtoon_studio.models import PanelItem, SpeechBubble
from apps.webtoon_studio.video_exporter import (
    OUTPUT_DELIVERABLES,
    VIDEO_MODES,
    export_webtoon_video,
    extract_panel_speech_text,
    synthesize_ambient_bgm,
)


class TestWebtoonVideoExporter(unittest.TestCase):
    def test_video_modes_and_speech_extraction(self) -> None:
        self.assertEqual([k for k, _ in OUTPUT_DELIVERABLES], ["webtoon_only", "video_only", "both"])
        self.assertEqual([k for k, _ in VIDEO_MODES], ["video_only", "bgm_only", "tts_only", "bgm_and_tts"])
        p = PanelItem(
            index=1,
            title="1컷",
            bubbles=[
                SpeechBubble(speaker="내레이션", text="어두운 밤이었다.", style="narration"),
                SpeechBubble(speaker="도진", text="지금 시작한다."),
            ],
        )
        txt = extract_panel_speech_text(p)
        self.assertIn("어두운 밤이었다.", txt)
        self.assertIn("도진. 지금 시작한다.", txt)

    def test_synthesize_ambient_bgm_creates_valid_wav(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "bgm.wav"
            synthesize_ambient_bgm(wav, 4.0)
            self.assertTrue(wav.exists())
            self.assertGreater(wav.stat().st_size, 10_000)

    def test_export_all_four_modes_with_real_ffmpeg(self) -> None:
        panels = [
            PanelItem(
                index=1,
                title="테스트 컷",
                scene_desc="밤 골목길",
                bubbles=[
                    SpeechBubble(speaker="내레이션", text="테스트 내레이션입니다.", style="narration"),
                    SpeechBubble(speaker="주인공", text="테스트 대사입니다."),
                ],
            )
        ]
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # TTS는 네트워크 없이도 테스트되도록 모의 처리하고, 실제 FFmpeg로 4가지 모드 모두 생성 검증
            with patch("apps.webtoon_studio.video_exporter.synthesize_tts_clip", return_value=0.0):
                for mode, _ in VIDEO_MODES:
                    out_mp4 = td_path / f"out_{mode}.mp4"
                    mp4_path, _ = export_webtoon_video(
                        panels,
                        out_mp4,
                        mode=mode,
                        target_size=(360, 640),
                        default_panel_sec=1.5,
                    )
                    self.assertTrue(mp4_path.exists(), f"{mode} failed")
                    self.assertGreater(mp4_path.stat().st_size, 1_000)


if __name__ == "__main__":
    unittest.main()
