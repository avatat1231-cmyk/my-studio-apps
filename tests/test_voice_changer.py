"""MP4 내 목소리 변환기(apps.voice_changer) 단위 테스트."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from apps.voice_changer.icon import build_ico_bytes
from apps.voice_changer.media import (
    extract_audio_to_wav,
    get_audio_duration_sec,
    mux_audio_with_video,
    parse_timestamp_sec,
)
from apps.voice_changer.vc_engine import (
    _crossfade_concat,
    convert_media_voice,
    estimate_median_f0_hz,
    select_compute_device,
)


class VoiceChangerTests(unittest.TestCase):
    def test_timestamp_parser_and_icon_and_device(self) -> None:
        self.assertIsNone(parse_timestamp_sec(""))
        self.assertAlmostEqual(parse_timestamp_sec("45"), 45.0)
        self.assertAlmostEqual(parse_timestamp_sec("01:30"), 90.0)
        self.assertAlmostEqual(parse_timestamp_sec("1:02:05"), 3725.0)
        with self.assertRaises(ValueError):
            parse_timestamp_sec("abc")

        self.assertIn(select_compute_device(prefer_gpu=True), ("cpu", "cuda"))
        ico = build_ico_bytes((16, 32))
        self.assertTrue(ico.startswith(b"\x00\x00\x01\x00\x02\x00"))

    def test_crossfade_concat(self) -> None:
        a = np.ones(1000, dtype=np.float32)
        b = np.ones(1000, dtype=np.float32) * 0.5
        merged = _crossfade_concat([a, b], overlap_samples=200)
        self.assertEqual(len(merged), 1800)

    def test_voice_profile_cache_hit_and_invalidation(self) -> None:
        import torch

        from apps.voice_changer.vc_engine import (
            has_valid_voice_cache,
            load_cached_matching_set,
            save_cached_matching_set,
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f1 = root / "s1.wav"
            f2 = root / "s2.wav"
            f1.write_bytes(b"sample-1")
            f2.write_bytes(b"sample-2")
            cache_pt = root / "cache.pt"

            self.assertFalse(has_valid_voice_cache([f1], cache_path=cache_pt))
            dummy = torch.randn(10, 16)
            save_cached_matching_set([f1], dummy, cache_path=cache_pt)

            self.assertTrue(has_valid_voice_cache([f1], cache_path=cache_pt))
            loaded = load_cached_matching_set([f1], device="cpu", cache_path=cache_pt)
            self.assertIsNotNone(loaded)
            self.assertEqual(tuple(loaded.shape), (10, 16))

            # 샘플이 추가되면 캐시가 자동 무효화되어야 함
            self.assertFalse(has_valid_voice_cache([f1, f2], cache_path=cache_pt))

    def test_breath_vad_mask_and_studio_eq(self) -> None:
        from apps.voice_changer.media import apply_studio_postprocess
        from apps.voice_changer.vc_engine import build_speech_envelope_mask

        sr = 16000
        # 1초 유성음(발화) + 1초 약한 고주파 숨소리/무음
        t1 = np.arange(sr, dtype=np.float32) / sr
        speech = 0.4 * np.sin(2 * np.pi * 160.0 * t1)
        rng = np.random.default_rng(42)
        breath = rng.normal(0, 0.012, size=sr).astype(np.float32)
        combined = np.concatenate([speech, breath])

        mask = build_speech_envelope_mask(combined, sr=sr, floor_gain=0.04)
        self.assertEqual(len(mask), len(combined))
        # 발화 구간 평균 게인은 높고(>0.85), 숨소리/무음 구간 평균 게인은 낮아야 함(<0.25)
        self.assertGreater(float(np.mean(mask[: sr - 2000])), 0.85)
        self.assertLess(float(np.mean(mask[sr + 3000 :])), 0.25)

        if shutil.which("ffmpeg"):
            with tempfile.TemporaryDirectory() as td:
                src = Path(td) / "in.wav"
                out = Path(td) / "out.wav"
                sf.write(str(src), combined, sr)
                saved = apply_studio_postprocess(src, out, sample_rate=44100)
                self.assertTrue(saved.exists())
                self.assertEqual(sf.info(str(saved)).samplerate, 44100)

    def test_ffmpeg_extract_fast_pitch_and_mp4_mux(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg not available")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sr = 16000
            t = np.arange(sr * 2, dtype=np.float32) / sr
            # 여성 톤(220Hz) 원본 음성 + 남성 톤(120Hz) 내 목소리 샘플 생성
            src_wav = root / "female_src.wav"
            ref_wav = root / "male_ref.wav"
            sf.write(str(src_wav), 0.3 * np.sin(2 * np.pi * 220.0 * t), sr)
            sf.write(str(ref_wav), 0.3 * np.sin(2 * np.pi * 120.0 * t), sr)

            self.assertAlmostEqual(estimate_median_f0_hz(src_wav), 220.0, delta=15.0)
            self.assertAlmostEqual(estimate_median_f0_hz(ref_wav), 120.0, delta=15.0)

            # 테스트용 짧은 MP4 생성
            src_mp4 = root / "sample.mp4"
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=320x240:d=2",
                    "-i",
                    str(src_wav),
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(src_mp4),
                ],
                capture_output=True,
                check=True,
            )

            extracted = extract_audio_to_wav(src_mp4, root / "ext.wav", sample_rate=16000)
            self.assertTrue(extracted.exists())
            self.assertGreater(get_audio_duration_sec(extracted), 1.5)
            # MP4 파일 자체에 대해서도 F0 피치 추정이 오류 없이 동작해야 함
            self.assertAlmostEqual(estimate_median_f0_hz(src_mp4), 220.0, delta=20.0)

            # 전체 파이프라인 (MP4 -> fast_pitch 변환 -> MP4 무손실 재합성)
            out_mp4 = root / "converted.mp4"
            saved = convert_media_voice(
                src_mp4,
                [ref_wav],
                out_mp4,
                engine="fast_pitch",
            )
            self.assertTrue(saved.exists())
            self.assertGreater(saved.stat().st_size, 1000)

            # 직접 mux 테스트
            muxed = mux_audio_with_video(src_mp4, ref_wav, root / "muxed.mp4")
            self.assertTrue(muxed.exists())

    def test_rvc_bridge_helpers_and_dataset_prep(self) -> None:
        from apps.voice_changer.rvc_bridge import (
            build_infer_command,
            list_trained_rvc_models,
            prepare_training_dataset,
            sanitize_model_name,
        )

        self.assertEqual(sanitize_model_name("내 목소리 01!"), "01")
        self.assertEqual(sanitize_model_name("my voice v2"), "my_voice_v2")
        self.assertEqual(sanitize_model_name("   "), "my_voice")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            model_dir = root / "models" / "my_voice"
            model_dir.mkdir(parents=True)
            pth = model_dir / "my_voice.pth"
            idx = model_dir / "added_IVF256_Flat.index"
            ckpt = model_dir / "G_23333.pth"
            pth.write_bytes(b"fake-pth-weights")
            idx.write_bytes(b"fake-index")
            ckpt.write_bytes(b"ignore-checkpoint")

            models = list_trained_rvc_models(models_dir=root / "models", applio_logs_dir=root / "logs")
            self.assertEqual(len(models), 1)
            self.assertEqual(models[0]["pth_path"], pth)
            self.assertEqual(models[0]["index_path"], idx)

            cmd = build_infer_command(
                root / "in.wav",
                root / "out.wav",
                pth,
                idx,
                pitch=-5,
                index_rate=0.85,
                protect=0.33,
                formant_timbre=0.95,
            )
            self.assertIn("infer", cmd)
            self.assertIn("-5", cmd)
            self.assertIn("0.85", cmd)
            self.assertIn("--formant-shifting", cmd)
            self.assertIn("0.95", cmd)
            self.assertIn(str(idx), cmd)

            if shutil.which("ffmpeg"):
                sr = 16000
                t = np.arange(sr, dtype=np.float32) / sr
                src_wav = root / "lecture.wav"
                sf.write(str(src_wav), 0.25 * np.sin(2 * np.pi * 130.0 * t), sr)

                ds_dir, total_sec = prepare_training_dataset([src_wav], root / "ds", sample_rate=48000)
                self.assertGreater(total_sec, 0.8)
                out_wav = ds_dir / "sample_000.wav"
                self.assertTrue(out_wav.exists())
                self.assertEqual(sf.info(str(out_wav)).samplerate, 48000)

    def test_auto_dub_segment_roundtrip_and_timeline(self) -> None:
        from apps.voice_changer.auto_dub import (
            DubSegment,
            format_segments_for_editor,
            parse_segments_from_editor,
            place_clips_on_timeline,
        )

        segs = [
            DubSegment(0.25, 3.50, "안녕하세요, 숨마국어입니다."),
            DubSegment(4.10, 8.75, "오늘은 김연수 작가의 소설가의 일을 살펴보겠습니다."),
        ]
        formatted = format_segments_for_editor(segs)
        parsed = parse_segments_from_editor(formatted)
        self.assertEqual(len(parsed), 2)
        self.assertAlmostEqual(parsed[0].start, 0.25, places=2)
        self.assertAlmostEqual(parsed[1].end, 8.75, places=2)
        self.assertEqual(parsed[1].text, segs[1].text)

        sr = 48000
        clip1 = np.ones(sr // 2, dtype=np.float32) * 0.4
        clip2 = np.ones(sr // 2, dtype=np.float32) * 0.4
        timeline = place_clips_on_timeline([(0.5, clip1), (2.0, clip2)], total_samples=sr * 3, sample_rate=sr)
        self.assertEqual(len(timeline), sr * 3)
        self.assertLess(float(np.max(np.abs(timeline[: int(0.4 * sr)]))), 0.01)
        self.assertGreater(float(np.max(np.abs(timeline[int(0.6 * sr) : int(0.9 * sr)]))), 0.35)

    def test_prosody_profile_and_style_mode_selector(self) -> None:
        from apps.voice_changer.auto_dub import DUB_STYLE_MODES, resolve_user_voice_reference
        from apps.voice_changer.prosody import (
            VoiceProsodyProfile,
            analyze_voice_prosody,
            apply_prosody_dynamics_to_clip,
        )

        self.assertEqual([m[0] for m in DUB_STYLE_MODES], ["prosody_rvc", "f5_clone", "edge_rvc"])

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sr = 16000
            t = np.arange(sr * 5, dtype=np.float32) / sr
            # 강약 변화가 있는 모의 화자 음성
            env = 0.25 + 0.20 * np.sin(2 * np.pi * 1.2 * t)
            wave_sig = env * np.sin(2 * np.pi * 145.0 * t)
            ref_wav = root / "sample_000.wav"
            sf.write(str(ref_wav), wave_sig.astype(np.float32), sr)

            prof = analyze_voice_prosody(ref_wav)
            self.assertEqual(prof.source_count, 1)
            self.assertEqual(prof.best_ref_wav, str(ref_wav))
            self.assertGreaterEqual(prof.dynamic_contrast, 1.05)

            # 평탄한 TTS 클립에 화자 강약·어미 여운 적용 검증
            flat = 0.25 * np.sin(2 * np.pi * 140.0 * np.arange(48000, dtype=np.float32) / 48000.0)
            styled = apply_prosody_dynamics_to_clip(
                flat,
                48000,
                VoiceProsodyProfile(dynamic_contrast=1.5, ending_softness=0.72),
            )
            self.assertEqual(len(styled), len(flat))
            # 문장 앞부분보다 마지막 15% 어미 구간의 RMS가 부드럽게 낮아졌는지 확인
            head_rms = float(np.sqrt(np.mean(styled[:24000] ** 2)))
            tail_rms = float(np.sqrt(np.mean(styled[-7200:] ** 2)))
            self.assertLess(tail_rms, head_rms)

            resolved = resolve_user_voice_reference(ref_voice_path=ref_wav)
            self.assertEqual(resolved, ref_wav)

    def test_smooth_flow_timeline_removes_dead_gaps(self) -> None:
        from apps.voice_changer.auto_dub import build_smooth_flow_timeline

        sr = 48000
        c1 = np.ones(int(0.8 * sr), dtype=np.float32) * 0.3
        c2 = np.ones(int(0.8 * sr), dtype=np.float32) * 0.3
        c3 = np.ones(int(0.8 * sr), dtype=np.float32) * 0.3
        # 총 발화 2.4초 + 0.2초 호흡 2개 = 2.8초 -> 3.0초 영상에 맞춤
        out = build_smooth_flow_timeline([c1, c2, c3], total_duration_sec=3.0, sample_rate=sr)
        self.assertGreaterEqual(len(out), int(3.0 * sr))
        # 문장 사이 정적이 0.2초 내외로 짧아져 1.1초 부근(c2 구간)이 살아있어야 함
        self.assertGreater(float(np.max(np.abs(out[int(1.1 * sr) : int(1.6 * sr)]))), 0.20)


if __name__ == "__main__":
    unittest.main()
