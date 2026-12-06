"""선생님 실제 목소리 원본에서 언어적 습관(말속도·강약 다이내믹·피치 굴곡·호흡)을 분석·적용하는 모듈."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import librosa
import numpy as np
import soundfile as sf


@dataclass
class VoiceProsodyProfile:
    """원본 음성에서 추출한 화자 고유의 강약·리듬·말속도·억양 프로파일."""

    source_count: int = 1
    median_f0_hz: float = 155.0
    f0_iqr_semitones: float = 3.2
    speaking_rate_ratio: float = 1.0  # 0.85(느림) ~ 1.18(빠름)
    dynamic_contrast: float = 1.25  # 1.0(평탄) ~ 1.65(강약 뚜렷)
    ending_softness: float = 0.82  # 문장 끝 25% 구간의 상대적 에너지(여운)
    best_ref_wav: str = ""

    def to_edge_tts_rate_str(self) -> str:
        pct = int(round((self.speaking_rate_ratio - 1.0) * 100))
        pct = max(-18, min(18, pct))
        return f"{pct:+d}%"


def _collect_audio_files(source: Path | str | Sequence[Path | str]) -> list[Path]:
    if isinstance(source, (list, tuple)):
        candidates = [Path(p) for p in source]
    else:
        p = Path(source)
        if p.is_dir():
            candidates = sorted(
                x for x in p.iterdir() if x.is_file() and x.suffix.lower() in {".wav", ".mp3", ".m4a", ".flac"}
            )
        else:
            candidates = [p]
    return [c for c in candidates if c.exists()]


def analyze_voice_prosody(source: Path | str | Sequence[Path | str]) -> VoiceProsodyProfile:
    """사용자의 실제 목소리 파일(또는 데이터셋 폴더)에서 강약·리듬·말속도·억양 습관을 추출합니다."""
    files = _collect_audio_files(source)
    if not files:
        return VoiceProsodyProfile()

    f0_medians: list[float] = []
    f0_iqrs: list[float] = []
    speech_densities: list[float] = []
    dyn_contrasts: list[float] = []
    end_ratios: list[float] = []

    best_ref = str(files[0])
    best_score = -1.0

    for fp in files[:16]:
        try:
            y, sr = librosa.load(str(fp), sr=16000, mono=True)
        except Exception:
            continue
        if y.size < int(1.0 * sr):
            continue
        dur = y.size / float(sr)

        # 유성음/비무음 구간 비율 및 RMS 에너지 분포
        rms = librosa.feature.rms(y=y, frame_length=512, hop_length=160)[0]
        if rms.size < 10:
            continue
        thr = max(1e-4, float(np.percentile(rms, 25)) * 1.8)
        active = rms[rms > thr]
        if active.size < 6:
            continue

        p20 = float(np.percentile(active, 20))
        p90 = float(np.percentile(active, 90))
        contrast = float(np.clip((p90 / max(1e-5, p20)) ** 0.35, 1.05, 1.65))
        dyn_contrasts.append(contrast)

        # 문장 끝 25% 여운 비율
        split_idx = max(1, int(len(rms) * 0.75))
        head_rms = float(np.mean(rms[:split_idx])) + 1e-6
        tail_rms = float(np.mean(rms[split_idx:])) + 1e-6
        end_ratios.append(float(np.clip(tail_rms / head_rms, 0.55, 1.10)))

        # 발화 리듬 밀도 (음절/강세 피크 빈도 -> 평균 3.8~4.5Hz 대비 비율)
        onset_env = librosa.onset.onset_strength(y=y, sr=sr)
        peaks = librosa.util.peak_pick(onset_env, pre_max=3, post_max=3, pre_avg=5, post_avg=5, delta=0.4, wait=4)
        active_dur = dur * (active.size / float(rms.size))
        syll_rate = len(peaks) / max(0.5, active_dur)
        speech_densities.append(float(np.clip(syll_rate / 4.2, 0.85, 1.18)))

        # 피치(F0) 중앙값과 변동 폭(반음 IQR)
        try:
            f0 = librosa.yin(y, fmin=70.0, fmax=360.0, sr=sr, frame_length=1024, hop_length=256)
            voiced = f0[(f0 > 75.0) & (f0 < 350.0) & np.isfinite(f0)]
            if voiced.size >= 12:
                f0_medians.append(float(np.median(voiced)))
                q75, q25 = np.percentile(voiced, [75, 25])
                iqr_semi = 12.0 * float(np.log2(max(75.0, q75) / max(75.0, q25)))
                f0_iqrs.append(float(np.clip(iqr_semi, 1.2, 7.5)))
        except Exception:
            pass

        # 제로샷 복제용 4~12초 깨끗한 레퍼런스 파일 선정
        dur_score = 1.0 if 4.0 <= dur <= 12.0 else max(0.2, 1.0 - abs(dur - 7.5) / 15.0)
        snr_score = float(np.clip(p90 / max(1e-5, float(np.percentile(rms, 10))), 1.0, 20.0))
        total_sc = dur_score * snr_score
        if total_sc > best_score:
            best_score = total_sc
            best_ref = str(fp)

    return VoiceProsodyProfile(
        source_count=len(files),
        median_f0_hz=float(np.median(f0_medians)) if f0_medians else 155.0,
        f0_iqr_semitones=float(np.median(f0_iqrs)) if f0_iqrs else 3.2,
        speaking_rate_ratio=float(np.median(speech_densities)) if speech_densities else 1.0,
        dynamic_contrast=float(np.median(dyn_contrasts)) if dyn_contrasts else 1.25,
        ending_softness=float(np.median(end_ratios)) if end_ratios else 0.82,
        best_ref_wav=best_ref,
    )


def apply_prosody_dynamics_to_clip(
    y: np.ndarray,
    sr: int,
    profile: VoiceProsodyProfile,
) -> np.ndarray:
    """평탄한 TTS 문장 오디오에 화자의 실제 강약 대비·어미 여운 리듬감을 자연스럽게 입힙니다."""
    if y.size < int(0.15 * sr):
        return y
    arr = y.astype(np.float32).copy()

    # 1) 프레임 단위 RMS 에너지 포락선 계산 후 강약 대비(Dynamic Contrast) 확장
    hop = max(128, int(0.02 * sr))
    win = hop * 2
    n_frames = max(1, (len(arr) + hop - 1) // hop)
    env = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        s0 = i * hop
        s1 = min(len(arr), s0 + win)
        seg = arr[s0:s1]
        env[i] = float(np.sqrt(np.mean(seg * seg))) if seg.size else 0.0

    # 부드러운 이동 평균으로 클릭 방지
    k = min(9, max(3, n_frames // 6))
    kernel = np.ones(k, dtype=np.float32) / float(k)
    smooth_env = np.convolve(env, kernel, mode="same")

    nz = smooth_env[smooth_env > float(np.max(smooth_env)) * 0.08]
    med_e = float(np.median(nz)) if nz.size else 1e-4
    gamma = float(np.clip((profile.dynamic_contrast - 1.0) * 0.85, 0.0, 0.55))
    gain_frames = np.power(np.clip(smooth_env / max(1e-5, med_e), 0.35, 2.2), gamma)
    gain_frames = np.clip(gain_frames, 0.68, 1.42)

    # 2) 문장 끝 어미 여운(ending_softness) 곡선 결합: 말끝을 자연스럽게 감싸는 강의 호흡
    t_norm = np.linspace(0.0, 1.0, n_frames, dtype=np.float32)
    tail_curve = np.ones(n_frames, dtype=np.float32)
    tail_mask = t_norm > 0.72
    if np.any(tail_mask):
        frac = (t_norm[tail_mask] - 0.72) / 0.28
        end_target = float(np.clip(profile.ending_softness, 0.65, 1.0))
        tail_curve[tail_mask] = 1.0 - (1.0 - end_target) * (frac ** 1.3)

    combined_gain_frames = gain_frames * tail_curve
    sample_gain = np.interp(
        np.arange(len(arr), dtype=np.float32),
        np.linspace(0.0, float(len(arr) - 1), n_frames, dtype=np.float32),
        combined_gain_frames,
    ).astype(np.float32)

    out = arr * sample_gain
    # 원본과 동일한 전체 음량(RMS) 유지로 RVC 입력 안정화
    orig_rms = float(np.sqrt(np.mean(arr * arr))) + 1e-6
    new_rms = float(np.sqrt(np.mean(out * out))) + 1e-6
    out = out * (orig_rms / new_rms)
    peak = float(np.max(np.abs(out)))
    if peak > 0.96:
        out = out * (0.96 / peak)
    return out.astype(np.float32)
