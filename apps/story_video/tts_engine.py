"""오디오북 음성(TTS) 합성 엔진. Windows 내장 WinRT 한국어 음성(Heami) 기반."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Callable, Protocol

# Windows에서 콘솔 창 깜빡임을 원천 차단하는 플래그
NO_WINDOW_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


VOICE_OPTIONS: dict[str, dict[str, str]] = {
    "male_injoon": {
        "id": "male_injoon",
        "name": "남성 (인준 - 차분하고 신뢰감 있는 내레이션) [추천]",
        "voice": "ko-KR-InJoonNeural",
        "gender": "male",
        "engine": "edge",
    },
    "female_sunhi": {
        "id": "female_sunhi",
        "name": "여성 (선희 - 맑고 생생한 성우 내레이션) [추천]",
        "voice": "ko-KR-SunHiNeural",
        "gender": "female",
        "engine": "edge",
    },
    "male_hyunsu": {
        "id": "male_hyunsu",
        "name": "남성 (현수 - 다국어 지적 톤)",
        "voice": "ko-KR-HyunsuMultilingualNeural",
        "gender": "male",
        "engine": "edge",
    },
    "female_heami": {
        "id": "female_heami",
        "name": "여성 (혜미 - Windows 내장 기본 오프라인)",
        "voice": "ko-KR",
        "gender": "female",
        "engine": "winrt",
    },
}


class TtsEngine(Protocol):
    """TTS 엔진 인터페이스."""

    def synthesize(self, text: str, output_wav: Path) -> float:
        """단일 텍스트를 WAV 파일로 합성하고 재생 시간(초)을 반환합니다."""
        ...

    def synthesize_batch(
        self,
        items: list[tuple[str, Path]],
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[float]:
        """여러 텍스트를 배치로 일괄 합성하고 각 파일의 재생 시간(초) 목록을 반환합니다."""
        ...


def get_wav_duration(wav_path: Path) -> float:
    """WAV 파일의 정확한 재생 시간(초)을 반환합니다."""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate <= 0:
                return 0.0
            return round(frames / float(rate), 3)
    except Exception:
        return 0.0


def merge_wav_files(source_wavs: list[Path], output_wav: Path) -> float:
    """여러 WAV 파일을 하나의 통음성 WAV 파일로 병합하고 총 재생 시간(초)을 반환합니다."""
    if not source_wavs:
        raise ValueError("병합할 WAV 파일 목록이 비어 있습니다.")

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    first_wav = source_wavs[0]

    with wave.open(str(first_wav), "rb") as first:
        params = first.getparams()

    with wave.open(str(output_wav), "wb") as out_wf:
        out_wf.setparams(params)
        for p in source_wavs:
            if not p.is_file():
                continue
            with wave.open(str(p), "rb") as in_wf:
                out_wf.writeframes(in_wf.readframes(in_wf.getnframes()))

    return get_wav_duration(output_wav)


_BATCH_PS_TEMPLATE = """param([string]$manifestPath, [string]$voiceLang)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod
} | Select-Object -First 1

[Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media, ContentType = WindowsRuntime] > $null
$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {
    $_.Language -like "$voiceLang*"
} | Select-Object -First 1
if ($voice) {
    $synth.Voice = $voice
}

$asTaskStream = $asTaskGeneric.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
$asTaskUint = $asTaskGeneric.MakeGenericMethod([uint32])

$rawJson = [System.IO.File]::ReadAllText($manifestPath, [System.Text.Encoding]::UTF8)
$items = $rawJson | ConvertFrom-Json

for ($i = 0; $i -lt $items.Count; $i++) {
    $item = $items[$i]
    $outDir = [System.IO.Path]::GetDirectoryName($item.out)
    if (-not [System.IO.Directory]::Exists($outDir)) {
        [System.IO.Directory]::CreateDirectory($outDir) > $null
    }

    try {
        $op = $synth.SynthesizeTextToStreamAsync($item.text)
        $tStream = $asTaskStream.Invoke($null, @($op))
        $tStream.Wait()
        $stream = $tStream.Result

        $reader = New-Object Windows.Storage.Streams.DataReader($stream)
        $tUint = $asTaskUint.Invoke($null, @($reader.LoadAsync($stream.Size)))
        $tUint.Wait()

        $bytes = New-Object byte[] $stream.Size
        $reader.ReadBytes($bytes)
        $reader.Dispose()
        $stream.Dispose()

        [System.IO.File]::WriteAllBytes($item.out, $bytes)
        [Console]::WriteLine("PROGRESS:" + ($i + 1) + ":" + $items.Count)
    } catch {
        [Console]::Error.WriteLine("ERROR:" + ($i + 1) + ":" + $_.Exception.Message)
    }
}
$synth.Dispose()
"""


class WindowsWinRTTts:
    """Windows 10/11 내장 WinRT 음성 합성기 (한국어 Heami 음성).

    창 깜빡임 없이 완전히 백그라운드(CREATE_NO_WINDOW)에서 배치 합성합니다.
    """

    def __init__(self, voice_lang_prefix: str = "ko") -> None:
        self.voice_lang_prefix = voice_lang_prefix

    def synthesize(self, text: str, output_wav: Path) -> float:
        """단일 문장 합성 (단일 호출용)."""
        clean_text = text.strip()
        if not clean_text:
            raise ValueError("합성할 텍스트가 비어 있습니다.")

        durations = self.synthesize_batch([(clean_text, output_wav)])
        return durations[0] if durations else 0.0

    def synthesize_batch(
        self,
        items: list[tuple[str, Path]],
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[float]:
        """여러 문장을 단 한 번의 백그라운드 프로세스로 일괄 합성합니다 (검은 창 깜빡임 0%)."""
        if not items:
            return []

        manifest_data = [
            {"text": text.strip(), "out": str(path.resolve())}
            for text, path in items
            if text.strip()
        ]
        if not manifest_data:
            return [0.0] * len(items)

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", encoding="utf-8", delete=False
        ) as jf:
            json.dump(manifest_data, jf, ensure_ascii=False)
            json_path = Path(jf.name)

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".ps1", encoding="utf-8", delete=False
        ) as pf:
            pf.write(_BATCH_PS_TEMPLATE)
            ps1_path = Path(pf.name)

        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ps1_path),
                "-manifestPath",
                str(json_path),
                "-voiceLang",
                self.voice_lang_prefix,
            ]

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                creationflags=NO_WINDOW_FLAGS,
            )

            # 실시간으로 진행률 감지하여 UI 업데이트
            if proc.stdout:
                for line in proc.stdout:
                    line = line.strip()
                    if line.startswith("PROGRESS:"):
                        parts = line.split(":")
                        if len(parts) >= 3:
                            current = int(parts[1])
                            total = int(parts[2])
                            idx = current - 1
                            item_text = items[idx][0] if 0 <= idx < len(items) else ""
                            if on_progress:
                                on_progress(current, total, item_text)

            _, stderr = proc.communicate()
            if proc.returncode != 0:
                err_msg = stderr.strip() if stderr else f"종료 코드 {proc.returncode}"
                raise RuntimeError(f"WinRT 배치 음성 합성 실패:\n{err_msg}")

        finally:
            try:
                json_path.unlink(missing_ok=True)
                ps1_path.unlink(missing_ok=True)
            except OSError:
                pass

        # 모든 파일의 재생 시간 계산
        return [get_wav_duration(path) for _, path in items]


class EdgeNeuralTts:
    """Microsoft Edge의 고품질 자연스러운 신경망(Neural) 음성 합성기.
    
    남성(InJoon, Hyunsu) 및 여성(SunHi) 목소리를 스튜디오 성우 품질로 합성합니다.
    네트워크 장애 시 내장 Windows WinRT로 무중단 자동 폴백됩니다.
    """

    def __init__(self, voice: str = "ko-KR-InJoonNeural") -> None:
        self.voice = voice
        self.fallback = WindowsWinRTTts()

    def synthesize(self, text: str, output_wav: Path) -> float:
        clean = text.strip()
        if not clean:
            raise ValueError("합성할 텍스트가 비어 있습니다.")
        durations = self.synthesize_batch([(clean, output_wav)])
        return durations[0] if durations else 0.0

    def synthesize_batch(
        self,
        items: list[tuple[str, Path]],
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[float]:
        try:
            return asyncio.run(self._synthesize_batch_async(items, on_progress))
        except Exception as exc:
            print(f"Edge TTS 합성 실패, Windows 내장 WinRT로 자동 전환: {exc}")
            return self.fallback.synthesize_batch(items, on_progress)

    async def _synthesize_batch_async(
        self,
        items: list[tuple[str, Path]],
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[float]:
        import edge_tts
        from apps.story_video.video_renderer import find_ffmpeg

        ffmpeg_exe = find_ffmpeg()
        total = len(items)
        sem = asyncio.Semaphore(6)  # 동시 6개 비동기 연결 병렬 가속
        completed_count = 0

        with tempfile.TemporaryDirectory() as tmp_dir:
            async def process_item(idx: int, text: str, out_wav: Path) -> tuple[int, float]:
                nonlocal completed_count
                out_wav.parent.mkdir(parents=True, exist_ok=True)
                clean_text = text.strip()
                tmp_mp3 = Path(tmp_dir) / f"temp_{idx:04d}.mp3"

                async with sem:
                    communicate = edge_tts.Communicate(clean_text, self.voice)
                    await communicate.save(str(tmp_mp3))

                # FFmpeg를 이용해 16bit PCM WAV로 변환
                if ffmpeg_exe and tmp_mp3.is_file() and tmp_mp3.stat().st_size > 100:
                    conv_cmd = [
                        ffmpeg_exe,
                        "-y",
                        "-i",
                        str(tmp_mp3.resolve()),
                        "-acodec",
                        "pcm_s16le",
                        "-ar",
                        "24000",
                        "-ac",
                        "1",
                        "-nostats",
                        "-loglevel",
                        "error",
                        str(out_wav.resolve()),
                    ]
                    subprocess.run(conv_cmd, check=True, creationflags=NO_WINDOW_FLAGS)
                else:
                    shutil.copyfile(tmp_mp3, out_wav)

                completed_count += 1
                if on_progress:
                    on_progress(completed_count, total, clean_text)

                return idx, get_wav_duration(out_wav)

            tasks = [process_item(idx, t, p) for idx, (t, p) in enumerate(items, start=1)]
            results = await asyncio.gather(*tasks)
            results.sort(key=lambda x: x[0])
            return [dur for _, dur in results]


class LocalVoiceCloningTts:
    """오픈소스 로컬 AI 음성 복제(F5-TTS) 엔진.
    
    사용자의 유튜브 영상에서 추출한 음성 샘플을 기반으로,
    내 컴퓨터에서 오프라인으로 대상 목소리를 복제하여 낭독합니다.
    """

    def __init__(
        self,
        ref_wav: Path | None = None,
        ref_text: str = "김소월 시인의 초혼에 대한 이야기입니다.",
    ) -> None:
        self.ref_wav = ref_wav or (Path.cwd() / "output" / "voice_samples" / "my_ref_8s.wav")
        self.ref_text = ref_text
        self.fallback = EdgeNeuralTts(voice="ko-KR-InJoonNeural")
        self._model = None

    def _get_model(self):
        if self._model is None:
            os.environ.setdefault("MPLCONFIGDIR", os.path.expanduser("~"))
            from f5_tts.api import F5TTS
            self._model = F5TTS(device="cpu")
        return self._model

    def synthesize(self, text: str, output_wav: Path) -> float:
        clean = text.strip()
        if not clean:
            raise ValueError("합성할 텍스트가 비어 있습니다.")
        durations = self.synthesize_batch([(clean, output_wav)])
        return durations[0] if durations else 0.0

    def synthesize_batch(
        self,
        items: list[tuple[str, Path]],
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[float]:
        if not self.ref_wav.is_file():
            print(f"참조 음성 파일({self.ref_wav})이 없어 Edge TTS로 자동 전환합니다.")
            return self.fallback.synthesize_batch(items, on_progress)

        durations: list[float] = []
        total = len(items)

        try:
            model = self._get_model()
            for idx, (text, out_wav) in enumerate(items, start=1):
                clean_text = text.strip()
                if on_progress:
                    on_progress(idx, total, f"[내 목소리 AI 복제 중 {idx}/{total}] {clean_text[:20]}...")

                out_wav.parent.mkdir(parents=True, exist_ok=True)
                model.infer(
                    ref_file=str(self.ref_wav.resolve()),
                    ref_text=self.ref_text,
                    gen_text=clean_text,
                    file_wave=str(out_wav.resolve()),
                    nfe_step=16,
                )
                dur = get_wav_duration(out_wav)
                durations.append(dur)
            return durations
        except Exception as exc:
            print(f"로컬 음성 복제 실패, Edge TTS로 자동 폴백: {exc}")
            return self.fallback.synthesize_batch(items, on_progress)


def create_tts_engine(voice_key: str = "male_injoon") -> TtsEngine:
    """지정한 voice_key에 부합하는 최적의 TTS 엔진을 생성합니다."""
    info = VOICE_OPTIONS.get(voice_key)
    if not info:
        info = VOICE_OPTIONS["male_injoon"]

    if info["engine"] == "local_f5":
        return LocalVoiceCloningTts()
    elif info["engine"] == "edge":
        return EdgeNeuralTts(voice=info["voice"])
    else:
        return WindowsWinRTTts()


class MockTtsEngine:
    """테스트용 가상 TTS 엔진 (간단한 무음 WAV 파일 생성)."""

    def __init__(self, duration_per_char: float = 0.05) -> None:
        self.duration_per_char = duration_per_char

    def synthesize(self, text: str, output_wav: Path) -> float:
        output_wav.parent.mkdir(parents=True, exist_ok=True)
        dur = max(0.5, len(text) * self.duration_per_char)
        framerate = 22050
        nframes = int(dur * framerate)

        with wave.open(str(output_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(framerate)
            wf.writeframes(b"\x00\x00" * nframes)

        return get_wav_duration(output_wav)

    def synthesize_batch(
        self,
        items: list[tuple[str, Path]],
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[float]:
        durations: list[float] = []
        total = len(items)
        for i, (text, path) in enumerate(items, start=1):
            dur = self.synthesize(text, path)
            durations.append(dur)
            if on_progress:
                on_progress(i, total, text)
        return durations
