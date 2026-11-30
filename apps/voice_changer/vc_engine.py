"""제로샷 AI 음성 변환(kNN-VC: WavLM + HiFi-GAN) 및 고속 피치/포먼트 보정 엔진."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Callable, Literal, Sequence

import librosa
import numpy as np
import soundfile as sf
import torch

from apps.voice_changer.media import (
    VIDEO_EXTENSIONS,
    apply_studio_postprocess,
    extract_audio_to_wav,
    mux_audio_with_video,
)

EngineMode = Literal["knn_vc", "fast_pitch"]

PROFILE_CACHE_PATH = Path(__file__).resolve().parent / "voice_profile_cache.pt"

_KNN_VC_MODEL = None
_KNN_VC_DEVICE = None


def compute_ref_signature(ref_files: Sequence[Path | str]) -> str:
    """참조 목소리 파일 목록(경로·크기·수정시각)에 대한 고유 해시를 계산합니다."""
    entries = []
    for p_raw in ref_files:
        p = Path(p_raw).resolve()
        if not p.exists():
            continue
        st = p.stat()
        entries.append([str(p), st.st_size, st.st_mtime_ns])
    payload = json.dumps(entries, ensure_ascii=False, sort_keys=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_cached_matching_set(
    ref_files: Sequence[Path | str],
    *,
    device: str = "cpu",
    cache_path: Path | None = None,
) -> torch.Tensor | None:
    """샘플 변경이 없다면 디스크에 캐시된 matching_set 텐서를 즉시 불러옵니다."""
    target = cache_path or PROFILE_CACHE_PATH
    if not target.exists():
        return None
    expected_sig = compute_ref_signature(ref_files)
    if not expected_sig:
        return None
    try:
        data = torch.load(str(target), map_location=device, weights_only=True)
        if isinstance(data, dict) and data.get("signature") == expected_sig:
            tensor = data.get("matching_set")
            if isinstance(tensor, torch.Tensor) and tensor.numel() > 0:
                return tensor.to(device)
    except Exception:
        return None
    return None


def save_cached_matching_set(
    ref_files: Sequence[Path | str],
    matching_set: torch.Tensor,
    *,
    cache_path: Path | None = None,
) -> Path:
    """추출된 내 목소리 matching_set 텐서를 디스크 캐시(.pt)로 저장합니다."""
    target = cache_path or PROFILE_CACHE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    sig = compute_ref_signature(ref_files)
    torch.save(
        {
            "signature": sig,
            "matching_set": matching_set.detach().cpu(),
            "ref_count": len(ref_files),
        },
        str(target),
    )
    return target


def has_valid_voice_cache(
    ref_files: Sequence[Path | str],
    *,
    cache_path: Path | None = None,
) -> bool:
    """현재 등록된 샘플 목록에 일치하는 유효한 캐시가 있는지 확인합니다."""
    if not ref_files:
        return False
    return load_cached_matching_set(ref_files, device="cpu", cache_path=cache_path) is not None


def rebuild_voice_profile_cache(
    reference_files: Sequence[Path | str],
    *,
    cache_path: Path | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """등록된 내 목소리 샘플에서 특징(matching_set)을 추출해 캐시 파일로 저장합니다."""
    refs = [Path(p) for p in reference_files if Path(p).exists()]
    if not refs:
        raise ValueError("내 목소리 샘플 파일을 1개 이상 추가해 주세요.")

    device = select_compute_device(prefer_gpu=True)
    if status_cb:
        status_cb(f"AI 모델({device.upper()}) 로드 중...")
    if progress_cb:
        progress_cb(15, 100)
    knn_vc = _load_knn_vc(device)

    with tempfile.TemporaryDirectory(prefix="voice_cache_build_") as td:
        work = Path(td)
        clean_refs: list[Path] = []
        for i, rp in enumerate(refs):
            if status_cb:
                status_cb(f"내 목소리 샘플 정리 중 ({i + 1}/{len(refs)})...")
            clean_refs.append(
                extract_audio_to_wav(
                    rp,
                    work / f"ref_{i:02d}.wav",
                    sample_rate=16000,
                    duration_sec=180.0,
                    normalize=True,
                )
            )
            if progress_cb:
                progress_cb(20 + int(30 * ((i + 1) / len(refs))), 100)

        if status_cb:
            status_cb(f"내 목소리 특징 추출 및 캐시 저장 중 ({len(clean_refs)}개 샘플)...")
        matching_set = knn_vc.get_matching_set([str(p) for p in clean_refs])
        out = save_cached_matching_set(refs, matching_set, cache_path=cache_path)

    if progress_cb:
        progress_cb(100, 100)
    return out


def select_compute_device(prefer_gpu: bool = True) -> str:
    """현재 PyTorch 빌드가 실제로 실행 가능한 연산 장치(cuda / cpu)를 안전하게 선택합니다."""
    if prefer_gpu and torch.cuda.is_available():
        try:
            probe = torch.zeros(4, device="cuda")
            _ = float((probe + 1.0).sum().item())
            return "cuda"
        except Exception:
            # 예: RTX 5060 Ti(sm_120)에 cu124 빌드가 설치된 경우 안전하게 CPU 폴백
            return "cpu"
    return "cpu"


def _load_knn_vc(device: str):
    global _KNN_VC_MODEL, _KNN_VC_DEVICE
    if _KNN_VC_MODEL is not None and _KNN_VC_DEVICE == device:
        return _KNN_VC_MODEL
    import os
    import sys

    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    model = torch.hub.load(
        "bshall/knn-vc",
        "knn_vc",
        prematched=True,
        trust_repo=True,
        pretrained=True,
        device=device,
    )
    _KNN_VC_MODEL = model
    _KNN_VC_DEVICE = device
    return model


def _crossfade_concat(chunks: list[np.ndarray], overlap_samples: int) -> np.ndarray:
    if not chunks:
        return np.zeros(1, dtype=np.float32)
    if len(chunks) == 1 or overlap_samples <= 0:
        return np.concatenate(chunks).astype(np.float32)

    out = chunks[0].astype(np.float32)
    for nxt in chunks[1:]:
        nxt = nxt.astype(np.float32)
        ov = min(overlap_samples, len(out), len(nxt))
        if ov <= 0:
            out = np.concatenate([out, nxt])
            continue
        fade_out = np.linspace(1.0, 0.0, ov, dtype=np.float32)
        fade_in = np.linspace(0.0, 1.0, ov, dtype=np.float32)
        blended = out[-ov:] * fade_out + nxt[:ov] * fade_in
        out = np.concatenate([out[:-ov], blended, nxt[ov:]])
    return out


def build_speech_envelope_mask(
    y: np.ndarray,
    sr: int = 16000,
    *,
    floor_gain: float = 0.04,
) -> np.ndarray:
    """원본 음성에서 실제 발화 구간과 들숨(숨소리)·무음 구간을 구분하는 부드러운 게인 마스크를 생성합니다."""
    if y.size == 0:
        return np.ones(0, dtype=np.float32)

    hop = max(80, sr // 100)  # 10ms 프레임
    frame_len = hop * 3
    rms = librosa.feature.rms(y=y, frame_length=frame_len, hop_length=hop, center=True)[0]
    zcr = librosa.feature.zero_crossing_rate(y=y, frame_length=frame_len, hop_length=hop, center=True)[0]

    speech_ref = float(np.percentile(rms, 90)) + 1e-6
    # 발화 기준 에너지(-24dB) 및 들숨 특성(낮은 에너지 + 높은 고주파 공기 노이즈 ZCR)
    energy_thresh = speech_ref * 0.065
    breath_energy_cap = speech_ref * 0.19

    is_speech = rms >= energy_thresh
    is_breath = (rms < breath_energy_cap) & (zcr > 0.22)
    active = is_speech & (~is_breath)

    # 어두/어미 자음이 잘리지 않도록 앞 40ms(4프레임), 뒤 80ms(8프레임) 패딩
    n_frames = len(active)
    dilated = active.copy()
    for i in range(n_frames):
        if active[i]:
            lo = max(0, i - 4)
            hi = min(n_frames, i + 9)
            dilated[lo:hi] = True

    frame_gain = np.where(dilated, 1.0, floor_gain).astype(np.float32)
    # 50ms 이동 평균으로 클릭/끊김 없는 부드러운 페이드
    win = 5
    kernel = np.ones(win, dtype=np.float32) / win
    smooth_frames = np.convolve(np.pad(frame_gain, (win // 2, win // 2), mode="edge"), kernel, mode="valid")

    frame_positions = np.linspace(0, len(y) - 1, num=len(smooth_frames), dtype=np.float32)
    sample_positions = np.arange(len(y), dtype=np.float32)
    mask = np.interp(sample_positions, frame_positions, smooth_frames).astype(np.float32)
    return np.clip(mask, floor_gain, 1.0)


def _compute_auto_pre_pitch(source_wav: Path, ref_wavs: Sequence[Path]) -> float:
    """원본이 여성 고음 톤이고 참조가 남성 톤일 때 강조 구간 갈라짐을 줄이는 사전 피치 보정(반음)을 계산합니다."""
    try:
        src_f0 = estimate_median_f0_hz(source_wav)
        ref_f0 = estimate_median_f0_hz(ref_wavs[0]) if ref_wavs else 125.0
    except Exception:
        return 0.0
    if src_f0 > ref_f0 * 1.25:
        full_diff = float(12.0 * np.log2(max(75.0, ref_f0) / max(75.0, src_f0)))
        # 포먼트 왜곡 없이 갈라짐만 완화하도록 차이의 45% 수준(-2.5 ~ -5.0 반음)만 사전 보정
        return max(-5.0, min(-2.0, round(full_diff * 0.45, 1)))
    return 0.0


def convert_wav_knn_vc(
    source_wav: Path,
    ref_wavs: Sequence[Path],
    output_wav: Path,
    *,
    original_ref_files: Sequence[Path] | None = None,
    cache_path: Path | None = None,
    topk: int = 6,
    remove_breath: bool = True,
    pre_pitch_mode: str = "auto",  # "auto" | "off" | numeric string like "-4"
    chunk_sec: float = 25.0,
    overlap_sec: float = 1.0,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """kNN-VC(WavLM + HiFi-GAN)로 한국어 발음은 유지하면서 내 목소리 음색으로 제로샷 변환합니다."""
    sig_refs = list(original_ref_files) if original_ref_files is not None else list(ref_wavs)
    if not sig_refs:
        raise ValueError("내 목소리 참조 샘플 파일을 1개 이상 추가해 주세요.")

    device = select_compute_device(prefer_gpu=True)
    if status_cb:
        status_cb(
            f"AI 음성 변환 모델(kNN-VC / {device.upper()}) 로드 중... "
            "(최초 1회는 모델 다운로드로 1~2분 소요)"
        )
    if progress_cb:
        progress_cb(5, 100)

    knn_vc = _load_knn_vc(device)

    matching_set = load_cached_matching_set(sig_refs, device=device, cache_path=cache_path)
    if matching_set is not None:
        if status_cb:
            status_cb("저장된 내 목소리 프로필 캐시 불러옴 — 즉시 변환 시작!")
        if progress_cb:
            progress_cb(20, 100)
    else:
        if status_cb:
            status_cb(f"내 목소리 샘플({len(ref_wavs)}개) 특징 추출 및 캐시 저장 중...")
        if progress_cb:
            progress_cb(15, 100)
        matching_set = knn_vc.get_matching_set([str(p) for p in ref_wavs])
        save_cached_matching_set(sig_refs, matching_set, cache_path=cache_path)
        if progress_cb:
            progress_cb(22, 100)

    sr = 16000
    y, loaded_sr = sf.read(str(source_wav), dtype="float32")
    if y.ndim > 1:
        y = np.mean(y, axis=1)
    if loaded_sr != sr:
        y = librosa.resample(y, orig_sr=loaded_sr, target_sr=sr)

    # 1) 원본 기준 숨소리/무음 VAD 마스크 생성 (변환 전·후 모두 적용해 거친 들숨 증폭 방지)
    speech_mask: np.ndarray | None = None
    if remove_breath and y.size > sr // 4:
        speech_mask = build_speech_envelope_mask(y, sr=sr, floor_gain=0.04)
        y = (y * np.maximum(speech_mask, 0.10)).astype(np.float32)

    # 2) 여성→남성 사전 피치 보정 (강조 구간 갈라짐/얇아짐 완화)
    pre_shift = 0.0
    if pre_pitch_mode == "auto":
        pre_shift = _compute_auto_pre_pitch(source_wav, sig_refs)
    elif pre_pitch_mode != "off":
        try:
            pre_shift = max(-10.0, min(10.0, float(pre_pitch_mode)))
        except ValueError:
            pre_shift = 0.0

    if abs(pre_shift) >= 0.5:
        if status_cb:
            status_cb(f"여성→남성 톤 안정화 사전 피치 보정 적용 중 ({pre_shift:+.1f} 반음)...")
        y = librosa.effects.pitch_shift(y=y, sr=sr, n_steps=pre_shift).astype(np.float32)

    total_samples = len(y)
    chunk_samples = int(chunk_sec * sr)
    overlap_samples = int(overlap_sec * sr)
    step_samples = max(sr, chunk_samples - overlap_samples)

    starts = list(range(0, max(1, total_samples), step_samples))
    converted_chunks: list[np.ndarray] = []

    with tempfile.TemporaryDirectory(prefix="knnvc_chunks_") as td:
        tmp_dir = Path(td)
        total_chunks = len(starts)
        for idx, st in enumerate(starts):
            end = min(total_samples, st + chunk_samples)
            seg = y[st:end]
            if len(seg) < int(0.3 * sr):
                if not converted_chunks:
                    converted_chunks.append(seg)
                break

            if status_cb:
                status_cb(f"AI 내 목소리로 변환 중 ({idx + 1}/{total_chunks} 구간)...")
            seg_path = tmp_dir / f"seg_{idx:04d}.wav"
            sf.write(str(seg_path), seg, sr, subtype="PCM_16")

            query_seq = knn_vc.get_features(str(seg_path))
            out_wav = knn_vc.match(query_seq, matching_set, topk=max(1, min(16, int(topk))))
            out_np = out_wav.detach().cpu().numpy().astype(np.float32).squeeze()
            converted_chunks.append(out_np)

            if progress_cb:
                pct = 24 + int(68 * ((idx + 1) / total_chunks))
                progress_cb(pct, 100)

            if end >= total_samples:
                break

    merged = _crossfade_concat(converted_chunks, overlap_samples=overlap_samples)

    # 변환 후에도 원본 VAD 마스크로 문장 간 거친 들숨·잔여 노이즈 정리
    if speech_mask is not None and merged.size > 0:
        if len(speech_mask) != len(merged):
            x_old = np.linspace(0.0, 1.0, num=len(speech_mask), dtype=np.float32)
            x_new = np.linspace(0.0, 1.0, num=len(merged), dtype=np.float32)
            aligned_mask = np.interp(x_new, x_old, speech_mask).astype(np.float32)
        else:
            aligned_mask = speech_mask
        merged = (merged * aligned_mask).astype(np.float32)

    peak = float(np.max(np.abs(merged))) if merged.size else 1.0
    if peak > 0.95:
        merged = merged * (0.95 / peak)

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav), merged, sr, subtype="PCM_16")
    if progress_cb:
        progress_cb(94, 100)
    return output_wav


def estimate_median_f0_hz(media_path: Path) -> float:
    """음성 또는 MP4 영상 파일의 대표 기본 주파수(F0, Hz)를 추정합니다."""
    target = Path(media_path)
    if target.suffix.lower() != ".wav":
        with tempfile.TemporaryDirectory(prefix="f0_probe_") as td:
            tmp_wav = extract_audio_to_wav(
                target,
                Path(td) / "probe.wav",
                sample_rate=16000,
                duration_sec=20.0,
                normalize=False,
            )
            y, sr = sf.read(str(tmp_wav), dtype="float32")
    else:
        y, sr = librosa.load(str(target), sr=16000, mono=True, duration=20.0)
    if y.ndim > 1:
        y = np.mean(y, axis=1)
    if y.size < sr // 4:
        return 140.0
    f0 = librosa.yin(y, fmin=65.0, fmax=420.0, sr=sr)
    valid = f0[np.isfinite(f0) & (f0 > 65.0) & (f0 < 400.0)]
    if valid.size == 0:
        return 140.0
    return float(np.median(valid))


def convert_wav_fast_pitch(
    source_wav: Path,
    ref_wavs: Sequence[Path],
    output_wav: Path,
    *,
    manual_semitones: float | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """내 목소리의 평균 피치(Hz)에 맞춰 초고속으로 원본 음성의 톤을 보정합니다."""
    if status_cb:
        status_cb("원본 음성과 내 목소리 톤(피치) 분석 중...")
    if progress_cb:
        progress_cb(20, 100)

    y, sr = librosa.load(str(source_wav), sr=22050, mono=True)
    if manual_semitones is not None:
        n_steps = float(manual_semitones)
    elif ref_wavs:
        src_f0 = estimate_median_f0_hz(source_wav)
        ref_f0 = estimate_median_f0_hz(ref_wavs[0])
        n_steps = float(12.0 * np.log2(max(65.0, ref_f0) / max(65.0, src_f0)))
        n_steps = max(-10.0, min(10.0, n_steps))
    else:
        n_steps = 0.0

    if status_cb:
        status_cb(f"피치 보정 적용 중 ({n_steps:+.1f} 반음)...")
    if progress_cb:
        progress_cb(60, 100)

    shifted = librosa.effects.pitch_shift(y=y, sr=sr, n_steps=n_steps) if abs(n_steps) > 0.1 else y
    peak = float(np.max(np.abs(shifted))) if shifted.size else 1.0
    if peak > 0.95:
        shifted = shifted * (0.95 / peak)

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav), shifted.astype(np.float32), sr, subtype="PCM_16")
    if progress_cb:
        progress_cb(95, 100)
    return output_wav


def convert_media_voice(
    source_media: Path | str,
    reference_files: Sequence[Path | str],
    output_path: Path | str,
    *,
    engine: EngineMode = "knn_vc",
    topk: int = 6,
    remove_breath: bool = True,
    studio_eq: bool = True,
    pre_pitch_mode: str = "auto",
    preview_sec: float | None = None,
    manual_semitones: float | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """MP4 동영상 또는 오디오 파일의 목소리를 내 목소리로 변환하여 저장합니다."""
    src = Path(source_media)
    out = Path(output_path)
    refs = [Path(p) for p in reference_files if Path(p).exists()]
    if engine == "knn_vc" and not refs:
        raise ValueError("AI 음성 변환을 위해 내 목소리 샘플 파일을 1개 이상 추가해 주세요.")

    is_video = src.suffix.lower() in VIDEO_EXTENSIONS

    with tempfile.TemporaryDirectory(prefix="voice_studio_") as td:
        work = Path(td)
        if status_cb:
            status_cb("원본 파일에서 음성을 추출하는 중...")
        # 원본 추출 시 loudnorm을 끄고 자연 다이내믹을 유지해야 숨소리 과증폭을 방지함
        src_wav = extract_audio_to_wav(
            src,
            work / "source_16k.wav",
            sample_rate=16000,
            duration_sec=preview_sec,
            normalize=False,
        )

        # kNN-VC 캐시가 이미 유효하면 참조 샘플의 ffmpeg 재추출까지 생략해 즉시 변환!
        cache_hit = engine == "knn_vc" and has_valid_voice_cache(refs)
        clean_refs: list[Path] = []
        if not cache_hit:
            for i, rp in enumerate(refs):
                clean_refs.append(
                    extract_audio_to_wav(
                        rp,
                        work / f"ref_{i:02d}.wav",
                        sample_rate=16000,
                        duration_sec=180.0,
                        normalize=True,
                    )
                )

        converted_wav = work / "converted.wav"
        if engine == "knn_vc":
            convert_wav_knn_vc(
                src_wav,
                clean_refs,
                converted_wav,
                original_ref_files=refs,
                topk=topk,
                remove_breath=remove_breath,
                pre_pitch_mode=pre_pitch_mode,
                status_cb=status_cb,
                progress_cb=progress_cb,
            )
        else:
            convert_wav_fast_pitch(
                src_wav,
                clean_refs,
                converted_wav,
                manual_semitones=manual_semitones,
                status_cb=status_cb,
                progress_cb=progress_cb,
            )

        final_wav = converted_wav
        if studio_eq:
            if status_cb:
                status_cb("방송용 스튜디오 EQ · 기계음 정리 · 음량 정규화 적용 중...")
            final_wav = apply_studio_postprocess(
                converted_wav, work / "studio_master.wav", sample_rate=44100
            )

        if is_video and out.suffix.lower() in VIDEO_EXTENSIONS:
            if status_cb:
                status_cb("원본 영상(무손실)과 변환된 내 목소리를 합치는 중...")
            mux_audio_with_video(src, final_wav, out, duration_sec=preview_sec)
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            if out.suffix.lower() == ".wav":
                import shutil

                shutil.copy2(final_wav, out)
            else:
                extract_audio_to_wav(final_wav, out, sample_rate=44100, normalize=False)

        if progress_cb:
            progress_cb(100, 100)
        return out
