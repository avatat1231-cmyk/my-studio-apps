"""Windows 내장 winmm MCI 기반 오디오 재생 엔진."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class AudioEngineError(RuntimeError):
    """오디오 장치 또는 MCI 명령 처리 중 발생한 오류."""


@dataclass(frozen=True)
class PlaybackStatus:
    """현재 재생 상태 스냅샷."""

    mode: str  # "playing" | "paused" | "stopped" | "closed"
    position_ms: int
    length_ms: int


class AudioBackend(Protocol):
    """테스트 및 확장을 위한 오디오 백엔드 인터페이스."""

    def load(self, path: Path) -> None: ...
    def play(self, from_ms: int | None = None) -> None: ...
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def stop(self) -> None: ...
    def seek(self, position_ms: int, *, resume_playing: bool) -> None: ...
    def close(self) -> None: ...
    def set_volume(self, percent: int) -> None: ...
    def get_status(self) -> PlaybackStatus: ...


class WinMMPlayer:
    """Windows `winmm.dll`의 `mciSendStringW`를 이용한 무의존성 MP3 재생기.

    주의: Windows MCI는 장치를 연 스레드(GUI 메인 스레드)에서 명령을 호출해야 안정적입니다.
    """

    def __init__(self, alias: str | None = None) -> None:
        if not hasattr(ctypes, "windll"):
            raise AudioEngineError("WinMMPlayer는 Windows 환경에서만 사용할 수 있습니다.")
        self._winmm = ctypes.windll.winmm
        self._alias = alias or f"mp3player_{id(self)}"
        self._opened = False
        self._volume = 80
        self._length_ms = 0

    def load(self, path: Path) -> None:
        if not path.is_file():
            raise AudioEngineError(f"파일을 찾을 수 없습니다: {path}")

        self.close()
        quoted = str(path.resolve()).replace('"', "")
        self._send(f'open "{quoted}" type mpegvideo alias {self._alias}')
        self._opened = True
        try:
            self._send(f"set {self._alias} time format milliseconds")
            self._length_ms = self._query_int(f"status {self._alias} length")
            self.set_volume(self._volume)
        except AudioEngineError:
            self.close()
            raise

    def play(self, from_ms: int | None = None) -> None:
        if not self._opened:
            return
        if from_ms is None:
            self._send(f"play {self._alias}")
        else:
            clamped = self._clamp_ms(from_ms)
            self._send(f"play {self._alias} from {clamped}")

    def pause(self) -> None:
        if self._opened:
            self._send(f"pause {self._alias}")

    def resume(self) -> None:
        if self._opened:
            self._send(f"resume {self._alias}")

    def stop(self) -> None:
        if self._opened:
            self._send(f"stop {self._alias}")
            self._send(f"seek {self._alias} to start")

    def seek(self, position_ms: int, *, resume_playing: bool) -> None:
        if not self._opened:
            return
        clamped = self._clamp_ms(position_ms)
        if resume_playing:
            self._send(f"play {self._alias} from {clamped}")
        else:
            self._send(f"seek {self._alias} to {clamped}")

    def close(self) -> None:
        if self._opened:
            try:
                self._send(f"close {self._alias}")
            except AudioEngineError:
                pass
            finally:
                self._opened = False
                self._length_ms = 0

    def set_volume(self, percent: int) -> None:
        self._volume = max(0, min(100, int(percent)))
        if self._opened:
            mci_vol = self._volume * 10  # MCI volume range: 0..1000
            self._send(f"setaudio {self._alias} volume to {mci_vol}")

    def get_status(self) -> PlaybackStatus:
        if not self._opened:
            return PlaybackStatus(mode="closed", position_ms=0, length_ms=0)
        mode_raw = self._send(f"status {self._alias} mode").lower()
        mode = mode_raw if mode_raw in {"playing", "paused", "stopped"} else "stopped"
        pos = self._query_int(f"status {self._alias} position")
        length = self._length_ms or self._query_int(f"status {self._alias} length")
        return PlaybackStatus(mode=mode, position_ms=pos, length_ms=length)

    def _clamp_ms(self, ms: int) -> int:
        if self._length_ms > 0:
            return max(0, min(self._length_ms, int(ms)))
        return max(0, int(ms))

    def _query_int(self, command: str) -> int:
        raw = self._send(command)
        try:
            return max(0, int(raw))
        except ValueError:
            return 0

    def _send(self, command: str) -> str:
        buf = ctypes.create_unicode_buffer(512)
        err = self._winmm.mciSendStringW(command, buf, len(buf), 0)
        if err != 0:
            err_buf = ctypes.create_unicode_buffer(512)
            self._winmm.mciGetErrorStringW(err, err_buf, len(err_buf))
            detail = err_buf.value.strip() or f"MCI 오류 코드 {err}"
            raise AudioEngineError(detail)
        return buf.value.strip()

