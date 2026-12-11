"""Webtoon Studio 영상 내보내기 엔진 — 4가지 모드(무음 / BGM / 음성 자막 / BGM+음성 자막) MP4 생성."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageOps

from apps.webtoon_studio.models import PanelItem
from apps.webtoon_studio.stylizer import render_panel_with_overlays

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

OUTPUT_DELIVERABLES: list[tuple[str, str]] = [
    ("webtoon_only", "1. 웹툰만 만들기 (세로 웹툰 PNG)"),
    ("video_only", "2. 영상(애니메이션)만 만들기 (MP4)"),
    ("both", "3. 웹툰 + 영상(애니메이션) 같이 만들기 (PNG + MP4)"),
]

VIDEO_MODES: list[tuple[str, str]] = [
    ("video_only", "1. 영상만 나오는 버전 (무음 웹툰 영상)"),
    ("bgm_only", "2. 배경음악이 있는 버전 (영상 + BGM)"),
    ("tts_only", "3. 자막을 음성으로 들려주는 버전 (영상 + AI 성우 내레이션 · 자막)"),
    ("bgm_and_tts", "4. 2번과 3번을 같이 활용하는 버전 (영상 + BGM + AI 성우 · 자막)"),
]

TTS_VOICES: list[tuple[str, str]] = [
    ("ko-KR-SunHiNeural", "여성 · 선희 (차분하고 자연스러운 낭독)"),
    ("ko-KR-InJoonNeural", "남성 · 인준 (안정적인 내레이션)"),
    ("ko-KR-HyunsuNeural", "남성 · 현수 (또렷한 드라마 톤)"),
]


def find_ffmpeg() -> str:
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            for cand in winget_root.rglob("ffmpeg.exe"):
                return str(cand)
    raise RuntimeError("FFmpeg를 찾을 수 없습니다. FFmpeg를 설치한 뒤 다시 시도해 주세요.")


def find_ffprobe(ffmpeg_bin: str) -> str | None:
    fp = shutil.which("ffprobe")
    if fp:
        return fp
    cand = Path(ffmpeg_bin).with_name("ffprobe.exe")
    return str(cand) if cand.exists() else None


def _run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg 실행 오류:\n{(proc.stderr or proc.stdout).strip()[-700:]}")
    return proc


def extract_panel_speech_text(panel: PanelItem) -> str:
    """컷의 내레이션과 말풍선 대사를 자연스러운 낭독 문장으로 추출합니다."""
    parts: list[str] = []
    for b in panel.bubbles:
        txt = (b.text or "").strip()
        if not txt:
            continue
        speaker = (b.speaker or "").strip()
        if b.style == "narration" or not speaker or speaker == "내레이션":
            parts.append(txt)
        else:
            parts.append(f"{speaker}. {txt}")
    return " ".join(parts).strip()


def _probe_audio_duration(audio_path: Path, ffmpeg_bin: str) -> float:
    ffprobe = find_ffprobe(ffmpeg_bin)
    if ffprobe:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            creationflags=NO_WINDOW,
        )
        try:
            return max(0.5, float(proc.stdout.strip()))
        except Exception:
            pass
    return 3.0


def synthesize_ambient_bgm(dst_wav: Path, duration_sec: float, sample_rate: int = 44100) -> Path:
    """별도 음악 파일이 없을 때 사용할 부드러운 시네마틱 앰비언트 패드 BGM(.wav)을 생성합니다."""
    dur = max(4.0, float(duration_sec))
    t = np.linspace(0, dur, int(sample_rate * dur), endpoint=False, dtype=np.float32)
    # 4마디 코드 진행 (Am - F - C - G) 기반 따뜻한 패드
    chords = [
        (220.0, 261.63, 329.63),
        (174.61, 220.0, 261.63),
        (261.63, 329.63, 392.00),
        (196.00, 246.94, 293.66),
    ]
    bar_len = 4.0
    sig = np.zeros_like(t)
    for idx, (f1, f2, f3) in enumerate(chords):
        mask = ((t // bar_len) % len(chords)) == idx
        chord_wave = (
            0.45 * np.sin(2 * np.pi * f1 * t)
            + 0.35 * np.sin(2 * np.pi * f2 * t)
            + 0.25 * np.sin(2 * np.pi * f3 * t)
        )
        sig[mask] = chord_wave[mask]

    # 전체 페이드 인/아웃
    fade_n = min(len(sig) // 4, int(sample_rate * 1.5))
    if fade_n > 0:
        sig[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        sig[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)

    pcm = np.clip(sig * 0.25 * 32767.0, -32767, 32767).astype(np.int16)
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(dst_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return dst_wav


async def _edge_tts_save(text: str, dst_mp3: Path, voice: str) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text, voice)
    await comm.save(str(dst_mp3))


def synthesize_tts_clip(text: str, dst_mp3: Path, voice: str, ffmpeg_bin: str) -> float:
    """텍스트를 한국어 AI 성우 음성(MP3)으로 합성하고 재생 길이(초)를 반환합니다."""
    if not text.strip():
        return 0.0
    try:
        asyncio.run(_edge_tts_save(text.strip(), dst_mp3, voice))
        if dst_mp3.exists() and dst_mp3.stat().st_size > 0:
            return _probe_audio_duration(dst_mp3, ffmpeg_bin)
    except Exception:
        pass
    return 0.0


def _format_srt_ts(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    h = ms_total // 3_600_000
    m = (ms_total % 3_600_000) // 60_000
    s = (ms_total % 60_000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def export_webtoon_video(
    panels: list[PanelItem],
    output_mp4: str | Path,
    *,
    mode: str = "bgm_and_tts",
    target_size: tuple[int, int] = (720, 1280),
    stage_override: str = "auto",
    color_mode: str = "color",
    bgm_path: str | Path | None = None,
    tts_voice: str = "ko-KR-SunHiNeural",
    default_panel_sec: float = 3.5,
    animate: bool = True,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[Path, Path | None]:
    """웹툰 컷 리스트를 선택된 4가지 오디오/자막 모드 중 하나로 MP4 영상으로 내보냅니다."""
    if not panels:
        raise ValueError("영상으로 내보낼 웹툰 컷이 없습니다.")
    valid_modes = {k for k, _ in VIDEO_MODES}
    if mode not in valid_modes:
        raise ValueError(f"지원하지 않는 영상 모드입니다: {mode}")

    ffmpeg_bin = find_ffmpeg()
    out_mp4 = Path(output_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    # H.264 호환 짝수 해상도 보장
    vw = target_size[0] + (target_size[0] % 2)
    vh = target_size[1] + (target_size[1] % 2)
    use_bgm = mode in ("bgm_only", "bgm_and_tts")
    use_tts = mode in ("tts_only", "bgm_and_tts")

    with tempfile.TemporaryDirectory(prefix="wt_vid_") as td:
        td_path = Path(td)
        concat_lines: list[str] = []
        audio_segments: list[Path] = []
        srt_entries: list[str] = []
        cursor_sec = 0.0

        for idx, panel in enumerate(panels, start=1):
            if progress_cb:
                progress_cb(f"컷 {idx}/{len(panels)} 렌더링 및 오디오 준비 중...")

            rendered = render_panel_with_overlays(
                panel,
                target_size=(vw, vh),
                stage_override=stage_override,
                color_mode=color_mode,
            )
            fitted = ImageOps.pad(rendered, (vw, vh), color=(12, 14, 20), method=Image.Resampling.LANCZOS)
            frame_png = td_path / f"frame_{idx:03d}.png"
            fitted.save(frame_png, format="PNG")

            speech = extract_panel_speech_text(panel)
            tts_dur = 0.0
            tts_mp3 = td_path / f"tts_{idx:03d}.mp3"
            if use_tts and speech:
                tts_dur = synthesize_tts_clip(speech, tts_mp3, tts_voice, ffmpeg_bin)

            panel_dur = max(float(default_panel_sec), tts_dur + 0.65) if tts_dur > 0 else float(default_panel_sec)

            # FFmpeg concat demuxer용 항목
            safe_png = str(frame_png).replace("\\", "/").replace("'", "'\\''")
            concat_lines.append(f"file '{safe_png}'")
            concat_lines.append(f"duration {panel_dur:.3f}")

            if use_tts:
                seg_wav = td_path / f"seg_{idx:03d}.wav"
                if tts_dur > 0 and tts_mp3.exists():
                    # TTS 음성을 정확히 panel_dur 길이의 스테레오 44.1kHz WAV로 패딩
                    _run_cmd(
                        [
                            ffmpeg_bin,
                            "-y",
                            "-i",
                            str(tts_mp3),
                            "-af",
                            f"apad=whole_dur={panel_dur:.3f}",
                            "-t",
                            f"{panel_dur:.3f}",
                            "-ar",
                            "44100",
                            "-ac",
                            "2",
                            "-c:a",
                            "pcm_s16le",
                            str(seg_wav),
                        ]
                    )
                else:
                    _run_cmd(
                        [
                            ffmpeg_bin,
                            "-y",
                            "-f",
                            "lavfi",
                            "-i",
                            "anullsrc=r=44100:cl=stereo",
                            "-t",
                            f"{panel_dur:.3f}",
                            "-c:a",
                            "pcm_s16le",
                            str(seg_wav),
                        ]
                    )
                audio_segments.append(seg_wav)

            if speech:
                start_ts = _format_srt_ts(cursor_sec)
                end_ts = _format_srt_ts(cursor_sec + panel_dur - 0.1)
                srt_entries.append(f"{len(srt_entries) + 1}\n{start_ts} --> {end_ts}\n{speech}\n")

            cursor_sec += panel_dur

        # concat demuxer 마지막 프레임 유지용 중복 라인
        last_png = str(td_path / f"frame_{len(panels):03d}.png").replace("\\", "/").replace("'", "'\\''")
        concat_lines.append(f"file '{last_png}'")
        concat_txt = td_path / "concat.txt"
        concat_txt.write_text("\n".join(concat_lines), encoding="utf-8")

        raw_video_mp4 = td_path / "video_raw.mp4"
        if progress_cb:
            progress_cb("영상 인코딩(H.264 애니메이션) 중...")
        vf_filter = (
            f"fps=24,scale={int(vw * 1.06)}:{int(vh * 1.06)},crop={vw}:{vh}:"
            "x='(iw-ow)/2+sin(t*0.7)*8':y='(ih-oh)/2+cos(t*0.5)*8',format=yuv420p"
            if animate
            else "fps=24,format=yuv420p"
        )
        _run_cmd(
            [
                ffmpeg_bin,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_txt),
                "-vf",
                vf_filter,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                str(raw_video_mp4),
            ]
        )

        # 자막 .srt 저장 (TTS 모드 또는 대사가 있을 때)
        out_srt: Path | None = None
        if srt_entries and use_tts:
            out_srt = out_mp4.with_suffix(".srt")
            out_srt.write_text("\n".join(srt_entries), encoding="utf-8")

        # 최종 오디오 트랙 합성
        if mode == "video_only":
            shutil.copyfile(raw_video_mp4, out_mp4)
            return out_mp4, out_srt

        bgm_src: Path | None = None
        if use_bgm:
            if bgm_path and Path(bgm_path).exists():
                bgm_src = Path(bgm_path)
            else:
                bgm_src = td_path / "ambient_bgm.wav"
                synthesize_ambient_bgm(bgm_src, cursor_sec + 1.0)

        tts_full_wav = td_path / "tts_full.wav"
        if use_tts and audio_segments:
            a_list = td_path / "audio_concat.txt"
            a_list.write_text(
                "\n".join(f"file '{str(p).replace(chr(92), '/')}'" for p in audio_segments),
                encoding="utf-8",
            )
            _run_cmd(
                [
                    ffmpeg_bin,
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(a_list),
                    "-c:a",
                    "pcm_s16le",
                    str(tts_full_wav),
                ]
            )

        if progress_cb:
            progress_cb("오디오 믹싱 및 최종 MP4 마무리 중...")

        if mode == "bgm_only" and bgm_src:
            _run_cmd(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(raw_video_mp4),
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(bgm_src),
                    "-filter_complex",
                    f"[1:a]volume=0.25,afade=t=out:st={max(0.0, cursor_sec - 1.5):.2f}:d=1.5[aout]",
                    "-map",
                    "0:v",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    str(out_mp4),
                ]
            )
        elif mode == "tts_only":
            _run_cmd(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(raw_video_mp4),
                    "-i",
                    str(tts_full_wav),
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    str(out_mp4),
                ]
            )
        elif mode == "bgm_and_tts" and bgm_src:
            _run_cmd(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(raw_video_mp4),
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(bgm_src),
                    "-i",
                    str(tts_full_wav),
                    "-filter_complex",
                    (
                        f"[1:a]volume=0.16,afade=t=out:st={max(0.0, cursor_sec - 1.5):.2f}:d=1.5[bgm];"
                        "[2:a]volume=1.0[tts];"
                        "[bgm][tts]amix=inputs=2:duration=shortest:dropout_transition=2[aout]"
                    ),
                    "-map",
                    "0:v",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    str(out_mp4),
                ]
            )

    return out_mp4, out_srt
