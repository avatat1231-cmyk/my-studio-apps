"""원본 MP4 → 자동 문장 인식(Whisper, 타임스탬프 싱크 유지) → 차분한 남성 말투(Edge-TTS) → 48kHz RVC 내 목소리."""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import librosa
import numpy as np
import soundfile as sf

from apps.voice_changer.media import (
    NO_WINDOW,
    VIDEO_EXTENSIONS,
    apply_studio_postprocess,
    extract_audio_to_wav,
    get_audio_duration_sec,
    mux_audio_with_video,
)
from apps.voice_changer.prosody import (
    VoiceProsodyProfile,
    analyze_voice_prosody,
    apply_prosody_dynamics_to_clip,
)
from apps.voice_changer.rvc_bridge import (
    RVC_DATASETS_DIR,
    estimate_model_target_f0_hz,
    infer_rvc_audio,
    sanitize_model_name,
)
from apps.voice_changer.vc_engine import estimate_median_f0_hz

DUB_STYLE_MODES: list[tuple[str, str]] = [
    ("prosody_rvc", "🎯 방법 1: 내 목소리 습관(강약·리듬·속도) + 48kHz RVC (추천)"),
    ("f5_clone", "🧬 방법 2: 제로샷 말투·억양 직접 복제 (F5-TTS)"),
    ("edge_rvc", "🤖 기존 방식: 표준 성우(Edge-TTS) + 48kHz RVC"),
]


def resolve_user_voice_reference(
    pth_path: Path | str | None = None,
    ref_voice_path: Path | str | None = None,
) -> Path | None:
    """선생님의 실제 목소리 원본 파일 또는 학습 데이터셋 폴더를 탐색합니다."""
    if ref_voice_path and str(ref_voice_path).strip():
        p = Path(str(ref_voice_path).strip())
        if p.exists():
            return p
    if pth_path:
        p_obj = Path(pth_path)
        cand_names = [p_obj.parent.name, sanitize_model_name(p_obj.stem), "my_voice"]
    else:
        cand_names = ["my_voice"]
    for nm in cand_names:
        ds_dir = RVC_DATASETS_DIR / nm
        if ds_dir.exists() and any(ds_dir.glob("*.wav")):
            return ds_dir
    if RVC_DATASETS_DIR.exists():
        for sub in sorted(RVC_DATASETS_DIR.iterdir()):
            if sub.is_dir() and any(sub.glob("*.wav")):
                return sub
    return None

_WHISPER_CACHE: dict[str, object] = {}

_SEG_LINE_RE = re.compile(
    r"^\s*\[(\d{1,2}):(\d{2}(?:\.\d+)?)\s*[-~]\s*(\d{1,2}):(\d{2}(?:\.\d+)?)\]\s*(.+?)\s*$"
)


@dataclass
class DubSegment:
    """타임스탬프가 포함된 단일 발화 문장 구간."""

    start: float
    end: float
    text: str


def _fmt_mmss(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:05.2f}"


def format_segments_for_editor(segments: Sequence[DubSegment]) -> str:
    """문장 구간 리스트를 사용자가 오타를 쉽게 수정할 수 있는 타임스탬프 텍스트로 변환합니다."""
    lines = []
    for seg in segments:
        txt = seg.text.strip()
        if not txt:
            continue
        lines.append(f"[{_fmt_mmss(seg.start)} - {_fmt_mmss(seg.end)}] {txt}")
    return "\n".join(lines)


def parse_segments_from_editor(raw_text: str) -> list[DubSegment]:
    """편집기 텍스트([MM:SS.ss - MM:SS.ss] 문장)를 DubSegment 리스트로 파싱합니다."""
    segments: list[DubSegment] = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = _SEG_LINE_RE.match(line)
        if not m:
            continue
        st = int(m.group(1)) * 60.0 + float(m.group(2))
        ed = int(m.group(3)) * 60.0 + float(m.group(4))
        txt = m.group(5).strip()
        if txt and ed > st:
            segments.append(DubSegment(start=st, end=ed, text=txt))
    return segments


def _load_whisper_model(model_size: str = "small"):
    if model_size in _WHISPER_CACHE:
        return _WHISPER_CACHE[model_size]
    from faster_whisper import WhisperModel

    # CPU int8은 한국어 강의 받아쓰기 속도가 매우 빠르고 CUDA 라이브러리 충돌이 전혀 없음
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    _WHISPER_CACHE[model_size] = model
    return model


def transcribe_media_segments(
    media_path: Path | str,
    *,
    model_size: str = "small",
    language: str = "ko",
    preview_sec: float | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> list[DubSegment]:
    """MP4/오디오에서 문장별 한국어 대사와 정확한 시작·종료 시각을 자동 추출합니다."""
    src = Path(media_path)
    if not src.exists():
        raise FileNotFoundError(f"원본 파일을 찾을 수 없습니다: {src}")

    with tempfile.TemporaryDirectory(prefix="whisper_stt_") as td:
        wav_path = Path(td) / "stt_16k.wav"
        if status_cb:
            status_cb("원본 영상에서 음성을 추출해 자동 받아쓰기를 준비하는 중...")
        if progress_cb:
            progress_cb(10, 100)
        extract_audio_to_wav(src, wav_path, sample_rate=16000, duration_sec=preview_sec, normalize=True)
        total_dur = max(1.0, get_audio_duration_sec(wav_path))

        if status_cb:
            status_cb(f"한국어 음성 인식 모델(Whisper-{model_size}) 로드 중... (최초 1회 다운로드)")
        if progress_cb:
            progress_cb(25, 100)
        model = _load_whisper_model(model_size)

        if status_cb:
            status_cb("원본 대사와 문장별 싱크 타임스탬프를 추출하는 중...")
        audio_np, _ = sf.read(str(wav_path), dtype="float32")
        if audio_np.ndim > 1:
            audio_np = np.mean(audio_np, axis=1).astype(np.float32)
        seg_iter, _info = model.transcribe(
            audio_np,
            language=language,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 300},
            beam_size=5,
        )
        results: list[DubSegment] = []
        for s in seg_iter:
            txt = (s.text or "").strip()
            if not txt:
                continue
            results.append(DubSegment(start=float(s.start), end=float(s.end), text=txt))
            if progress_cb:
                pct = 25 + int(70 * min(1.0, float(s.end) / total_dur))
                progress_cb(pct, 100)

    if progress_cb:
        progress_cb(100, 100)
    if not results:
        raise RuntimeError("원본 영상에서 인식된 음성 문장이 없습니다.")
    return results


def _time_stretch_wav_ffmpeg(input_wav: Path, output_wav: Path, speed_ratio: float, sample_rate: int = 48000) -> Path:
    """ffmpeg atempo 필터로 피치 변화 없이 자연스럽게 말하기 속도만 미세 조정합니다."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        shutil.copy2(input_wav, output_wav)
        return output_wav

    ratio = max(0.85, min(1.32, float(speed_ratio)))
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(input_wav),
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-af",
        f"atempo={ratio:.4f}",
        "-c:a",
        "pcm_s16le",
        str(output_wav),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0 or not output_wav.exists():
        shutil.copy2(input_wav, output_wav)
    return output_wav


def place_clips_on_timeline(
    clips: Sequence[tuple[float, np.ndarray]],
    total_samples: int,
    sample_rate: int = 48000,
) -> np.ndarray:
    """(시작 초, 오디오 배열) 리스트를 클릭/끊김 없이 타임라인 캔버스에 배치합니다."""
    if not clips:
        return np.zeros(max(1, total_samples), dtype=np.float32)

    needed = max(total_samples, max(int(st * sample_rate) + len(arr) for st, arr in clips))
    canvas = np.zeros(max(1, needed), dtype=np.float32)
    fade_len = max(1, int(0.012 * sample_rate))  # 12ms 부드러운 페이드

    for st_sec, arr in clips:
        if arr.size == 0:
            continue
        seg = arr.astype(np.float32).copy()
        fl = min(fade_len, len(seg) // 4)
        if fl > 1:
            seg[:fl] *= np.linspace(0.0, 1.0, fl, dtype=np.float32)
            seg[-fl:] *= np.linspace(1.0, 0.0, fl, dtype=np.float32)
        pos = max(0, int(round(st_sec * sample_rate)))
        end = min(len(canvas), pos + len(seg))
        canvas[pos:end] += seg[: end - pos]

    peak = float(np.max(np.abs(canvas))) if canvas.size else 1.0
    if peak > 0.95:
        canvas = canvas * (0.95 / peak)
    return canvas


def build_smooth_flow_timeline(
    clips: Sequence[np.ndarray],
    *,
    total_duration_sec: float,
    sample_rate: int = 48000,
    breath_gap_sec: float = 0.20,
    min_speed: float = 0.84,
    max_speed: float = 1.24,
) -> np.ndarray:
    """문장 사이의 어색한 긴 공백을 제거하고, 자연스러운 호흡(0.20초)으로 물 흐르듯 이어 붙인 뒤
    원본 영상 길이에 맞춰 전체 속도를 미세 조정합니다.
    """
    valid = [c.astype(np.float32) for c in clips if c.size > 0]
    if not valid:
        return np.zeros(max(1, int(round(total_duration_sec * sample_rate))), dtype=np.float32)

    gap_samples = max(0, int(round(breath_gap_sec * sample_rate)))
    fade_len = max(1, int(0.012 * sample_rate))
    parts: list[np.ndarray] = []
    for idx, seg in enumerate(valid):
        s = seg.copy()
        fl = min(fade_len, len(s) // 4)
        if fl > 1:
            s[:fl] *= np.linspace(0.0, 1.0, fl, dtype=np.float32)
            s[-fl:] *= np.linspace(1.0, 0.0, fl, dtype=np.float32)
        parts.append(s)
        if idx + 1 < len(valid) and gap_samples > 0:
            parts.append(np.zeros(gap_samples, dtype=np.float32))

    merged = np.concatenate(parts)
    merged_dur = len(merged) / float(sample_rate)
    target_dur = max(0.5, float(total_duration_sec) - 0.15)

    # 전체 길이가 원본 영상과 차이가 나면 자연스러운 범위 내에서 전체 템포를 미세 맞춤
    if merged_dur > 0.5 and abs(merged_dur - target_dur) / target_dur > 0.04:
        ratio = float(np.clip(merged_dur / target_dur, min_speed, max_speed))
        if abs(ratio - 1.0) >= 0.03:
            with tempfile.TemporaryDirectory(prefix="smooth_fit_") as td:
                src_p = Path(td) / "merged.wav"
                dst_p = Path(td) / "fitted.wav"
                sf.write(str(src_p), merged, sample_rate, subtype="PCM_16")
                _time_stretch_wav_ffmpeg(src_p, dst_p, ratio, sample_rate=sample_rate)
                if dst_p.exists():
                    fitted, _ = sf.read(str(dst_p), dtype="float32")
                    if fitted.ndim > 1:
                        fitted = np.mean(fitted, axis=1)
                    merged = fitted.astype(np.float32)

    total_samples = max(len(merged), int(round(total_duration_sec * sample_rate)))
    canvas = np.zeros(total_samples, dtype=np.float32)
    # 앞쪽에 0.10초 여유를 두고 자연스럽게 시작
    lead = min(int(0.10 * sample_rate), max(0, total_samples - len(merged)))
    end = min(total_samples, lead + len(merged))
    canvas[lead:end] = merged[: end - lead]
    peak = float(np.max(np.abs(canvas))) if canvas.size else 1.0
    if peak > 0.95:
        canvas = canvas * (0.95 / peak)
    return canvas


def build_synced_male_tts_track(
    segments: Sequence[DubSegment],
    output_wav: Path | str,
    *,
    total_duration_sec: float,
    voice: str = "ko-KR-InJoonNeural",
    base_rate: str = "+0%",
    prosody_profile: VoiceProsodyProfile | None = None,
    smooth_flow: bool = False,
    sample_rate: int = 48000,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """원본 문장 시작 시각(자막·화면 싱크)에 맞춰 남성 성우 트랙을 생성합니다.
    각 문장이 원본보다 너무 일찍 끝나 정적이 생기지 않도록 슬롯 길이에 맞춰 말속도를 양방향(0.84x~1.30x)으로 자연스럽게 보정합니다.
    """
    import edge_tts

    if not segments:
        raise ValueError("합성할 문장 구간이 비어 있습니다.")

    eff_rate = base_rate

    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    n_segs = len(segments)
    placed_clips: list[tuple[float, np.ndarray]] = []

    with tempfile.TemporaryDirectory(prefix="synced_tts_") as td:
        work = Path(td)

        async def _synth_all() -> list[Path]:
            paths: list[Path] = []
            for idx, seg in enumerate(segments):
                mp3_path = work / f"seg_{idx:04d}.mp3"
                txt = re.sub(r"[\x00-\x1f\x7f]+", " ", seg.text).strip()
                if not txt or not re.search(r"[0-9A-Za-z가-힣]", txt):
                    paths.append(mp3_path)
                    continue
                if status_cb:
                    tag = "내 목소리 습관 반영 음성" if prosody_profile else "차분한 남성 말투 음성"
                    status_cb(f"{tag} 생성 중 ({idx + 1}/{n_segs} 문장)...")

                saved_ok = False
                last_exc: Exception | None = None
                attempts = [
                    (voice, eff_rate, 0.0),
                    (voice, eff_rate, 0.6),
                    ("ko-KR-InJoonNeural", "+0%", 1.2),
                ]
                for v_try, r_try, delay_s in attempts:
                    if delay_s > 0:
                        await asyncio.sleep(delay_s)
                    try:
                        comm = edge_tts.Communicate(txt, voice=v_try, rate=r_try)
                        await comm.save(str(mp3_path))
                        if mp3_path.exists() and mp3_path.stat().st_size > 0:
                            saved_ok = True
                            break
                    except Exception as exc:
                        last_exc = exc
                        continue

                if not saved_ok and last_exc is not None:
                    # 1문장 일시 오류로 전체 강의 합성이 멈추지 않도록 무음 처리 대신 로그 후 계속 진행
                    if status_cb:
                        status_cb(f"경고: {idx + 1}번 문장 음성 수신 건너뜀 ({last_exc})")
                paths.append(mp3_path)
                if progress_cb:
                    progress_cb(int(40 * ((idx + 1) / n_segs)), 100)
                await asyncio.sleep(0.08)
            return paths

        mp3_paths = asyncio.run(_synth_all())

        for idx, (seg, mp3_path) in enumerate(zip(segments, mp3_paths)):
            if not mp3_path.exists() or mp3_path.stat().st_size == 0:
                continue
            wav_raw = extract_audio_to_wav(mp3_path, work / f"seg_{idx:04d}.wav", sample_rate=sample_rate, normalize=False)
            y, _ = sf.read(str(wav_raw), dtype="float32")
            if y.ndim > 1:
                y = np.mean(y, axis=1)
            # 앞뒤 무음만 깔끔히 제거해 시작 타이밍 정확도 확보
            y_trim, _ = librosa.effects.trim(y, top_db=34)
            if y_trim.size < int(0.05 * sample_rate):
                y_trim = y

            if prosody_profile is not None:
                y_trim = apply_prosody_dynamics_to_clip(y_trim, sample_rate, prosody_profile)

            if not smooth_flow:
                clip_dur = len(y_trim) / float(sample_rate)
                # 원본 시작점(seg.start)과 끝점(seg.end)을 엄격히 유지 (다음 문장 시작 직전 0.06초 여유)
                if idx + 1 < n_segs:
                    max_slot = max(0.4, segments[idx + 1].start - seg.start - 0.06)
                else:
                    max_slot = max(seg.end - seg.start + 0.45, total_duration_sec - seg.start)

                if clip_dur > max_slot and max_slot > 0.3:
                    needed_speed = min(1.30, clip_dur / max_slot)
                    trim_path = work / f"trim_{idx:04d}.wav"
                    sf.write(str(trim_path), y_trim, sample_rate, subtype="PCM_16")
                    stretched_path = _time_stretch_wav_ffmpeg(
                        trim_path,
                        work / f"fit_{idx:04d}.wav",
                        needed_speed,
                        sample_rate=sample_rate,
                    )
                    y_trim, _ = sf.read(str(stretched_path), dtype="float32")
                    if y_trim.ndim > 1:
                        y_trim = np.mean(y_trim, axis=1)

            placed_clips.append((seg.start, y_trim))
            if progress_cb:
                progress_cb(40 + int(60 * ((idx + 1) / n_segs)), 100)

    if smooth_flow:
        timeline = build_smooth_flow_timeline(
            [arr for _st, arr in placed_clips],
            total_duration_sec=total_duration_sec,
            sample_rate=sample_rate,
        )
    else:
        total_samples = int(round(max(total_duration_sec, segments[-1].end + 0.5) * sample_rate))
        timeline = place_clips_on_timeline(placed_clips, total_samples=total_samples, sample_rate=sample_rate)
    sf.write(str(out), timeline, sample_rate, subtype="PCM_16")
    return out


def auto_dub_media_to_my_voice(
    source_media: Path | str,
    pth_path: Path | str,
    index_path: Path | str | None,
    output_path: Path | str,
    *,
    segments: Sequence[DubSegment] | None = None,
    dub_style_mode: str = "prosody_rvc",  # prosody_rvc | f5_clone | edge_rvc
    ref_voice_path: Path | str | None = None,
    smooth_flow: bool = False,
    whisper_model: str = "small",
    narrator_voice: str = "ko-KR-InJoonNeural",
    base_rate: str = "+0%",
    pitch_mode: str = "auto",  # "auto" | integer string ("0", "2", "3", "4", "-2")
    index_rate: float = 0.85,
    protect: float = 0.33,
    formant_timbre: float = 1.0,
    studio_eq: bool = True,
    preview_sec: float | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """원본 MP4 → (문장 인식) → [방법 1: 내 목소리 습관+RVC / 방법 2: F5-TTS 제로샷 복제 / 기존 Edge-TTS+RVC] → MP4 재합성."""
    src = Path(source_media)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    is_video = src.suffix.lower() in VIDEO_EXTENSIONS

    with tempfile.TemporaryDirectory(prefix="auto_dub_rvc_") as td:
        work = Path(td)

        # 원본 길이 측정
        ref_wav = extract_audio_to_wav(src, work / "dur_probe.wav", sample_rate=16000, duration_sec=preview_sec, normalize=False)
        total_dur = get_audio_duration_sec(ref_wav)

        # 1) 문장 타임스탬프 확보 (직접 검수한 대본이 있으면 그대로 사용, 없으면 Whisper 자동 추출)
        if segments:
            dub_segs = [
                s for s in segments if preview_sec is None or s.start < preview_sec
            ]
            if not dub_segs:
                raise ValueError("지정된 구간에 해당하는 문장 대본이 없습니다.")
            if progress_cb:
                progress_cb(22, 100)
        else:
            dub_segs = transcribe_media_segments(
                src,
                model_size=whisper_model,
                preview_sec=preview_sec,
                status_cb=status_cb,
                progress_cb=(lambda c, t: progress_cb(int(25 * c / max(1, t)), 100)) if progress_cb else None,
            )

        # 내 목소리 원본 습관 분석 (방법 1 · 방법 2 공용)
        prosody_profile: VoiceProsodyProfile | None = None
        if dub_style_mode in ("prosody_rvc", "f5_clone"):
            ref_src = resolve_user_voice_reference(pth_path, ref_voice_path)
            if ref_src is not None:
                if status_cb:
                    status_cb(f"내 목소리 원본({ref_src.name})에서 강약·리듬·말속도 습관을 분석하는 중...")
                prosody_profile = analyze_voice_prosody(ref_src)
                if log_cb:
                    log_cb(
                        f"[습관 프로파일] 속도={prosody_profile.speaking_rate_ratio:.2f}x, "
                        f"강약대비={prosody_profile.dynamic_contrast:.2f}, "
                        f"기준F0={prosody_profile.median_f0_hz:.1f}Hz"
                    )

        # 2) 선택한 방식에 따라 음성 트랙 생성
        if dub_style_mode == "f5_clone":
            if not prosody_profile or not prosody_profile.best_ref_wav:
                raise ValueError("방법 2(제로샷 복제)를 사용하려면 내 목소리 원본 음성 파일(또는 학습 샘플)이 필요합니다.")
            from apps.voice_changer.zero_shot_tts import build_synced_zero_shot_track

            cloned_track = build_synced_zero_shot_track(
                dub_segs,
                work / "f5_cloned_48k.wav",
                ref_audio_path=prosody_profile.best_ref_wav,
                total_duration_sec=total_dur,
                whisper_model=whisper_model,
                speaking_speed=prosody_profile.speaking_rate_ratio,
                sample_rate=48000,
                status_cb=status_cb,
                progress_cb=(lambda c, t: progress_cb(25 + int(55 * c / max(1, t)), 100)) if progress_cb else None,
            )
            rvc_wav = cloned_track
        else:
            male_track = build_synced_male_tts_track(
                dub_segs,
                work / "synced_male_48k.wav",
                total_duration_sec=total_dur,
                voice=narrator_voice,
                base_rate=base_rate,
                prosody_profile=prosody_profile if dub_style_mode == "prosody_rvc" else None,
                smooth_flow=smooth_flow,
                sample_rate=48000,
                status_cb=status_cb,
                progress_cb=(lambda c, t: progress_cb(25 + int(30 * c / max(1, t)), 100)) if progress_cb else None,
            )

            # 3) 피치 결정 (남성 성우 F0 → 선생님 모델 실제 평균 F0에 자동 정렬)
            if pitch_mode == "auto":
                try:
                    target_f0 = estimate_model_target_f0_hz(pth_path)
                    tts_f0 = estimate_median_f0_hz(male_track)
                    pitch_shift = int(round(12.0 * np.log2(max(75.0, target_f0) / max(75.0, tts_f0))))
                    pitch_shift = max(-8, min(8, pitch_shift))
                except Exception:
                    pitch_shift = 2
            else:
                try:
                    pitch_shift = int(pitch_mode)
                except ValueError:
                    pitch_shift = 0

            if progress_cb:
                progress_cb(58, 100)
            rvc_wav = infer_rvc_audio(
                male_track,
                work / "rvc_48k.wav",
                pth_path,
                index_path,
                pitch=pitch_shift,
                index_rate=index_rate,
                protect=protect,
                formant_timbre=formant_timbre,
                status_cb=status_cb,
                log_cb=log_cb,
            )

        if progress_cb:
            progress_cb(85, 100)
        final_wav = rvc_wav
        if studio_eq:
            if status_cb:
                status_cb("방송용 스튜디오 EQ 및 유튜브 표준 음량(-14 LUFS) 적용 중...")
            final_wav = apply_studio_postprocess(rvc_wav, work / "studio_48k.wav", sample_rate=48000)

        if progress_cb:
            progress_cb(93, 100)
        if is_video and out.suffix.lower() in VIDEO_EXTENSIONS:
            if status_cb:
                status_cb("원본 화질 그대로 차분한 남성 말투 48kHz 내 목소리를 MP4에 합성하는 중...")
            mux_audio_with_video(src, final_wav, out, duration_sec=preview_sec)
        else:
            if out.suffix.lower() != ".wav":
                out = out.with_suffix(".wav")
            shutil.copy2(final_wav, out)

    if progress_cb:
        progress_cb(100, 100)
    return out
