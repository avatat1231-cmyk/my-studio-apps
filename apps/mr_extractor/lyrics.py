"""노래방 하단 가사 자막 생성(Whisper AI 보컬 인식 + LRC/SRT 변환 + FFmpeg 자막 필터)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable


def _fmt_srt_time(seconds: float) -> str:
    sec = max(0.0, float(seconds))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms >= 1000:
        s += 1
        ms = 0
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _wrap_lyric_line(text: str, max_chars: int = 24) -> str:
    t = re.sub(r"\s+", " ", text.strip())
    if len(t) <= max_chars:
        return t
    words = t.split(" ")
    lines: list[str] = []
    cur = ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > max_chars:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines[:2])


def write_srt(segments: list[tuple[float, float, str]], output_srt: Path | str) -> Path:
    out = Path(output_srt)
    out.parent.mkdir(parents=True, exist_ok=True)
    blocks: list[str] = []
    idx = 1
    for start, end, text in segments:
        cleaned = _wrap_lyric_line(text)
        if not cleaned:
            continue
        if end <= start:
            end = start + 2.5
        blocks.append(f"{idx}\n{_fmt_srt_time(start)} --> {_fmt_srt_time(end)}\n{cleaned}\n")
        idx += 1
    out.write_text("\n".join(blocks), encoding="utf-8")
    return out


def lrc_to_srt(lrc_path: Path | str, output_srt: Path | str) -> Path:
    """표준 노래방 가사 파일(.lrc: [mm:ss.xx] 가사)을 .srt 자막 파일로 변환합니다."""
    raw = Path(lrc_path).read_text(encoding="utf-8-sig", errors="replace")
    tag_re = re.compile(r"\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]")
    entries: list[tuple[float, str]] = []
    for line in raw.splitlines():
        matches = list(tag_re.finditer(line))
        if not matches:
            continue
        lyric = tag_re.sub("", line).strip()
        if not lyric:
            continue
        for m in matches:
            mm = int(m.group(1))
            ss = int(m.group(2))
            frac = m.group(3) or "0"
            ms = int(frac.ljust(3, "0")[:3]) / 1000.0
            entries.append((mm * 60.0 + ss + ms, lyric))
    entries.sort(key=lambda x: x[0])
    segments: list[tuple[float, float, str]] = []
    for i, (st, txt) in enumerate(entries):
        en = entries[i + 1][0] if i + 1 < len(entries) else st + 4.0
        en = min(en, st + 8.0)
        segments.append((st, max(st + 0.5, en), txt))
    return write_srt(segments, output_srt)


def _load_wav_16k_mono_float32(audio_path: Path | str):
    """PyAV(av.open metadata_errors 충돌) 없이 FFmpeg으로 16kHz mono float32 NumPy 배열을 안전하게 로드합니다."""
    import subprocess
    import numpy as np
    from apps.mr_extractor.separator import NO_WINDOW, find_ffmpeg

    ffmpeg_bin = find_ffmpeg()
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-nostdin",
            "-i",
            str(audio_path),
            "-f",
            "s16le",
            "-ac",
            "1",
            "-acodec",
            "pcm_s16le",
            "-ar",
            "16000",
            "-",
        ],
        capture_output=True,
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace")[-300:]
        raise RuntimeError(f"가사 인식용 오디오 디코딩 오류: {err}")
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_vocals_to_srt(
    vocals_wav: Path | str,
    output_srt: Path | str,
    *,
    language: str = "ko",
    model_size: str = "small",
    status_cb: Callable[[str], None] | None = None,
) -> Path:
    """분리된 순수 보컬 WAV에서 Faster-Whisper AI로 노래 가사 타임스탬프(.srt)를 자동 추출합니다."""
    from faster_whisper import WhisperModel

    if status_cb:
        status_cb(f"AI 가사 자막 인식 중... (Whisper {model_size} · 언어: {language or '자동'})")

    audio_16k = _load_wav_16k_mono_float32(vocals_wav)
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    lang_arg = language.strip() if (language and language.strip() != "auto") else None
    seg_iter, _info = model.transcribe(
        audio_16k,
        language=lang_arg,
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    segments: list[tuple[float, float, str]] = []
    for seg in seg_iter:
        txt = (seg.text or "").strip()
        if txt:
            segments.append((float(seg.start), float(seg.end), txt))
    return write_srt(segments, output_srt)


def build_karaoke_subtitle_filter(srt_filename: str = "lyrics.srt") -> str:
    """화면 하단 중앙에 노래방 스타일(흰 글씨 + 굵은 검정 테두리) 자막을 입히는 FFmpeg 필터 문자열을 반환합니다."""
    style = (
        "FontName=Malgun Gothic,FontSize=22,Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H96000000,"
        "BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=34"
    )
    return f"subtitles='{srt_filename}':force_style='{style}'"
