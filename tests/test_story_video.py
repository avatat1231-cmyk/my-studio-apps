"""소설 오디오북 영상 변환기 모듈 단위 테스트."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from apps.story_video.html_player import generate_html_player
from apps.story_video.pipeline import StoryAudiobookPipeline
from apps.story_video.subtitle_generator import (
    SubtitleCue,
    generate_cues_json,
    generate_srt,
    generate_vtt,
)
from apps.story_video.text_parser import parse_story
from apps.story_video.tts_engine import MockTtsEngine, get_wav_duration
from apps.story_video.video_renderer import find_ffmpeg


class StoryVideoTests(unittest.TestCase):
    def test_parse_story_preserves_verbatim_and_splits_dialog(self) -> None:
        sample_story = (
            "옛날 옛적 깊은 숲속에 작은 오두막이 있었습니다.\n\n"
            '"누구 계신가요?" 길을 잃은 소년이 문을 두드렸습니다.\n'
            "하지만 아무 대답도 돌아오지 않았습니다. 바람만이 세차게 불어왔습니다."
        )
        analysis = parse_story(sample_story, title="숲속 이야기")
        self.assertEqual(analysis.title, "숲속 이야기")
        self.assertGreater(analysis.total_characters, 50)
        self.assertEqual(analysis.paragraph_count, 2)
        self.assertGreaterEqual(analysis.segment_count, 3)

        # 대화 감지 확인
        dialog_segments = [s for s in analysis.segments if s.is_dialog]
        self.assertTrue(any('"누구 계신가요?"' in s.text for s in dialog_segments))

        # 원문 누락 없이 모든 핵심 단어가 포함되어 있는지 확인
        all_text = " ".join(s.text for s in analysis.segments)
        self.assertIn("옛날 옛적", all_text)
        self.assertIn("오두막", all_text)
        self.assertIn("소년이", all_text)
        self.assertIn("바람만이", all_text)

    def test_subtitle_generation_srt_and_vtt(self) -> None:
        cues = [
            SubtitleCue(index=1, start_sec=0.0, end_sec=3.456, text="첫 번째 문장입니다."),
            SubtitleCue(index=2, start_sec=3.456, end_sec=7.123, text="두 번째 문장입니다."),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            srt_path = generate_srt(cues, tmp_path / "test.srt")
            vtt_path = generate_vtt(cues, tmp_path / "test.vtt")
            json_path = generate_cues_json(cues, tmp_path / "cues.json")

            srt_content = srt_path.read_text(encoding="utf-8")
            self.assertIn("00:00:00,000 --> 00:00:03,456", srt_content)
            self.assertIn("첫 번째 문장입니다.", srt_content)

            vtt_content = vtt_path.read_text(encoding="utf-8")
            self.assertIn("WEBVTT", vtt_content)
            self.assertIn("00:00:03.456 --> 00:00:07.123", vtt_content)

            self.assertTrue(json_path.exists())

    def test_html_player_generation(self) -> None:
        cues = [
            SubtitleCue(index=1, start_sec=0.0, end_sec=2.5, text="테스트 텍스트입니다.")
        ]
        with tempfile.TemporaryDirectory() as tmp:
            html_path = generate_html_player(
                title="테스트 소설",
                cues=cues,
                audio_rel_path="audio.wav",
                output_html=Path(tmp) / "player.html",
            )
            content = html_path.read_text(encoding="utf-8")
            self.assertIn("테스트 소설", content)
            self.assertIn("테스트 텍스트입니다.", content)
            self.assertIn("audio.wav", content)

    def test_pipeline_with_mock_tts(self) -> None:
        pipeline = StoryAudiobookPipeline(tts_engine=MockTtsEngine(duration_per_char=0.02))
        sample_text = (
            "어느 날 아침, 눈을 떴을 때 세상은 온통 하얗게 변해 있었습니다.\n"
            "창밖을 바라보며 그는 깊은 생각에 잠겼습니다.\n"
            '"드디어 겨울이 왔구나." 그가 조용히 읊조렸습니다.'
        )
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "test_output"
            result = pipeline.process(
                text=sample_text,
                title="겨울 이야기",
                output_dir=out_dir,
                render_video=False,
            )
            self.assertTrue(result.audio_path.exists())
            self.assertTrue(result.srt_path.exists())
            self.assertTrue(result.vtt_path.exists())
            self.assertTrue(result.html_path.exists())
            self.assertGreater(result.total_duration_seconds, 1.0)

    def test_pipeline_with_mock_tts_and_ffmpeg_render(self) -> None:
        pipeline = StoryAudiobookPipeline(tts_engine=MockTtsEngine(duration_per_char=0.03))
        sample_text = (
            "첫 번째 문장입니다.\n"
            "두 번째 문장이 이어집니다."
        )
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "render_output"
            result = pipeline.process(
                text=sample_text,
                title="테스트 렌더링",
                output_dir=out_dir,
                render_video=True,
            )
            self.assertIsNotNone(result.mp4_path)
            self.assertTrue(result.mp4_path.is_file())
            self.assertGreater(result.mp4_path.stat().st_size, 2000)

    def test_winrt_tts_synthesize_batch(self) -> None:
        from apps.story_video.tts_engine import WindowsWinRTTts
        tts = WindowsWinRTTts()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            items = [
                ("안녕하세요.", tmp_p / "s1.wav"),
                ("반갑습니다.", tmp_p / "s2.wav"),
            ]
            durations = tts.synthesize_batch(items)
            self.assertEqual(len(durations), 2)
            self.assertTrue(items[0][1].exists())
            self.assertTrue(items[1][1].exists())
            self.assertGreater(durations[0], 0.3)
            self.assertGreater(durations[1], 0.3)

    def test_find_ffmpeg(self) -> None:
        ffmpeg_bin = find_ffmpeg()
        self.assertIsNotNone(ffmpeg_bin)
        self.assertTrue(Path(ffmpeg_bin).is_file())

    def test_visual_styles_and_blending(self) -> None:
        from apps.story_video.visual_styles import (
            AVAILABLE_STYLES,
            build_blended_style_prompt,
            generate_scene_prompt,
            plan_story_scenes,
        )

        self.assertIn("ghibli", AVAILABLE_STYLES)
        self.assertIn("ink_wash", AVAILABLE_STYLES)

        # 단일 화풍 프롬프트
        single_p = build_blended_style_prompt(["ink_wash"])
        self.assertIn("traditional Korean ink wash", single_p)

        # 2개 화풍 조화 혼합 프롬프트
        blended_p = build_blended_style_prompt(["ghibli", "ink_wash"])
        self.assertIn("Ghibli", blended_p)
        self.assertIn("Korean", blended_p)

        # 장면 프롬프트 생성 (소설 맥락 -> 영문 프롬프트 매핑 검증)
        scene_p = generate_scene_prompt("조선 한양 종로에 사는 신선 이야기", blended_p)
        self.assertIn("Joseon", scene_p)
        self.assertIn("Style:", scene_p)

        # 소설 큐 목록 기반 장면 분할 계획 검증
        mock_cues = [
            {"index": 1, "start": 0.0, "end": 20.0, "text": "첫 번째 문장"},
            {"index": 2, "start": 20.0, "end": 45.0, "text": "두 번째 문장"},
            {"index": 3, "start": 45.0, "end": 70.0, "text": "세 번째 문장"},
            {"index": 4, "start": 70.0, "end": 95.0, "text": "네 번째 문장"},
        ]
        scenes = plan_story_scenes(mock_cues, target_scene_duration=40.0)
        self.assertGreaterEqual(len(scenes), 2)
        self.assertEqual(scenes[0]["index"], 1)
        self.assertEqual(scenes[0]["start_sec"], 0.0)


    def test_fallback_canvas_generation(self) -> None:
        from apps.story_video.image_generator import AiImageGenerator

        gen = AiImageGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            out_bmp = Path(tmp) / "canvas.bmp"
            gen._generate_fallback_canvas("test prompt", out_bmp, 640, 360)
            self.assertTrue(out_bmp.is_file())
            self.assertGreater(out_bmp.stat().st_size, 50000)

    def test_pipeline_with_ai_artwork_and_ken_burns(self) -> None:
        from apps.story_video.image_generator import AiImageGenerator

        pipeline = StoryAudiobookPipeline(
            tts_engine=MockTtsEngine(duration_per_char=0.03),
            image_generator=AiImageGenerator(),
        )
        sample_text = "숲속 깊은 곳에 신비로운 정원이 있었습니다."
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "ken_burns_output"
            result = pipeline.process(
                text=sample_text,
                title="정원 이야기",
                output_dir=out_dir,
                video_mode="ken_burns",
                selected_styles=["ghibli", "ink_wash"],
                render_video=True,
            )
            self.assertIsNotNone(result.mp4_path)
            self.assertTrue(result.mp4_path.is_file())
            self.assertGreater(result.mp4_path.stat().st_size, 2000)


if __name__ == "__main__":
    unittest.main()
