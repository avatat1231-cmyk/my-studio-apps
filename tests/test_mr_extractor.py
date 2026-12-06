"""MR Studio (AI MR 추출기) 단위 테스트."""

from __future__ import annotations

import math
import os
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from apps.mr_extractor.icon import ensure_icon
from apps.mr_extractor.separator import (
    _encode_audio,
    build_pitch_shift_filter,
    check_demucs_gpu_status,
    find_ffmpeg,
    is_video_file,
    sanitize_stem,
)


def _write_test_wav(path: Path, seconds: float = 0.5, sr: int = 44100) -> Path:
    n = int(seconds * sr)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            v = int(12000 * math.sin(2 * math.pi * 440.0 * i / sr))
            frames.extend(struct.pack("<hh", v, v))
        wf.writeframes(bytes(frames))
    return path


class MrExtractorTests(unittest.TestCase):
    def test_icon_and_helpers(self) -> None:
        ico = ensure_icon()
        self.assertTrue(ico.exists())
        self.assertTrue(is_video_file("music_video.mp4"))
        self.assertFalse(is_video_file("song.mp3"))
        self.assertEqual(sanitize_stem('가수: 노래*제목?'), "가수_ 노래_제목_")

    def test_pitch_shift_filter_and_ffmpeg_encode(self) -> None:
        self.assertEqual(build_pitch_shift_filter(0), "")
        f_up = build_pitch_shift_filter(2)
        self.assertIn("asetrate=", f_up)
        self.assertIn("atempo=", f_up)

        ff = find_ffmpeg()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _write_test_wav(root / "in.wav")
            out_mp3 = _encode_audio(ff, src, root / "out_MR.mp3", output_format="mp3", semitones=-2)
            self.assertTrue(out_mp3.exists())
            self.assertGreater(out_mp3.stat().st_size, 1000)

    def test_demucs_gpu_env_ready(self) -> None:
        info = check_demucs_gpu_status()
        self.assertTrue(info["ready"], info.get("detail"))
        self.assertTrue(info["cuda"])

    def test_gui_offscreen_startup(self) -> None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from apps.mr_extractor.app import MrExtractorWindow

        app = QApplication.instance() or QApplication([])
        win = MrExtractorWindow()
        self.assertEqual(win.tabs.count(), 2)
        self.assertEqual(win.mode_combo.count(), 3)
        self.assertEqual(win.model_combo.count(), 2)
        self.assertEqual(win.format_combo.count(), 2)
        self.assertTrue(win.cb_lyrics.isChecked())
        self.assertEqual(win.echo_combo.count(), 4)
        self.assertGreaterEqual(win.lb_dev_combo.count(), 1)
        win.close()

    def test_wasapi_loopback_device_and_rms_level(self) -> None:
        from apps.mr_extractor.loopback import compute_pcm16_rms_level, list_wasapi_loopback_devices

        devs = list_wasapi_loopback_devices()
        self.assertGreaterEqual(len(devs), 1)
        self.assertEqual(compute_pcm16_rms_level(b"\x00\x00\x00\x00"), 0)
        loud = struct.pack("<hh", 20000, -20000) * 16
        self.assertGreater(compute_pcm16_rms_level(loud), 50)

    def test_whisper_16k_ffmpeg_loader_bypasses_pyav(self) -> None:
        from apps.mr_extractor.lyrics import _load_wav_16k_mono_float32

        with tempfile.TemporaryDirectory() as td:
            wav = _write_test_wav(Path(td) / "voc.wav", seconds=0.5)
            arr = _load_wav_16k_mono_float32(wav)
            self.assertEqual(arr.dtype.name, "float32")
            self.assertGreater(len(arr), 7000)

    def test_vocal_echo_mixer_and_srt_parser(self) -> None:
        from apps.mr_extractor.mixer import build_vocal_fx_filter, mix_mr_and_vocal, parse_srt_entries

        fx = build_vocal_fx_filter("karaoke_hall", vocal_volume=1.2, vocal_offset_ms=40)
        self.assertIn("aecho=", fx)
        self.assertIn("adelay=40|40", fx)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            srt = root / "lyrics.srt"
            srt.write_text("1\n00:00:01,000 --> 00:00:03,500\n첫 번째 가사\n\n2\n00:00:04,000 --> 00:00:06,000\n두 번째 가사\n", encoding="utf-8")
            entries = parse_srt_entries(srt)
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0][2], "첫 번째 가사")

            mr = _write_test_wav(root / "mr.wav", seconds=0.8)
            voc = _write_test_wav(root / "voc.wav", seconds=0.8)
            mixed = mix_mr_and_vocal(
                mr,
                voc,
                root / "내노래.mp3",
                mr_volume=0.85,
                vocal_volume=1.2,
                echo_preset="karaoke_hall",
                vocal_offset_ms=-20,
                output_format="mp3",
            )
            self.assertTrue(mixed.exists())
            self.assertGreater(mixed.stat().st_size, 1500)

    def test_lrc_to_srt_and_karaoke_subtitle_burn(self) -> None:
        from apps.mr_extractor.lyrics import build_karaoke_subtitle_filter, lrc_to_srt
        from apps.mr_extractor.separator import _run_ffmpeg

        ff = find_ffmpeg()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            lrc = root / "song.lrc"
            lrc.write_text("[00:00.10] 동해물과 백두산이\n[00:00.80] 마르고 닳도록\n", encoding="utf-8")
            srt = lrc_to_srt(lrc, root / "lyrics.srt")
            srt_txt = srt.read_text(encoding="utf-8")
            self.assertIn("동해물과 백두산이", srt_txt)
            self.assertIn("00:00:00,100 -->", srt_txt)

            wav = _write_test_wav(root / "mr.wav", seconds=1.2)
            out_mp4 = root / "karaoke_test.mp4"
            _run_ffmpeg(
                [
                    ff,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=0x0f172a:s=640x360:r=15",
                    "-i",
                    str(wav),
                    "-vf",
                    build_karaoke_subtitle_filter("lyrics.srt"),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(out_mp4),
                ],
                cwd=root,
            )
            self.assertTrue(out_mp4.exists())
            self.assertGreater(out_mp4.stat().st_size, 4000)


if __name__ == "__main__":
    unittest.main()
