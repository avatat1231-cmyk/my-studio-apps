"""방법 2: F5-TTS 제로샷 음성 복제 — 원본 파일의 말투·강약·리듬·숨소리까지 직접 모사."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable, Sequence

import librosa
import numpy as np
import soundfile as sf

from apps.voice_changer.media import extract_audio_to_wav

_F5_CACHE: dict[str, object] = {}


def _pick_safe_f5_device() -> str:
    """RTX 5060 Ti(sm_120)와 cu124 PyTorch 충돌을 피하기 위해 호환되는 장치를 자동 선택합니다."""
    import torch

    if not torch.cuda.is_available():
        return "cpu"
    try:
        major, _minor = torch.cuda.get_device_capability(0)
        arch_list = getattr(torch.cuda, "get_arch_list", lambda: [])()
        if major >= 12 and not any("120" in str(a) for a in arch_list):
            return "cpu"
        # 실제 작은 연산으로 커널 실행 가능 여부 확인
        _ = (torch.ones(4, device="cuda") + 1).sum().item()
        return "cuda"
    except Exception:
        return "cpu"


def _load_f5_model(
    *,
    ckpt_file: str = "",
    vocab_file: str = "",
    status_cb: Callable[[str], None] | None = None,
):
    device = _pick_safe_f5_device()
    key = f"{ckpt_file}|{vocab_file}|{device}"
    if key in _F5_CACHE:
        return _F5_CACHE[key]

    if status_cb:
        dev_label = "GPU" if device == "cuda" else "CPU 호환 모드"
        status_cb(f"제로샷 음성 복제 모델(F5-TTS · {dev_label}) 로드 중... (최초 1회 다운로드)")
    from f5_tts.api import F5TTS

    kwargs: dict = {"device": device}
    if ckpt_file and Path(ckpt_file).exists():
        kwargs["ckpt_file"] = ckpt_file
    if vocab_file and Path(vocab_file).exists():
        kwargs["vocab_file"] = vocab_file

    tts = F5TTS(**kwargs)
    _F5_CACHE[key] = tts
    return tts


def _prepare_ref_clip_and_text(
    ref_audio_path: Path | str,
    work_dir: Path,
    *,
    ref_text: str = "",
    whisper_model: str = "small",
    status_cb: Callable[[str], None] | None = None,
) -> tuple[Path, str]:
    """레퍼런스 음성을 4~11초의 깨끗한 24kHz WAV로 다듬고, 대사 텍스트를 Whisper로 자동 인식합니다."""
    src = Path(ref_audio_path)
    if not src.exists():
        raise FileNotFoundError(f"내 목소리 원본 레퍼런스 파일을 찾을 수 없습니다: {src}")

    ref_wav = work_dir / "f5_ref_24k.wav"
    extract_audio_to_wav(src, ref_wav, sample_rate=24000, duration_sec=11.0, normalize=True)

    y, sr = sf.read(str(ref_wav), dtype="float32")
    if y.ndim > 1:
        y = np.mean(y, axis=1)
    y_trim, _ = librosa.effects.trim(y, top_db=32)
    if y_trim.size >= int(1.5 * sr):
        # 최대 10초로 제한해 F5-TTS 컨텍스트 안정화
        y_trim = y_trim[: int(10.0 * sr)]
        sf.write(str(ref_wav), y_trim, sr, subtype="PCM_16")

    txt = ref_text.strip()
    if not txt:
        if status_cb:
            status_cb("원본 목소리 레퍼런스 대사 자동 인식 중 (Whisper)...")
        from apps.voice_changer.auto_dub import _load_whisper_model

        w_model = _load_whisper_model(whisper_model)
        y16 = librosa.resample(y_trim, orig_sr=sr, target_sr=16000)
        seg_iter, _ = w_model.transcribe(y16.astype(np.float32), language="ko", vad_filter=True, beam_size=5)
        txt = " ".join((s.text or "").strip() for s in seg_iter if (s.text or "").strip()).strip()
        if not txt:
            txt = "안녕하세요."
    return ref_wav, txt


def build_synced_zero_shot_track(
    segments,
    output_wav: Path | str,
    *,
    ref_audio_path: Path | str,
    total_duration_sec: float,
    ref_text: str = "",
    whisper_model: str = "small",
    speaking_speed: float = 1.0,
    ckpt_file: str = "",
    vocab_file: str = "",
    sample_rate: int = 48000,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """문장별 타임스탬프에 맞춰 F5-TTS 제로샷 복제로 사용자 원본의 말투·강약·리듬을 그대로 모사한 트랙을 생성합니다."""
    from apps.voice_changer.auto_dub import _time_stretch_wav_ffmpeg, place_clips_on_timeline

    if not segments:
        raise ValueError("합성할 문장 구간이 비어 있습니다.")

    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    n_segs = len(segments)
    placed_clips: list[tuple[float, np.ndarray]] = []

    with tempfile.TemporaryDirectory(prefix="f5_clone_") as td:
        work = Path(td)
        ref_wav, resolved_ref_text = _prepare_ref_clip_and_text(
            ref_audio_path,
            work,
            ref_text=ref_text,
            whisper_model=whisper_model,
            status_cb=status_cb,
        )
        tts = _load_f5_model(ckpt_file=ckpt_file, vocab_file=vocab_file, status_cb=status_cb)

        spd = max(0.82, min(1.25, float(speaking_speed)))
        for idx, seg in enumerate(segments):
            if status_cb:
                status_cb(f"제로샷 말투·강약 직접 복제 중 ({idx + 1}/{n_segs} 문장)...")
            raw_seg_wav = work / f"f5_seg_{idx:04d}.wav"
            tts.infer(
                ref_file=str(ref_wav),
                ref_text=resolved_ref_text,
                gen_text=seg.text.strip(),
                speed=spd,
                file_wave=str(raw_seg_wav),
            )
            if not raw_seg_wav.exists() or raw_seg_wav.stat().st_size == 0:
                continue

            wav_48 = extract_audio_to_wav(raw_seg_wav, work / f"f5_48k_{idx:04d}.wav", sample_rate=sample_rate, normalize=False)
            y, _ = sf.read(str(wav_48), dtype="float32")
            if y.ndim > 1:
                y = np.mean(y, axis=1)
            y_trim, _ = librosa.effects.trim(y, top_db=34)
            if y_trim.size < int(0.05 * sample_rate):
                y_trim = y

            clip_dur = len(y_trim) / float(sample_rate)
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
                progress_cb(int(100 * ((idx + 1) / n_segs)), 100)

    total_samples = int(round(max(total_duration_sec, segments[-1].end + 0.5) * sample_rate))
    timeline = place_clips_on_timeline(placed_clips, total_samples=total_samples, sample_rate=sample_rate)
    sf.write(str(out), timeline, sample_rate, subtype="PCM_16")
    return out
