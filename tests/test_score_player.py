"""악보 인식 및 멀티 악기 연주(apps.score_player) 단위 테스트."""

from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

from apps.score_player.icon import build_ico_bytes
from apps.score_player.instruments import GM_INSTRUMENTS, get_instrument_info
from apps.score_player.omr import merge_scores_sequentially
from apps.score_player.score_model import create_sample_score, load_midi_file
from apps.score_player.synth import render_score_to_wav


class ScorePlayerTests(unittest.TestCase):
    def test_instruments_catalog(self) -> None:
        self.assertGreaterEqual(len(GM_INSTRUMENTS), 30)
        self.assertEqual(get_instrument_info(0).name_ko, "그랜드 피아노")
        self.assertEqual(get_instrument_info(40).timbre_family, "strings")
        self.assertEqual(get_instrument_info(73).timbre_family, "woodwind")

    def test_sample_score_midi_roundtrip_and_merge(self) -> None:
        sample = create_sample_score()
        self.assertEqual(len(sample.tracks), 2)
        self.assertGreater(sample.total_notes, 15)

        # 솔로/음소거 필터 검증
        sample.tracks[0].solo = True
        self.assertEqual(len(sample.active_tracks()), 1)
        sample.tracks[0].solo = False

        with tempfile.TemporaryDirectory() as td:
            mid_path = Path(td) / "sample.mid"
            sample.export_midi(mid_path, tempo_scale=1.2, transpose=2)
            self.assertTrue(mid_path.exists())

            loaded = load_midi_file(mid_path)
            self.assertEqual(len(loaded.tracks), 2)
            self.assertEqual(loaded.total_notes, sample.total_notes)
            # +2 반음 이조 확인
            self.assertEqual(loaded.tracks[0].notes[0].pitch, sample.tracks[0].notes[0].pitch + 2)

        merged = merge_scores_sequentially([sample, sample], title="2페이지 합본")
        self.assertEqual(merged.total_notes, sample.total_notes * 2)
        self.assertGreater(merged.total_duration_sec, sample.total_duration_sec * 1.9)

    def test_wav_synthesis_multi_instrument(self) -> None:
        sample = create_sample_score()
        sample.tracks[0].program = 73  # 플루트
        sample.tracks[1].program = 42  # 첼로

        with tempfile.TemporaryDirectory() as td:
            wav_path = Path(td) / "out.wav"
            render_score_to_wav(sample, wav_path, tempo_scale=1.5, sample_rate=22050)
            self.assertTrue(wav_path.exists())
            with wave.open(str(wav_path), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 2)
                self.assertEqual(wf.getframerate(), 22050)
                self.assertGreater(wf.getnframes(), 22050)

    def test_icon_bytes(self) -> None:
        data = build_ico_bytes((16, 32))
        self.assertTrue(data.startswith(b"\x00\x00\x01\x00\x02\x00"))

    def test_online_search_corpus_and_query_mapping(self) -> None:
        from apps.score_player.online_search import (
            build_external_search_urls,
            load_online_score_result,
            normalize_search_query,
            search_music21_corpus,
        )

        self.assertEqual(normalize_search_query("바흐"), "bach")
        self.assertEqual(normalize_search_query("모차르트"), "mozart")

        urls = build_external_search_urls("쇼팽 녹턴")
        self.assertIn("musescore.com", urls["musescore"])
        self.assertIn("imslp.org", urls["imslp"])

        results = search_music21_corpus("바흐", limit=3)
        self.assertTrue(results)
        self.assertEqual(results[0].action_type, "direct_load")
        loaded = load_online_score_result(results[0])
        self.assertGreater(loaded.total_notes, 0)

    def test_audio_transcribe_difficulties_and_sheet_pdf(self) -> None:
        from apps.score_player.online_search import build_external_search_urls, normalize_search_query
        from apps.score_player.sheet_renderer import render_score_to_sheet_pngs, save_sheet_pngs_to_pdf
        from apps.score_player.transcribe import transcribe_audio_to_score

        # 대중가요/팝송 한글 가수명 매핑 및 외부 검색 URL 검증
        self.assertEqual(normalize_search_query("아이유"), "IU")
        self.assertEqual(normalize_search_query("비틀즈"), "Beatles")
        urls = build_external_search_urls("아이유 밤편지")
        self.assertIn("mapianist.com", urls["mapia"])
        self.assertIn("akbobada.com", urls["akbobada"])

        # 샘플 악보를 WAV로 만든 뒤 초급/중급/고급 채보 및 오선보 PDF 생성 검증
        sample = create_sample_score()
        with tempfile.TemporaryDirectory() as td:
            wav_path = Path(td) / "song.wav"
            render_score_to_wav(sample, wav_path, sample_rate=22050)

            counts = {}
            for diff, label in [("beginner", "초급"), ("intermediate", "중급"), ("advanced", "고급")]:
                sc = transcribe_audio_to_score(wav_path, difficulty=diff)  # type: ignore[arg-type]
                self.assertGreater(sc.total_notes, 0)
                counts[diff] = sc.total_notes
                pngs = render_score_to_sheet_pngs(sc, difficulty_label=label)
                self.assertGreaterEqual(len(pngs), 1)
                pdf_out = save_sheet_pngs_to_pdf(pngs, Path(td) / f"{diff}.pdf")
                self.assertTrue(pdf_out.exists())
                self.assertGreater(pdf_out.stat().st_size, 1000)

            self.assertLessEqual(counts["beginner"], counts["advanced"] + 5)


if __name__ == "__main__":
    unittest.main()
