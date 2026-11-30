"""Windows 내장 GM 128종 실시간 MIDI 연주 엔진 및 NumPy 오프라인 WAV 합성기."""

from __future__ import annotations

import ctypes
import threading
import time
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from apps.score_player.instruments import get_instrument_info
from apps.score_player.score_model import ScoreData


class WindowsMidiSynth:
    """Windows winmm.dll(Microsoft GS Wavetable Synth) 기반 128종 GM 악기 실시간 MIDI 출력."""

    def __init__(self) -> None:
        self._handle = ctypes.c_void_p()
        self._lock = threading.Lock()
        self._opened = False
        self._winmm = getattr(ctypes, "windll", None)
        if self._winmm is not None:
            self._winmm = self._winmm.winmm

    @property
    def is_available(self) -> bool:
        return self._winmm is not None

    def open(self) -> bool:
        with self._lock:
            if self._opened:
                return True
            if self._winmm is None:
                return False
            # device_id = -1 (MIDI_MAPPER: 기본 Microsoft GS Wavetable Synth)
            res = self._winmm.midiOutOpen(ctypes.byref(self._handle), 0xFFFFFFFF, 0, 0, 0)
            if res != 0:
                res = self._winmm.midiOutOpen(ctypes.byref(self._handle), 0, 0, 0, 0)
            self._opened = res == 0
            return self._opened

    def close(self) -> None:
        with self._lock:
            if not self._opened or self._winmm is None:
                return
            try:
                self._winmm.midiOutReset(self._handle)
                self._winmm.midiOutClose(self._handle)
            finally:
                self._opened = False

    def _short_msg(self, status: int, data1: int = 0, data2: int = 0) -> None:
        if not self._opened or self._winmm is None:
            return
        msg = (status & 0xFF) | ((data1 & 0x7F) << 8) | ((data2 & 0x7F) << 16)
        self._winmm.midiOutShortMsg(self._handle, msg)

    def program_change(self, channel: int, program: int) -> None:
        with self._lock:
            self._short_msg(0xC0 | (channel & 0x0F), max(0, min(127, program)))

    def set_volume(self, channel: int, volume_0_1: float) -> None:
        val = max(0, min(127, int(round(volume_0_1 * 127))))
        with self._lock:
            self._short_msg(0xB0 | (channel & 0x0F), 7, val)

    def note_on(self, channel: int, pitch: int, velocity: int) -> None:
        with self._lock:
            self._short_msg(0x90 | (channel & 0x0F), max(0, min(127, pitch)), max(1, min(127, velocity)))

    def note_off(self, channel: int, pitch: int) -> None:
        with self._lock:
            self._short_msg(0x80 | (channel & 0x0F), max(0, min(127, pitch)), 0)

    def all_notes_off(self) -> None:
        with self._lock:
            if not self._opened or self._winmm is None:
                return
            for ch in range(16):
                self._short_msg(0xB0 | ch, 123, 0)  # All Notes Off
            self._winmm.midiOutReset(self._handle)


class ScorePlayerEngine:
    """실시간 재생·일시정지·탐색·반복·파트별 악기/볼륨/이조·템포를 제어하는 플레이어 엔진."""

    def __init__(self) -> None:
        self._synth = WindowsMidiSynth()
        self._score: ScoreData | None = None
        self._tempo_scale: float = 1.0
        self._transpose: int = 0
        self._loop: bool = False

        self._position_sec: float = 0.0
        self._playing: bool = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._state_lock = threading.Lock()

        self.on_position: Callable[[float, float], None] | None = None
        self.on_finished: Callable[[], None] | None = None

    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def position_sec(self) -> float:
        return self._position_sec

    def set_score(self, score: ScoreData | None) -> None:
        self.stop()
        self._score = score
        self._position_sec = 0.0

    def set_tempo_scale(self, scale: float) -> None:
        self._tempo_scale = max(0.4, min(2.2, float(scale)))

    def set_transpose(self, semitones: int) -> None:
        self._transpose = max(-12, min(12, int(semitones)))

    def set_loop(self, enabled: bool) -> None:
        self._loop = bool(enabled)

    def preview_instrument(self, program: int, base_pitch: int = 60) -> None:
        """선택한 악기로 짧은 화음(도-미-솔)을 미리듣기 재생합니다."""
        if not self._synth.open():
            return

        def _play() -> None:
            ch = 15
            self._synth.program_change(ch, program)
            self._synth.set_volume(ch, 0.9)
            for offset in (0, 4, 7):
                p = max(0, min(127, base_pitch + offset))
                self._synth.note_on(ch, p, 95)
                time.sleep(0.11)
            time.sleep(0.45)
            for offset in (0, 4, 7):
                p = max(0, min(127, base_pitch + offset))
                self._synth.note_off(ch, p)

        threading.Thread(target=_play, daemon=True).start()

    def apply_live_track_settings(self) -> None:
        """재생 중에도 트랙의 악기/볼륨 변경을 즉시 MIDI 채널에 반영합니다."""
        if self._score is None:
            return
        for tr in self._score.tracks:
            self._synth.program_change(tr.channel, tr.program)
            self._synth.set_volume(tr.channel, tr.volume)

    def play(self, start_sec: float | None = None) -> bool:
        if self._score is None or self._score.total_notes == 0:
            return False
        if not self._synth.open():
            return False

        self.pause()
        if start_sec is not None:
            self._position_sec = max(0.0, min(start_sec, self._score.total_duration_sec))
        if self._position_sec >= self._score.total_duration_sec - 0.02:
            self._position_sec = 0.0

        self._stop_event.clear()
        self._playing = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        return True

    def pause(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None
        self._playing = False
        self._synth.all_notes_off()

    def stop(self) -> None:
        self.pause()
        self._position_sec = 0.0
        if self.on_position and self._score is not None:
            self.on_position(0.0, self._score.total_duration_sec)

    def seek(self, sec: float) -> None:
        was_playing = self._playing
        self.pause()
        if self._score is not None:
            self._position_sec = max(0.0, min(sec, self._score.total_duration_sec))
            if self.on_position:
                self.on_position(self._position_sec, self._score.total_duration_sec)
        if was_playing:
            self.play(self._position_sec)

    def close(self) -> None:
        self.stop()
        self._synth.close()

    def _run_loop(self) -> None:
        assert self._score is not None
        while not self._stop_event.is_set():
            score = self._score
            total_dur = score.total_duration_sec
            if total_dur <= 0:
                break

            # 이벤트 타임라인 생성: (time_sec, is_on, track_idx, pitch, velocity)
            events: list[tuple[float, int, int, int, int]] = []
            for t_idx, tr in enumerate(score.tracks):
                for n in tr.notes:
                    if n.start_sec + n.duration_sec < self._position_sec:
                        continue
                    events.append((n.start_sec, 1, t_idx, n.pitch, n.velocity))
                    events.append((n.start_sec + n.duration_sec, 0, t_idx, n.pitch, 0))
            events.sort(key=lambda e: (e[0], e[1]))

            self.apply_live_track_settings()

            ev_idx = 0
            n_events = len(events)
            last_wall = time.perf_counter()
            last_ui = 0.0
            active_pitches: set[tuple[int, int]] = set()

            while not self._stop_event.is_set() and self._position_sec <= total_dur + 0.05:
                now = time.perf_counter()
                dt = (now - last_wall) * self._tempo_scale
                last_wall = now
                self._position_sec = min(total_dur + 0.06, self._position_sec + dt)

                has_solo = any(tr.solo for tr in score.tracks)
                while ev_idx < n_events and events[ev_idx][0] <= self._position_sec:
                    _t, is_on, t_idx, raw_pitch, vel = events[ev_idx]
                    ev_idx += 1
                    tr = score.tracks[t_idx]
                    audible = (tr.solo and not tr.muted) if has_solo else (not tr.muted)
                    pitch = max(0, min(127, raw_pitch + self._transpose))
                    if is_on:
                        if audible:
                            self._synth.program_change(tr.channel, tr.program)
                            self._synth.set_volume(tr.channel, tr.volume)
                            self._synth.note_on(tr.channel, pitch, vel)
                            active_pitches.add((tr.channel, pitch))
                    else:
                        if (tr.channel, pitch) in active_pitches:
                            self._synth.note_off(tr.channel, pitch)
                            active_pitches.discard((tr.channel, pitch))

                if self.on_position and (now - last_ui) >= 0.06:
                    last_ui = now
                    self.on_position(min(self._position_sec, total_dur), total_dur)

                time.sleep(0.008)

            self._synth.all_notes_off()
            if self._stop_event.is_set():
                break
            if self._loop:
                self._position_sec = 0.0
                continue
            self._playing = False
            self._position_sec = 0.0
            if self.on_position:
                self.on_position(0.0, total_dur)
            if self.on_finished:
                self.on_finished()
            break


# ----------------------------------------------------------------------
# 오프라인 WAV 합성기 (악기 패밀리별 배음 + ADSR 엔벨로프)
# ----------------------------------------------------------------------
def _synthesize_note_wave(
    freq: float,
    dur_sec: float,
    family: str,
    sr: int = 44100,
) -> np.ndarray:
    release = 0.18 if family in ("piano", "guitar", "strings") else 0.08
    total_len = max(1, int(round((dur_sec + release) * sr)))
    t = np.arange(total_len, dtype=np.float32) / sr
    omega = 2.0 * np.pi * freq

    if family == "piano":
        sig = (
            1.00 * np.sin(omega * t)
            + 0.45 * np.sin(2 * omega * t) * np.exp(-3.2 * t)
            + 0.22 * np.sin(3 * omega * t) * np.exp(-5.0 * t)
            + 0.10 * np.sin(4 * omega * t) * np.exp(-7.0 * t)
        )
        env = np.minimum(1.0, t / 0.008) * np.exp(-2.1 * t)
    elif family == "strings":
        vib = 1.0 + 0.004 * np.sin(2.0 * np.pi * 5.2 * t)
        phase = 2.0 * np.pi * freq * np.cumsum(vib) / sr
        sig = (
            0.85 * np.sin(phase)
            + 0.48 * np.sin(2 * phase)
            + 0.30 * np.sin(3 * phase)
            + 0.18 * np.sin(4 * phase)
            + 0.10 * np.sin(5 * phase)
        )
        attack = np.minimum(1.0, t / 0.09)
        env = attack * np.where(t <= dur_sec, 1.0, np.exp(-10.0 * (t - dur_sec)))
    elif family == "woodwind":
        vib = 1.0 + 0.003 * np.sin(2.0 * np.pi * 4.8 * t)
        phase = 2.0 * np.pi * freq * np.cumsum(vib) / sr
        sig = 1.0 * np.sin(phase) + 0.25 * np.sin(2 * phase) + 0.18 * np.sin(3 * phase)
        attack = np.minimum(1.0, t / 0.04)
        env = attack * np.where(t <= dur_sec, 1.0, np.exp(-14.0 * (t - dur_sec)))
    elif family == "brass":
        sig = (
            0.90 * np.sin(omega * t)
            + 0.65 * np.sin(2 * omega * t)
            + 0.42 * np.sin(3 * omega * t)
            + 0.25 * np.sin(4 * omega * t)
            + 0.12 * np.sin(5 * omega * t)
        )
        attack = np.minimum(1.0, t / 0.035)
        env = attack * np.where(t <= dur_sec, 1.0, np.exp(-12.0 * (t - dur_sec)))
    elif family == "guitar":
        sig = (
            1.00 * np.sin(omega * t)
            + 0.55 * np.sin(2 * omega * t) * np.exp(-4.0 * t)
            + 0.28 * np.sin(3 * omega * t) * np.exp(-6.5 * t)
        )
        env = np.minimum(1.0, t / 0.004) * np.exp(-3.4 * t)
    elif family == "eguitar":
        raw = (
            1.00 * np.sin(omega * t)
            + 0.65 * np.sin(2 * omega * t)
            + 0.45 * np.sin(3 * omega * t)
            + 0.25 * np.sin(4 * omega * t)
        )
        sig = np.tanh(2.4 * raw)  # 부드러운 오버드라이브 배음
        env = np.minimum(1.0, t / 0.005) * np.where(t <= dur_sec, np.exp(-1.1 * t), np.exp(-12.0 * (t - dur_sec)))
    elif family == "organ":
        sig = (
            0.90 * np.sin(omega * t)
            + 0.50 * np.sin(2 * omega * t)
            + 0.35 * np.sin(3 * omega * t)
            + 0.25 * np.sin(4 * omega * t)
        )
        attack = np.minimum(1.0, t / 0.02)
        env = attack * np.where(t <= dur_sec, 1.0, np.exp(-18.0 * (t - dur_sec)))
    else:
        # 신디사이저: 살짝 디튠된 듀얼 오실레이터로 풍성한 현대 신스 음색
        sig = (
            0.70 * np.sin(omega * t)
            + 0.45 * np.sin(omega * 1.003 * t)
            + 0.35 * np.sin(2 * omega * t)
            + 0.20 * np.sin(3 * omega * t)
        )
        env = np.minimum(1.0, t / 0.03) * np.where(t <= dur_sec, 1.0, np.exp(-8.0 * (t - dur_sec)))

    out = (sig * env).astype(np.float32)
    peak = float(np.max(np.abs(out))) if out.size else 1.0
    if peak > 1e-6:
        out /= peak
    return out


def render_score_to_wav(
    score: ScoreData,
    output_wav: Path | str,
    *,
    tempo_scale: float = 1.0,
    transpose: int = 0,
    sample_rate: int = 44100,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """악보를 지정한 악기 음색으로 16-bit 스테레오 WAV 오디오 파일로 합성 저장합니다."""
    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)

    active = score.active_tracks()
    scale = max(0.25, float(tempo_scale))
    total_sec = (score.total_duration_sec / scale) + 0.8
    total_samples = max(sample_rate, int(round(total_sec * sample_rate)))
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    all_notes_count = sum(len(tr.notes) for tr in active)
    done = 0

    for idx, tr in enumerate(active):
        info = get_instrument_info(tr.program)
        # 파트별 살짝 스테레오 패닝 (-0.25 ~ +0.25)
        pan = 0.0 if len(active) <= 1 else (-0.25 + 0.5 * (idx / max(1, len(active) - 1)))
        gain_l = float(tr.volume * (0.75 - pan * 0.5))
        gain_r = float(tr.volume * (0.75 + pan * 0.5))

        for n in tr.notes:
            pitch = max(12, min(115, n.pitch + transpose))
            freq = 440.0 * (2.0 ** ((pitch - 69) / 12.0))
            dur = max(0.04, n.duration_sec / scale)
            start_idx = max(0, int(round((n.start_sec / scale) * sample_rate)))
            wave_seg = _synthesize_note_wave(freq, dur, info.timbre_family, sr=sample_rate)
            vel_gain = max(0.1, min(1.0, n.velocity / 127.0)) * 0.35

            end_idx = min(total_samples, start_idx + len(wave_seg))
            seg_len = end_idx - start_idx
            if seg_len > 0:
                left[start_idx:end_idx] += wave_seg[:seg_len] * (vel_gain * gain_l)
                right[start_idx:end_idx] += wave_seg[:seg_len] * (vel_gain * gain_r)

            done += 1
            if progress_cb and (done % 15 == 0 or done == all_notes_count):
                progress_cb(done, max(1, all_notes_count))

    # 피크 정규화 (클리핑 방지)
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    if peak > 0.92:
        factor = 0.92 / peak
        left *= factor
        right *= factor

    stereo = np.stack([left, right], axis=1)
    pcm16 = np.clip(stereo * 32767.0, -32768, 32767).astype("<i2")

    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())

    return out
