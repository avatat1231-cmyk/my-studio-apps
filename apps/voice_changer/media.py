"""ffmpeg / yt-dlp 기반 오디오 추출, 유튜브 내 목소리 샘플 추출, MP4 무손실 재합성 유틸리티."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma"}


def _require_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg가 설치되어 있지 않거나 PATH에서 찾을 수 없습니다.")
    return exe


def parse_timestamp_sec(text: str) -> float | None:
    """'01:25', '1:02:30', '45' 형식의 시간 문자열을 초(float)로 변환합니다. 비어 있으면 None."""
    cleaned = text.strip()
    if not cleaned:
        return None
    parts = cleaned.split(":")
    try:
        nums = [float(p.strip()) for p in parts]
    except ValueError as exc:
        raise ValueError(f"올바른 시간 형식이 아닙니다 (예: 00:30 또는 90): '{text}'") from exc
    if len(nums) == 1:
        return max(0.0, nums[0])
    if len(nums) == 2:
        return max(0.0, nums[0] * 60.0 + nums[1])
    if len(nums) == 3:
        return max(0.0, nums[0] * 3600.0 + nums[1] * 60.0 + nums[2])
    raise ValueError(f"올바른 시간 형식이 아닙니다: '{text}'")


def extract_audio_to_wav(
    media_path: Path | str,
    output_wav: Path | str,
    *,
    sample_rate: int = 16000,
    start_sec: float | None = None,
    duration_sec: float | None = None,
    normalize: bool = True,
) -> Path:
    """MP4/MP3/WAV 등 미디어 파일에서 모노 WAV 오디오를 추출합니다."""
    ffmpeg = _require_ffmpeg()
    src = Path(media_path)
    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg, "-y"]
    if start_sec is not None and start_sec > 0:
        cmd.extend(["-ss", f"{start_sec:.3f}"])
    cmd.extend(["-i", str(src)])
    if duration_sec is not None and duration_sec > 0:
        cmd.extend(["-t", f"{duration_sec:.3f}"])
    cmd.extend(["-vn", "-ac", "1", "-ar", str(sample_rate)])
    if normalize:
        # 음성 대역 하이패스(80Hz) + 음량 정규화로 변환 품질 향상
        cmd.extend(["-af", "highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=11"])
    cmd.extend(["-c:a", "pcm_s16le", str(out)])

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0 or not out.exists():
        err = (proc.stderr or "").strip()[-350:]
        raise RuntimeError(f"오디오 추출 실패:\n{err}")
    return out


def apply_studio_postprocess(
    input_wav: Path | str,
    output_wav: Path | str,
    *,
    sample_rate: int = 44100,
) -> Path:
    """변환된 음성에 방송용 스튜디오 EQ(통울림 컷·명료도 보강·치찰음 억제)와 유튜브 표준 음량(-14 LUFS)을 적용합니다."""
    ffmpeg = _require_ffmpeg()
    src = Path(input_wav)
    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)

    af_chain = ",".join(
        [
            "highpass=f=85",
            "equalizer=f=280:t=q:w=1.2:g=-2.8",
            "equalizer=f=3000:t=q:w=1.1:g=2.2",
            "equalizer=f=6500:t=q:w=1.0:g=-3.0",
            "acompressor=threshold=-18dB:ratio=2.5:attack=10:release=120:makeup=1.5",
            "loudnorm=I=-14:TP=-1.0:LRA=9",
        ]
    )
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(src),
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-af",
        af_chain,
        "-c:a",
        "pcm_s16le",
        str(out),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0 or not out.exists():
        err = (proc.stderr or "").strip()[-350:]
        raise RuntimeError(f"스튜디오 오디오 후보정 실패:\n{err}")
    return out


def mux_audio_with_video(
    video_path: Path | str,
    new_audio_wav: Path | str,
    output_mp4: Path | str,
    *,
    duration_sec: float | None = None,
) -> Path:
    """원본 MP4의 화질은 무손실(-c:v copy)로 유지하고 오디오 트랙만 새 음성으로 교체합니다."""
    ffmpeg = _require_ffmpeg()
    v_src = Path(video_path)
    a_src = Path(new_audio_wav)
    out = Path(output_mp4)
    out.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(v_src),
        "-i",
        str(a_src),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
    ]
    if duration_sec is not None and duration_sec > 0:
        cmd.extend(["-t", f"{duration_sec:.3f}"])
    else:
        cmd.append("-shortest")
    cmd.extend(["-movflags", "+faststart", str(out)])

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0 or not out.exists():
        err = (proc.stderr or "").strip()[-350:]
        raise RuntimeError(f"MP4 영상 재합성 실패:\n{err}")
    return out


def download_youtube_voice_sample(
    url: str,
    output_wav: Path | str,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
    sample_rate: int = 16000,
    status_cb: Callable[[str], None] | None = None,
) -> Path:
    """과거 유튜브 영상 URL에서 음성만 내려받아 지정 구간의 깨끗한 WAV 샘플을 추출합니다."""
    import yt_dlp

    cleaned_url = url.strip()
    if not cleaned_url:
        raise ValueError("유튜브 영상 URL을 입력해 주세요.")

    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="yt_voice_") as td:
        tmp_dir = Path(td)
        if status_cb:
            status_cb("유튜브 영상에서 오디오 스트림을 내려받는 중...")

        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": str(tmp_dir / "source.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([cleaned_url])

        downloaded = [p for p in tmp_dir.iterdir() if p.is_file()]
        if not downloaded:
            raise RuntimeError("유튜브 오디오를 내려받지 못했습니다.")

        dur: float | None = None
        if end_sec is not None:
            st = start_sec or 0.0
            if end_sec <= st:
                raise ValueError("종료 시간은 시작 시간보다 커야 합니다.")
            dur = end_sec - st

        if status_cb:
            status_cb("선택 구간의 음성을 16kHz 깨끗한 WAV로 정리하는 중...")
        return extract_audio_to_wav(
            downloaded[0],
            out,
            sample_rate=sample_rate,
            start_sec=start_sec,
            duration_sec=dur,
            normalize=True,
        )


def get_audio_duration_sec(wav_path: Path | str) -> float:
    """WAV 파일의 길이(초)를 반환합니다."""
    import soundfile as sf

    info = sf.info(str(wav_path))
    return float(info.duration)
