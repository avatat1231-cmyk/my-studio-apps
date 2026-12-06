"""MR 추출 엔진: FFmpeg 전처리/후처리 + RTX 5060 Ti Demucs AI 음원 분리."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from apps.mr_extractor.lyrics import (
    build_karaoke_subtitle_filter,
    lrc_to_srt,
    transcribe_vocals_to_srt,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
APPLIO_PYTHON = PROJECT_ROOT / "tools" / "applio" / ".venv" / "Scripts" / "python.exe"
LOCAL_VENV_PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
GPU_WORKER = Path(__file__).resolve().parent / "gpu_demucs_worker.py"
EXPORTS_DIR = Path(__file__).resolve().parent / "exports"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def resolve_worker_python() -> Path:
    """Demucs AI 워커를 실행할 Python 경로를 탐색합니다 (GPU 전용 venv -> 앱 .venv -> 현재 Python)."""
    for cand in (APPLIO_PYTHON, LOCAL_VENV_PYTHON, Path(sys.executable)):
        if cand.exists():
            return cand
    return Path(sys.executable)

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".wma", ".opus"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".m4v"}
SUPPORTED_MEDIA_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS

MODEL_PRESETS: list[tuple[str, str]] = [
    ("htdemucs", "⚡ 표준 고음질 (htdemucs · RTX 약 10~15초 · 추천)"),
    ("htdemucs_ft", "🌟 최고음질 스튜디오 (htdemucs_ft · 정밀 보컬 제거 · 약 35~45초)"),
]

EXTRACT_MODES: list[tuple[str, str]] = [
    ("mr_only", "🎹 MR(반주)만 추출 (가수 목소리 제거)"),
    ("mr_and_vocals", "🎤 MR(반주) + 보컬 둘 다 따로 저장"),
    ("karaoke_video", "🎬 노래방 영상 (MP4 원본 영상 + MR 반주 합성)"),
]

OUTPUT_FORMATS: list[tuple[str, str]] = [
    ("mp3", "MP3 고음질 (320kbps · 추천)"),
    ("wav", "WAV 무손실 원본 (편집/인쇄용)"),
]


@dataclass
class ExtractionResult:
    source_path: Path
    mr_path: Path
    vocals_path: Path | None = None
    karaoke_video_path: Path | None = None
    lyrics_srt_path: Path | None = None


def find_ffmpeg() -> str:
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    # WinGet 기본 설치 경로 폴백 탐색
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            for cand in winget_root.rglob("ffmpeg.exe"):
                return str(cand)
    raise RuntimeError("FFmpeg를 찾을 수 없습니다. FFmpeg를 설치한 뒤 다시 시도해 주세요.")


def is_video_file(path: Path | str) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTENSIONS


def sanitize_stem(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name.strip()).strip(" .")
    return cleaned or "track"


def build_pitch_shift_filter(semitones: int, sample_rate: int = 44100) -> str:
    """음정(반키)만 바꾸고 노래 속도는 그대로 유지하는 FFmpeg 오디오 필터를 생성합니다."""
    if semitones == 0:
        return ""
    factor = 2.0 ** (float(semitones) / 12.0)
    inv_factor = 1.0 / factor
    # FFmpeg atempo는 0.5~2.0 범위이므로 -6~+6 반키(0.707~1.414)에서 단일 필터로 깔끔히 동작
    return f"asetrate={sample_rate * factor:.2f},aresample={sample_rate},atempo={inv_factor:.6f}"


def check_demucs_gpu_status() -> dict:
    """AI 음원 분리 환경(Demucs + CUDA/CPU)이 준비되어 있는지 점검합니다."""
    worker_py = resolve_worker_python()
    if not worker_py.exists():
        return {"ready": False, "cuda": False, "detail": "Python 실행 환경을 찾을 수 없습니다."}
    code = (
        "import json, torch\n"
        "has_demucs = False\n"
        "try:\n"
        "    import demucs.pretrained\n"
        "    has_demucs = True\n"
        "except Exception:\n"
        "    pass\n"
        "gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else ''\n"
        "print(json.dumps({'cuda': torch.cuda.is_available(), 'gpu': gpu, 'demucs': has_demucs}))"
    )
    try:
        proc = subprocess.run(
            [str(worker_py), "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            info = __import__("json").loads(proc.stdout.strip().splitlines()[-1])
            ready = bool(info.get("demucs"))
            if ready and info.get("cuda"):
                detail = f"GPU AI 준비 완료 ({info['gpu']} · Demucs)"
            elif ready:
                detail = "CPU 모드 준비 완료 (Demucs)"
            else:
                detail = "Demucs 패키지가 설치되어 있지 않습니다."
            return {"ready": ready, "cuda": bool(info.get("cuda")), "gpu": info.get("gpu", ""), "detail": detail}
    except Exception as exc:
        return {"ready": False, "cuda": False, "detail": f"환경 점검 오류: {exc}"}
    return {"ready": False, "cuda": False, "detail": "환경 점검 실패"}


def _run_ffmpeg(cmd: list[str], *, cwd: Path | None = None) -> None:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise RuntimeError(f"FFmpeg 처리 오류:\n{err}")


def _encode_audio(
    ffmpeg_bin: str,
    src_wav: Path,
    dst_path: Path,
    *,
    output_format: str = "mp3",
    semitones: int = 0,
) -> Path:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg_bin, "-y", "-i", str(src_wav)]
    af = build_pitch_shift_filter(semitones, sample_rate=44100)
    if af:
        cmd.extend(["-af", af])
    if output_format == "wav":
        cmd.extend(["-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(dst_path)])
    else:
        cmd.extend(["-c:a", "libmp3lame", "-b:a", "320k", "-ar", "44100", "-ac", "2", str(dst_path)])
    _run_ffmpeg(cmd)
    return dst_path


def extract_mr_from_media(
    input_path: Path | str,
    output_dir: Path | str | None = None,
    *,
    mode: str = "mr_only",  # mr_only | mr_and_vocals | karaoke_video
    model_name: str = "htdemucs",
    output_format: str = "mp3",  # mp3 | wav
    semitones: int = 0,
    add_lyrics_subtitles: bool = True,
    custom_lyrics_path: Path | str | None = None,
    lyrics_language: str = "ko",
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> ExtractionResult:
    """MP3/MP4/WAV 등 미디어에서 가수 목소리를 제거한 고음질 MR(반주)을 추출합니다."""
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {src}")
    worker_py = resolve_worker_python()
    if not worker_py.exists() or not GPU_WORKER.exists():
        raise RuntimeError("AI 음원 분리 워커를 찾을 수 없습니다.")

    ffmpeg_bin = find_ffmpeg()
    out_root = Path(output_dir) if output_dir else EXPORTS_DIR
    out_root.mkdir(parents=True, exist_ok=True)

    stem = sanitize_stem(src.stem)
    key_tag = f"_{semitones:+d}키" if semitones != 0 else ""
    ext = "wav" if output_format == "wav" else "mp3"
    want_karaoke_vid = mode == "karaoke_video"
    has_custom_lyrics = bool(custom_lyrics_path and Path(custom_lyrics_path).exists())
    need_vocals_wav = (mode == "mr_and_vocals") or (want_karaoke_vid and add_lyrics_subtitles and not has_custom_lyrics)

    with tempfile.TemporaryDirectory(prefix="mr_ext_") as td:
        td_path = Path(td)
        prep_wav = td_path / "input_44k.wav"
        raw_mr_wav = td_path / "mr_raw.wav"
        raw_voc_wav = td_path / "vocals_raw.wav"

        if status_cb:
            status_cb(f"1/3 단계: '{src.name}' 오디오 추출 및 정규화 중...")
        if progress_cb:
            progress_cb(5, 100)
        _run_ffmpeg(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(src),
                "-vn",
                "-acodec",
                "pcm_s16le",
                "-ar",
                "44100",
                "-ac",
                "2",
                str(prep_wav),
            ]
        )

        if status_cb:
            status_cb(f"2/3 단계: RTX GPU AI({model_name})로 가수 목소리 제거 중...")
        cmd = [
            str(worker_py),
            str(GPU_WORKER),
            "--input",
            str(prep_wav),
            "--mr-output",
            str(raw_mr_wav),
            "--model",
            model_name,
        ]
        if need_vocals_wav:
            cmd.extend(["--vocals-output", str(raw_voc_wav)])

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=NO_WINDOW,
        )
        last_lines: list[str] = []
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            last_lines.append(line)
            if line.startswith("STATUS:") and status_cb:
                status_cb(line[7:])
            elif line.startswith("PROGRESS:"):
                parts = line.split(":", 3)
                if len(parts) == 4:
                    cur_v, tot_v, msg = int(parts[1]), max(1, int(parts[2])), parts[3]
                    if status_cb:
                        status_cb(msg)
                    if progress_cb:
                        # 10% ~ 78% 구간 매핑
                        progress_cb(10 + int(68 * cur_v / tot_v), 100)
        ret = proc.wait()
        if ret != 0 or not raw_mr_wav.exists():
            raise RuntimeError("AI 음원 분리 오류:\n" + "\n".join(last_lines[-20:]))

        if status_cb:
            status_cb(f"3/3 단계: 최종 MR 파일 인코딩 중... ({ext.upper()}{key_tag})")
        if progress_cb:
            progress_cb(82, 100)

        final_mr = out_root / f"{stem}_MR{key_tag}.{ext}"
        _encode_audio(ffmpeg_bin, raw_mr_wav, final_mr, output_format=output_format, semitones=semitones)

        final_vocals: Path | None = None
        if mode == "mr_and_vocals" and raw_voc_wav.exists():
            final_vocals = out_root / f"{stem}_보컬{key_tag}.{ext}"
            _encode_audio(ffmpeg_bin, raw_voc_wav, final_vocals, output_format=output_format, semitones=semitones)

        final_video: Path | None = None
        final_srt: Path | None = None
        if want_karaoke_vid:
            temp_srt = td_path / "lyrics.srt"
            has_srt = False
            if add_lyrics_subtitles:
                if has_custom_lyrics and custom_lyrics_path:
                    c_path = Path(custom_lyrics_path)
                    if c_path.suffix.lower() == ".lrc":
                        lrc_to_srt(c_path, temp_srt)
                    else:
                        shutil.copyfile(c_path, temp_srt)
                    has_srt = temp_srt.exists() and temp_srt.stat().st_size > 0
                elif raw_voc_wav.exists():
                    if progress_cb:
                        progress_cb(86, 100)
                    transcribe_vocals_to_srt(
                        raw_voc_wav,
                        temp_srt,
                        language=lyrics_language,
                        status_cb=status_cb,
                    )
                    has_srt = temp_srt.exists() and temp_srt.stat().st_size > 0

                if has_srt:
                    final_srt = out_root / f"{stem}_가사.srt"
                    shutil.copyfile(temp_srt, final_srt)

            if status_cb:
                sub_note = " + 하단 가사 자막" if has_srt else ""
                status_cb(f"노래방 영상(MP4{sub_note}) 합성 중...")
            if progress_cb:
                progress_cb(92, 100)

            final_video = out_root / f"{stem}_노래방MR{key_tag}.mp4"
            if is_video_file(src):
                vid_cmd = [ffmpeg_bin, "-y", "-i", str(src), "-i", str(final_mr)]
                if has_srt:
                    vid_cmd.extend(
                        [
                            "-vf",
                            build_karaoke_subtitle_filter("lyrics.srt"),
                            "-c:v",
                            "libx264",
                            "-preset",
                            "veryfast",
                            "-crf",
                            "20",
                            "-pix_fmt",
                            "yuv420p",
                        ]
                    )
                else:
                    vid_cmd.extend(["-c:v", "copy"])
                vid_cmd.extend(["-c:a", "aac", "-b:a", "320k", "-map", "0:v:0", "-map", "1:a:0", "-shortest", str(final_video)])
                _run_ffmpeg(vid_cmd, cwd=td_path)
            else:
                # MP3/WAV 오디오 전용 파일도 노래방 배경 + 하단 가사 자막 MP4 영상으로 자동 제작!
                vid_cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=0x0f172a:s=1280x720:r=24",
                    "-i",
                    str(final_mr),
                ]
                if has_srt:
                    vid_cmd.extend(["-vf", build_karaoke_subtitle_filter("lyrics.srt")])
                vid_cmd.extend(
                    [
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "22",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "320k",
                        "-shortest",
                        str(final_video),
                    ]
                )
                _run_ffmpeg(vid_cmd, cwd=td_path)

        if progress_cb:
            progress_cb(100, 100)
        if status_cb:
            status_cb(f"완료! {final_video.name if final_video else final_mr.name}")

        return ExtractionResult(
            source_path=src,
            mr_path=final_mr,
            vocals_path=final_vocals,
            karaoke_video_path=final_video,
            lyrics_srt_path=final_srt,
        )
