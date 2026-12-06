"""반주(MR) + 사용자 목소리 녹음 믹싱(노래방 에코/리버브·볼륨·싱크 보정) 및 SRT 가사 파서."""

from __future__ import annotations

import re
from pathlib import Path

from apps.mr_extractor.separator import _run_ffmpeg, find_ffmpeg

ECHO_PRESETS: list[tuple[str, str]] = [
    ("none", "원음 그대로 (에코 없음)"),
    ("soft_room", "🎵 부드러운 스튜디오 리버브 (추천)"),
    ("karaoke_hall", "🎤 노래방 에코 (풍부한 울림)"),
    ("concert_hall", "🏟 콘서트홀 깊은 울림"),
]


def parse_srt_entries(srt_path: Path | str) -> list[tuple[float, float, str]]:
    """SRT 자막 파일을 [(start_sec, end_sec, text), ...] 리스트로 파싱합니다."""
    p = Path(srt_path)
    if not p.exists():
        return []
    raw = p.read_text(encoding="utf-8-sig", errors="replace")
    time_re = re.compile(
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
    )
    entries: list[tuple[float, float, str]] = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if len(lines) < 2:
            continue
        m = None
        t_idx = -1
        for i, line in enumerate(lines):
            m = time_re.search(line)
            if m:
                t_idx = i
                break
        if not m or t_idx < 0:
            continue
        st = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4).ljust(3, "0")[:3]) / 1000.0
        en = int(m.group(5)) * 3600 + int(m.group(6)) * 60 + int(m.group(7)) + int(m.group(8).ljust(3, "0")[:3]) / 1000.0
        txt = "\n".join(lines[t_idx + 1 :]).strip()
        if txt:
            entries.append((st, en, txt))
    entries.sort(key=lambda x: x[0])
    return entries


def build_vocal_fx_filter(
    echo_preset: str = "soft_room",
    vocal_volume: float = 1.15,
    vocal_offset_ms: int = 0,
) -> str:
    """녹음된 보컬 트랙에 노이즈 컷·볼륨·노래방 에코/리버브·싱크 보정 FFmpeg 필터를 생성합니다."""
    chain: list[str] = ["highpass=f=85"]
    if vocal_offset_ms > 0:
        chain.append(f"adelay={int(vocal_offset_ms)}|{int(vocal_offset_ms)}")
    elif vocal_offset_ms < 0:
        trim_s = abs(int(vocal_offset_ms)) / 1000.0
        chain.append(f"atrim=start={trim_s:.3f},asetpts=PTS-STARTPTS")

    vol = max(0.1, min(3.0, float(vocal_volume)))
    chain.append(f"volume={vol:.2f}")

    if echo_preset == "soft_room":
        chain.append("aecho=0.85:0.88:55|110:0.22|0.12")
    elif echo_preset == "karaoke_hall":
        chain.append("aecho=0.82:0.88:95|190|290:0.34|0.22|0.12")
    elif echo_preset == "concert_hall":
        chain.append("aecho=0.80:0.90:140|280|420:0.40|0.26|0.15")

    return ",".join(chain)


def mix_mr_and_vocal(
    mr_path: Path | str,
    vocal_path: Path | str,
    output_path: Path | str,
    *,
    mr_volume: float = 0.85,
    vocal_volume: float = 1.15,
    echo_preset: str = "soft_room",
    vocal_offset_ms: int = 0,
    output_format: str = "mp3",
) -> Path:
    """MR 반주와 녹음된 사용자 목소리를 에코/리버브 및 볼륨 밸런스로 합성해 최종 음원으로 저장합니다."""
    mr = Path(mr_path)
    voc = Path(vocal_path)
    if not mr.exists():
        raise FileNotFoundError(f"MR 반주 파일을 찾을 수 없습니다: {mr}")
    if not voc.exists():
        raise FileNotFoundError(f"녹음된 목소리 파일을 찾을 수 없습니다: {voc}")

    ffmpeg_bin = find_ffmpeg()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    mr_vol = max(0.1, min(2.0, float(mr_volume)))
    voc_fx = build_vocal_fx_filter(
        echo_preset=echo_preset,
        vocal_volume=vocal_volume,
        vocal_offset_ms=vocal_offset_ms,
    )
    filter_complex = (
        f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={mr_vol:.2f}[mr];"
        f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,{voc_fx}[voc];"
        "[mr][voc]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[out]"
    )

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(mr),
        "-i",
        str(voc),
        "-filter_complex",
        filter_complex,
        "-map",
        "[out]",
    ]
    if output_format == "wav":
        cmd.extend(["-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(out)])
    else:
        cmd.extend(["-c:a", "libmp3lame", "-b:a", "320k", "-ar", "44100", "-ac", "2", str(out)])

    _run_ffmpeg(cmd)
    return out
