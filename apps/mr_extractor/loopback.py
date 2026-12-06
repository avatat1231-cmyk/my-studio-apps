"""Windows WASAPI 루프백(PC 스피커 출력 소리) 디지털 고음질 녹음 모듈."""

from __future__ import annotations

import math
import struct
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class LoopbackDeviceInfo:
    index: int
    name: str
    channels: int
    sample_rate: int
    is_default: bool = False


def list_wasapi_loopback_devices() -> list[LoopbackDeviceInfo]:
    """Windows WASAPI 루프백(스피커 출력 캡처) 장치 목록을 반환합니다."""
    import pyaudiowpatch as pyaudio

    devices: list[LoopbackDeviceInfo] = []
    pa = pyaudio.PyAudio()
    try:
        default_idx = -1
        try:
            default_dev = pa.get_default_wasapi_loopback()
            default_idx = int(default_dev["index"])
        except Exception:
            pass

        for dev in pa.get_loopback_device_info_generator():
            idx = int(dev["index"])
            devices.append(
                LoopbackDeviceInfo(
                    index=idx,
                    name=str(dev["name"]),
                    channels=max(1, min(2, int(dev.get("maxInputChannels", 2) or 2))),
                    sample_rate=int(round(float(dev.get("defaultSampleRate", 48000.0) or 48000.0))),
                    is_default=(idx == default_idx),
                )
            )
    finally:
        pa.terminate()
    # 기본 장치를 맨 위로 정렬
    devices.sort(key=lambda d: (0 if d.is_default else 1, d.name))
    return devices


def compute_pcm16_rms_level(data: bytes) -> int:
    """16비트 PCM 바이트 청크에서 0~100 범위의 실시간 음량 레벨을 계산합니다."""
    if not data or len(data) < 4:
        return 0
    count = len(data) // 2
    samples = struct.unpack(f"<{count}h", data[: count * 2])
    mean_sq = sum(s * s for s in samples) / max(1, count)
    rms = math.sqrt(mean_sq) / 32768.0
    return max(0, min(100, int(round(min(1.0, rms * 3.5) * 100))))


class WasapiLoopbackRecorder:
    """백그라운드 스레드에서 Windows 스피커 출력 소리를 무손실 WAV로 녹음합니다."""

    def __init__(self) -> None:
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._error: str = ""
        self._output_path: Path | None = None
        self._started_at: float = 0.0

    @property
    def is_recording(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def last_error(self) -> str:
        return self._error

    def start(
        self,
        output_wav: Path | str,
        *,
        device_index: int | None = None,
        on_level: Callable[[int, float], None] | None = None,
    ) -> None:
        if self.is_recording:
            raise RuntimeError("이미 PC 소리 녹음이 진행 중입니다.")
        out = Path(output_wav)
        out.parent.mkdir(parents=True, exist_ok=True)
        self._output_path = out
        self._error = ""
        self._stop_evt.clear()
        self._started_at = time.monotonic()

        self._thread = threading.Thread(
            target=self._record_loop,
            args=(out, device_index, on_level),
            daemon=True,
        )
        self._thread.start()

    def _record_loop(
        self,
        output_wav: Path,
        device_index: int | None,
        on_level: Callable[[int, float], None] | None,
    ) -> None:
        import pyaudiowpatch as pyaudio

        pa = pyaudio.PyAudio()
        stream = None
        wf = None
        try:
            if device_index is not None and device_index >= 0:
                dev = pa.get_device_info_by_index(int(device_index))
            else:
                dev = pa.get_default_wasapi_loopback()

            channels = max(1, min(2, int(dev.get("maxInputChannels", 2) or 2)))
            rate = int(round(float(dev.get("defaultSampleRate", 48000.0) or 48000.0)))
            frames_per_buf = 1024

            wf = wave.open(str(output_wav), "wb")
            wf.setnchannels(channels)
            wf.setsampwidth(pa.get_sample_size(pyaudio.paInt16))
            wf.setframerate(rate)

            stream = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                frames_per_buffer=frames_per_buf,
                input=True,
                input_device_index=int(dev["index"]),
            )

            while not self._stop_evt.is_set():
                # 소리 재생이 잠시 멈춘 무음 구간에서도 stop 요청에 즉시 반응하도록 read
                chunk = stream.read(frames_per_buf, exception_on_overflow=False)
                wf.writeframes(chunk)
                if on_level:
                    elapsed = time.monotonic() - self._started_at
                    on_level(compute_pcm16_rms_level(chunk), elapsed)
        except Exception as exc:
            self._error = str(exc)
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if wf is not None:
                try:
                    wf.close()
                except Exception:
                    pass
            pa.terminate()

    def stop(self) -> Path | None:
        self._stop_evt.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        if self._error:
            raise RuntimeError(f"PC 소리 녹음 오류: {self._error}")
        return self._output_path
