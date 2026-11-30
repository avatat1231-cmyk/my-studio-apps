"""MP3/WAV/M4A 등 음원 파일을 초급·중급·고급 난이도별 악보(ScoreData)로 채보(Transcription)하는 모듈."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Literal

import librosa
import numpy as np

from apps.score_player.score_model import ScoreData, ScoreNote, ScoreTrack

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".wma", ".aac"}
DifficultyLevel = Literal["beginner", "intermediate", "advanced"]

DIFFICULTY_LABELS: dict[str, str] = {
    "beginner": "초급",
    "intermediate": "중급",
    "advanced": "고급",
}


def load_audio_mono(
    audio_path: Path | str,
    *,
    sr: int = 22050,
    max_duration_sec: float = 150.0,
) -> tuple[np.ndarray, int]:
    """MP3/WAV/M4A 등의 오디오 파일을 모노 파형으로 로드합니다 (필요 시 ffmpeg 디코딩 폴백)."""
    src = Path(audio_path)
    try:
        y, loaded_sr = librosa.load(str(src), sr=sr, mono=True, duration=max_duration_sec)
        if y.size > 0:
            return y.astype(np.float32), int(loaded_sr)
    except Exception:
        pass

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(f"오디오 파일을 읽을 수 없습니다: {src.name}")

    with tempfile.TemporaryDirectory(prefix="score_audio_") as td:
        tmp_wav = Path(td) / "decoded.wav"
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(src),
                "-t",
                str(max_duration_sec),
                "-ac",
                "1",
                "-ar",
                str(sr),
                str(tmp_wav),
            ],
            capture_output=True,
            creationflags=no_window,
        )
        if proc.returncode != 0 or not tmp_wav.exists():
            raise RuntimeError(f"ffmpeg 오디오 변환 실패: {src.name}")
        y, loaded_sr = librosa.load(str(tmp_wav), sr=sr, mono=True)
        return y.astype(np.float32), int(loaded_sr)


def _merge_grid_notes(
    grid_pitches: list[list[tuple[int, int]]],
    step_sec: float,
    *,
    min_steps: int = 1,
) -> list[ScoreNote]:
    """격자(step)별 활성 (pitch, velocity) 목록을 연속 음표(ScoreNote)로 병합합니다."""
    notes: list[ScoreNote] = []
    active: dict[int, tuple[int, int]] = {}  # pitch -> (start_step, max_vel)

    total_steps = len(grid_pitches)
    for step in range(total_steps + 1):
        cur_map: dict[int, int] = {}
        if step < total_steps:
            for p, v in grid_pitches[step]:
                if p not in cur_map or v > cur_map[p]:
                    cur_map[p] = v

        # 종료된 음표 확정
        ended = [p for p in active if p not in cur_map]
        for p in ended:
            st, vel = active.pop(p)
            dur_steps = step - st
            if dur_steps >= min_steps:
                notes.append(
                    ScoreNote(
                        pitch=p,
                        start_sec=st * step_sec,
                        duration_sec=max(0.08, dur_steps * step_sec * 0.94),
                        velocity=vel,
                    )
                )

        # 새 음표 시작 또는 유지
        for p, v in cur_map.items():
            if p not in active:
                active[p] = (step, v)
            else:
                st, prev_v = active[p]
                active[p] = (st, max(prev_v, v))

    notes.sort(key=lambda n: (n.start_sec, n.pitch))
    return notes


def transcribe_audio_to_score(
    audio_path: Path | str,
    *,
    difficulty: DifficultyLevel = "intermediate",
    max_duration_sec: float = 120.0,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> ScoreData:
    """MP3/WAV 음원을 분석해 초급·중급·고급 난이도에 맞춘 양손 악보(ScoreData)로 변환합니다."""
    src = Path(audio_path)
    level = difficulty if difficulty in DIFFICULTY_LABELS else "intermediate"
    label = DIFFICULTY_LABELS[level]

    if status_cb:
        status_cb("음원 파일을 불러오는 중...")
    if progress_cb:
        progress_cb(10, 100)

    sr = 22050
    y, sr = load_audio_mono(src, sr=sr, max_duration_sec=max_duration_sec)
    if y.size < sr // 4:
        raise ValueError("오디오 길이가 너무 짧아 악보로 변환할 수 없습니다.")

    if status_cb:
        status_cb("타악기(드럼) 분리 및 템포(BPM) 분석 중...")
    if progress_cb:
        progress_cb(25, 100)

    # 드럼/타악기 성분을 제거해 멜로디·화음만 선명하게 추출
    y_harm, _ = librosa.effects.hpss(y)
    tempo_est, _ = librosa.beat.beat_track(y=y, sr=sr)
    bpm_val = float(np.atleast_1d(tempo_est)[0]) if tempo_est is not None else 110.0
    if not np.isfinite(bpm_val) or bpm_val < 40.0:
        bpm_val = 110.0
    while bpm_val > 165.0:
        bpm_val /= 2.0
    while bpm_val < 62.0:
        bpm_val *= 2.0
    bpm = round(bpm_val, 1)

    if status_cb:
        status_cb(f"음정(피치) 및 화음 추출 중... (추정 템포 {bpm:.0f} BPM · {label})")
    if progress_cb:
        progress_cb(50, 100)

    hop_length = 512
    fmin = librosa.note_to_hz("C2")  # MIDI 36
    midi_base = 36
    n_bins = 72  # C2(36) ~ B7(107)

    cqt = np.abs(
        librosa.cqt(y=y_harm, sr=sr, hop_length=hop_length, fmin=fmin, n_bins=n_bins, bins_per_octave=12)
    )
    frame_times = librosa.frames_to_time(np.arange(cqt.shape[1]), sr=sr, hop_length=hop_length)

    # 주선율 피치 추적 (YIN — 보컬/리드 멜로디에 강함)
    f0 = librosa.yin(
        y_harm,
        fmin=librosa.note_to_hz("C3"),
        fmax=librosa.note_to_hz("C6"),
        sr=sr,
        hop_length=hop_length,
    )
    rms = librosa.feature.rms(y=y_harm, hop_length=hop_length)[0]
    rms_thresh = float(np.percentile(rms, 25)) * 1.15 + 1e-4

    if progress_cb:
        progress_cb(75, 100)
    if status_cb:
        status_cb(f"{label} 난이도로 리듬 양자화 및 양손 편곡 중...")

    # 난이도별 리듬 격자 및 동시 발음 수 설정
    beat_sec = 60.0 / bpm
    if level == "beginner":
        steps_per_beat = 2  # 8분 격자 분석 후 4분/2분음표 중심으로 단순화
        rh_max_poly = 1
        lh_max_poly = 1
        lh_stride = 4  # 2박(2분음표)마다 왼손 단음 근음
        rel_thresh = 0.55
    elif level == "intermediate":
        steps_per_beat = 2  # 8분음표 격자
        rh_max_poly = 2
        lh_max_poly = 2
        lh_stride = 2  # 1박마다 왼손 2음 화음
        rel_thresh = 0.42
    else:
        steps_per_beat = 4  # 16분음표 격자
        rh_max_poly = 3
        lh_max_poly = 3
        lh_stride = 1  # 세밀한 아르페지오/화음 보존
        rel_thresh = 0.34

    step_sec = beat_sec / steps_per_beat
    total_dur = float(len(y) / sr)
    num_steps = max(1, int(np.ceil(total_dur / step_sec)))

    # 오른손(C4=60 이상) / 왼손(C2=36..B3=59) 분리
    split_bin = 60 - midi_base  # bin 24 == C4
    global_peak = float(np.percentile(cqt, 99.5)) + 1e-6

    rh_grid: list[list[tuple[int, int]]] = [[] for _ in range(num_steps)]
    lh_grid: list[list[tuple[int, int]]] = [[] for _ in range(num_steps)]

    for s in range(num_steps):
        t0 = s * step_sec
        t1 = (s + 1) * step_sec
        mask = (frame_times >= t0) & (frame_times < t1)
        if not np.any(mask):
            continue
        if float(np.mean(rms[mask])) < rms_thresh:
            continue

        spec = np.mean(cqt[:, mask], axis=1)
        local_max = float(np.max(spec))
        if local_max < global_peak * 0.08:
            continue

        # 1) 오른손 멜로디 후보: YIN 주선율 + 상위 CQT 피크
        rh_notes: list[tuple[int, int]] = []
        f0_seg = f0[mask]
        valid_f0 = f0_seg[np.isfinite(f0_seg) & (f0_seg > 60.0)]
        if valid_f0.size > 0:
            lead_midi = int(round(float(librosa.hz_to_midi(np.median(valid_f0)))))
            if level == "beginner":
                # 초급은 가온 다(C4)~높은 솔(G5) 편한 음역으로 옥타브 보정
                while lead_midi < 60:
                    lead_midi += 12
                while lead_midi > 79:
                    lead_midi -= 12
            else:
                while lead_midi < 57:
                    lead_midi += 12
                while lead_midi > 88:
                    lead_midi -= 12
            vel = int(min(115, max(64, round((local_max / global_peak) * 110))))
            rh_notes.append((lead_midi, vel))

        if rh_max_poly > len(rh_notes):
            rh_spec = spec[split_bin : min(n_bins, 88 - midi_base)]
            if rh_spec.size > 0:
                order = np.argsort(rh_spec)[::-1]
                for b in order:
                    if len(rh_notes) >= rh_max_poly:
                        break
                    val = float(rh_spec[b])
                    if val < local_max * rel_thresh:
                        break
                    midi_p = midi_base + split_bin + int(b)
                    # 기존 음과 반음(1) 충돌 방지 (화음 깔끔하게 유지)
                    if any(abs(midi_p - ex_p) <= 1 for ex_p, _ in rh_notes):
                        continue
                    vel = int(min(108, max(58, round((val / global_peak) * 105))))
                    rh_notes.append((midi_p, vel))

        rh_grid[s] = rh_notes

        # 2) 왼손 반주 후보 (C2=36 ~ B3=59)
        if s % lh_stride == 0:
            lh_spec = spec[:split_bin]
            lh_max = float(np.max(lh_spec)) if lh_spec.size else 0.0
            if lh_max >= global_peak * 0.08:
                lh_notes: list[tuple[int, int]] = []
                order = np.argsort(lh_spec)[::-1]
                for b in order:
                    if len(lh_notes) >= lh_max_poly:
                        break
                    val = float(lh_spec[b])
                    if val < lh_max * (0.65 if level == "beginner" else 0.48):
                        break
                    midi_p = midi_base + int(b)
                    if level == "beginner" and midi_p < 43:
                        midi_p += 12  # 초급 왼손은 G2~B3 읽기 쉬운 범위
                    if any(abs(midi_p - ex_p) <= 2 for ex_p, _ in lh_notes):
                        continue
                    vel = int(min(96, max(52, round((val / global_peak) * 90))))
                    lh_notes.append((midi_p, vel))
                # lh_stride 동안 지속
                for k in range(lh_stride):
                    if s + k < num_steps:
                        lh_grid[s + k] = list(lh_notes)

    # 초급은 2스텝(4분음표) 단위로 정렬해 더 읽기 쉽게 정리
    if level == "beginner":
        coarse_rh: list[list[tuple[int, int]]] = []
        for s in range(0, num_steps, 2):
            chosen = rh_grid[s] or (rh_grid[s + 1] if s + 1 < num_steps else [])
            coarse_rh.append(chosen)
        rh_notes_out = _merge_grid_notes(coarse_rh, step_sec * 2, min_steps=1)
    else:
        rh_notes_out = _merge_grid_notes(rh_grid, step_sec, min_steps=1)

    lh_notes_out = _merge_grid_notes(lh_grid, step_sec, min_steps=1)

    tracks: list[ScoreTrack] = []
    if rh_notes_out:
        tracks.append(
            ScoreTrack(
                name=f"오른손 멜로디 ({label})",
                channel=0,
                program=0,
                volume=0.92,
                notes=rh_notes_out,
            )
        )
    if lh_notes_out:
        tracks.append(
            ScoreTrack(
                name=f"왼손 반주 ({label})",
                channel=1,
                program=0,
                volume=0.72,
                notes=lh_notes_out,
            )
        )

    if progress_cb:
        progress_cb(100, 100)

    return ScoreData(
        title=f"{src.stem} [{label}]",
        bpm=bpm,
        tracks=tracks,
        source_path=src,
    )
