"""48kHz RVC(Applio) 학습·추론 브리지 및 한국어 남성 성우(Edge-TTS) 대본 파이프라인."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Sequence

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
from apps.voice_changer.vc_engine import build_speech_envelope_mask, estimate_median_f0_hz

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
APPLIO_DIR = PROJECT_ROOT / "tools" / "applio"
APPLIO_PYTHON = APPLIO_DIR / ".venv" / "Scripts" / "python.exe"
APPLIO_CORE = APPLIO_DIR / "core.py"
RVC_MODELS_DIR = Path(__file__).resolve().parent / "rvc_models"
RVC_DATASETS_DIR = Path(__file__).resolve().parent / "rvc_datasets"

KOREAN_MALE_VOICES: list[tuple[str, str]] = [
    ("ko-KR-InJoonNeural", "인준 (한국어 남성 · 차분한 강의/해설 톤 — 추천)"),
    ("ko-KR-HyunsuMultilingualNeural", "현수 (한국어 남성 · 자연스러운 설명 톤)"),
]

_ENV_STATUS_CACHE: dict | None = None


def sanitize_model_name(name: str) -> str:
    """RVC 모델 이름을 파일 시스템/CLI에 안전한 영문·숫자·밑줄 형태로 정리합니다."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
    return cleaned or "my_voice"


def get_rvc_environment_status(*, refresh: bool = False) -> dict:
    """격리된 Applio 가상환경 및 CUDA GPU(RTX 5060 Ti 등) 준비 상태를 확인합니다."""
    global _ENV_STATUS_CACHE
    if _ENV_STATUS_CACHE is not None and not refresh:
        return dict(_ENV_STATUS_CACHE)

    status = {
        "installed": APPLIO_CORE.exists() and APPLIO_PYTHON.exists(),
        "cuda_available": False,
        "gpu_name": "",
        "torch_version": "",
        "detail": "",
    }
    if not status["installed"]:
        status["detail"] = "Applio 48kHz RVC 엔진이 설치되어 있지 않습니다."
        _ENV_STATUS_CACHE = status
        return dict(status)

    probe_code = "\n".join(
        [
            "import json, torch",
            "ok = False",
            "gpu = ''",
            "if torch.cuda.is_available():",
            "    x = torch.ones(4, device='cuda') + 1",
            "    ok = (float(x.sum().item()) == 8.0)",
            "    gpu = torch.cuda.get_device_name(0)",
            "print(json.dumps({'cuda': ok, 'gpu': gpu, 'torch': torch.__version__}))",
        ]
    )
    try:
        proc = subprocess.run(
            [str(APPLIO_PYTHON), "-c", probe_code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            creationflags=NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            import json

            line = proc.stdout.strip().splitlines()[-1]
            info = json.loads(line)
            status["cuda_available"] = bool(info.get("cuda"))
            status["gpu_name"] = str(info.get("gpu") or "")
            status["torch_version"] = str(info.get("torch") or "")
            if status["cuda_available"]:
                status["detail"] = (
                    f"48kHz RVC 준비 완료 · GPU 가속 활성화 ({status['gpu_name']}, PyTorch {status['torch_version']})"
                )
            else:
                status["detail"] = f"48kHz RVC 준비 완료 · CPU 모드 (PyTorch {status['torch_version']})"
        else:
            status["detail"] = f"Applio 환경 점검 오류: {(proc.stderr or proc.stdout).strip()[-200:]}"
    except Exception as exc:
        status["detail"] = f"Applio 환경 점검 실패: {exc}"

    _ENV_STATUS_CACHE = status
    return dict(status)


def list_trained_rvc_models(
    *,
    models_dir: Path | None = None,
    applio_logs_dir: Path | None = None,
) -> list[dict]:
    """학습 완료된 RVC 모델(.pth + .index) 목록을 탐색해 반환합니다."""
    search_roots = [
        models_dir or RVC_MODELS_DIR,
        applio_logs_dir or (APPLIO_DIR / "logs"),
    ]
    found: list[dict] = []
    seen_resolved: set[Path] = set()

    for root in search_roots:
        if not root.exists():
            continue
        for pth in sorted(root.rglob("*.pth")):
            name_upper = pth.name.upper()
            # 학습 중간 체크포인트(G_*.pth, D_*.pth) 제외
            if name_upper.startswith("G_") or name_upper.startswith("D_"):
                continue
            resolved = pth.resolve()
            if resolved in seen_resolved:
                continue
            seen_resolved.add(resolved)

            index_candidates = sorted(pth.parent.glob("*.index"))
            index_path = index_candidates[0] if index_candidates else None
            size_mb = round(pth.stat().st_size / (1024 * 1024), 1)
            display_name = pth.stem
            if pth.parent != root and pth.parent.name not in ("logs", "rvc_models"):
                display_name = f"{pth.parent.name} ({pth.name})"

            found.append(
                {
                    "name": display_name,
                    "model_dir": pth.parent,
                    "pth_path": pth,
                    "index_path": index_path,
                    "size_mb": size_mb,
                }
            )
    return found


def build_infer_command(
    input_wav: Path | str,
    output_wav: Path | str,
    pth_path: Path | str,
    index_path: Path | str | None = None,
    *,
    pitch: int = 0,
    index_rate: float = 0.85,
    protect: float = 0.33,
    volume_envelope: float = 0.85,
    f0_method: str = "rmvpe",
    embedder_model: str = "contentvec",
    formant_timbre: float = 1.0,
    formant_qfrency: float = 1.0,
    python_exe: Path | None = None,
    core_py: Path | None = None,
) -> list[str]:
    """Applio core.py infer CLI 실행 명령어 리스트를 생성합니다."""
    cmd = [
        str(python_exe or APPLIO_PYTHON),
        str(core_py or APPLIO_CORE),
        "infer",
        "--input-path",
        str(input_wav),
        "--output-path",
        str(output_wav),
        "--pth-path",
        str(pth_path),
        "--index-path",
        str(index_path) if index_path else "",
        "--pitch",
        str(int(max(-24, min(24, pitch)))),
        "--index-rate",
        f"{max(0.0, min(1.0, float(index_rate))):.2f}",
        "--volume-envelope",
        f"{max(0.0, min(1.0, float(volume_envelope))):.2f}",
        "--protect",
        f"{max(0.0, min(0.5, float(protect))):.2f}",
        "--f0-method",
        f0_method,
        "--export-format",
        "WAV",
        "--embedder-model",
        embedder_model,
    ]
    if abs(float(formant_timbre) - 1.0) >= 0.01 or abs(float(formant_qfrency) - 1.0) >= 0.01:
        cmd.extend(
            [
                "--formant-shifting",
                "--formant-qfrency",
                f"{max(0.5, min(2.0, float(formant_qfrency))):.2f}",
                "--formant-timbre",
                f"{max(0.5, min(2.0, float(formant_timbre))):.2f}",
            ]
        )
    return cmd


def estimate_model_target_f0_hz(pth_path: Path | str, *, default_hz: float = 145.0) -> float:
    """학습된 RVC 모델 화자의 실제 평균 기본 주파수(F0, Hz)를 메타파일 또는 데이터셋에서 추정합니다."""
    pth = Path(pth_path)
    meta_path = pth.parent / "voice_meta.json"
    if meta_path.exists():
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            val = float(data.get("target_f0_hz", 0.0))
            if 70.0 <= val <= 350.0:
                return val
        except Exception:
            pass

    model_key = pth.parent.name if pth.parent.name not in ("logs", "rvc_models") else pth.stem
    ds_dir = RVC_DATASETS_DIR / model_key
    wavs = sorted(ds_dir.glob("*.wav"))[:3] if ds_dir.exists() else []
    estimates: list[float] = []
    for w in wavs:
        try:
            f0 = estimate_median_f0_hz(w)
            if 70.0 <= f0 <= 350.0:
                estimates.append(f0)
        except Exception:
            continue

    target = float(np.median(estimates)) if estimates else default_hz
    if estimates:
        try:
            meta_path.write_text(
                json.dumps({"target_f0_hz": round(target, 1)}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass
    return target


def _run_applio_cmd(
    cmd: list[str],
    *,
    status_cb: Callable[[str], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
    line_cb: Callable[[str], None] | None = None,
) -> str:
    """Applio CLI 서브프로세스를 실행하고 출력을 실시간으로 전달합니다."""
    env = os.environ.copy()
    env.pop("PYTHONHASHSEED", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["APPLIO_CONFIG_DIR"] = str(APPLIO_DIR / "config")
    env["APPLIO_LOGS_DIR"] = str(APPLIO_DIR / "logs")

    proc = subprocess.Popen(
        cmd,
        cwd=str(APPLIO_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=NO_WINDOW,
    )
    output_lines: list[str] = []
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.strip()
        if not line:
            continue
        output_lines.append(line)
        if log_cb:
            log_cb(line)
        if line_cb:
            line_cb(line)
        if status_cb and len(line) < 160 and not line.startswith("WARNING"):
            status_cb(line)

    ret = proc.wait()
    joined = "\n".join(output_lines[-25:])
    if ret != 0:
        raise RuntimeError(f"Applio RVC 실행 오류 (exit={ret}):\n{joined}")
    return joined


def ensure_applio_prerequisites(
    *,
    status_cb: Callable[[str], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> None:
    """Applio 학습/추론에 필요한 기본 사전학습 모델(RMVPE, ContentVec, HiFi-GAN 48k)을 1회 자동 다운로드합니다."""
    if not APPLIO_PYTHON.exists() or not APPLIO_CORE.exists():
        raise RuntimeError("Applio 48kHz RVC 환경이 설치되어 있지 않습니다.")

    rmvpe = APPLIO_DIR / "rvc" / "models" / "predictors" / "rmvpe.pt"
    contentvec = APPLIO_DIR / "rvc" / "models" / "embedders" / "contentvec" / "pytorch_model.bin"
    hifigan_g = APPLIO_DIR / "rvc" / "models" / "pretraineds" / "hifi-gan" / "f0G48k.pth"
    if rmvpe.exists() and contentvec.exists() and hifigan_g.exists():
        return

    if status_cb:
        status_cb("48kHz RVC 기본 모델(RMVPE · ContentVec · HiFi-GAN) 최초 1회 다운로드 중...")
    cmd = [
        str(APPLIO_PYTHON),
        str(APPLIO_CORE),
        "prerequisites",
        "--pretraineds-hifigan",
        "--models",
        "--no-exe",
    ]
    _run_applio_cmd(cmd, status_cb=status_cb, log_cb=log_cb)


def prepare_training_dataset(
    source_files: Sequence[Path | str],
    dataset_dir: Path,
    *,
    sample_rate: int = 48000,
    status_cb: Callable[[str], None] | None = None,
) -> tuple[Path, float]:
    """과거 강의 MP4/WAV 파일들을 48kHz 깨끗한 모노 WAV 학습 데이터셋으로 추출·정리합니다."""
    valid_sources = [Path(p) for p in source_files if Path(p).exists()]
    if not valid_sources:
        raise ValueError("학습에 사용할 내 목소리 영상 또는 음성 파일을 1개 이상 추가해 주세요.")

    if dataset_dir.exists():
        shutil.rmtree(dataset_dir, ignore_errors=True)
    dataset_dir.mkdir(parents=True, exist_ok=True)

    total_sec = 0.0
    for idx, src in enumerate(valid_sources):
        if status_cb:
            status_cb(f"48kHz 학습 데이터 추출 중 ({idx + 1}/{len(valid_sources)}): {src.name}")
        out_wav = dataset_dir / f"sample_{idx:03d}.wav"
        extract_audio_to_wav(src, out_wav, sample_rate=sample_rate, normalize=True)
        try:
            total_sec += get_audio_duration_sec(out_wav)
        except Exception:
            pass
    return dataset_dir, total_sec


def train_rvc_model(
    model_name: str,
    source_files: Sequence[Path | str],
    *,
    total_epoch: int = 150,
    batch_size: int = 8,
    sample_rate: int = 48000,
    save_every_epoch: int = 25,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[Path, Path | None]:
    """과거 강의 영상/음성으로 전용 48kHz RVC 내 목소리 모델(.pth + .index)을 원클릭 학습합니다."""
    safe_name = sanitize_model_name(model_name)
    env_info = get_rvc_environment_status()
    if not env_info["installed"]:
        raise RuntimeError(env_info["detail"])

    gpu_arg = "0" if env_info["cuda_available"] else "-"
    cpu_cores = max(2, min(8, (os.cpu_count() or 4) // 2))

    if progress_cb:
        progress_cb(3, 100)
    ensure_applio_prerequisites(status_cb=status_cb, log_cb=log_cb)

    if progress_cb:
        progress_cb(12, 100)
    dataset_dir = RVC_DATASETS_DIR / safe_name
    dataset_dir, total_sec = prepare_training_dataset(
        source_files,
        dataset_dir,
        sample_rate=sample_rate,
        status_cb=status_cb,
    )
    if log_cb:
        log_cb(f"[데이터셋 준비 완료] 총 {total_sec / 60.0:.1f}분 ({len(source_files)}개 파일) @ {sample_rate}Hz")

    if progress_cb:
        progress_cb(25, 100)
    if status_cb:
        status_cb("1/4 단계: 48kHz 오디오 자동 분할 및 전처리 중...")
    _run_applio_cmd(
        [
            str(APPLIO_PYTHON),
            str(APPLIO_CORE),
            "preprocess",
            "--model-name",
            safe_name,
            "--dataset-path",
            str(dataset_dir),
            "--sample-rate",
            str(sample_rate),
            "--cpu-cores",
            str(cpu_cores),
            "--cut-preprocess",
            "Automatic",
            "--normalization-mode",
            "post",
        ],
        status_cb=status_cb,
        log_cb=log_cb,
    )

    if progress_cb:
        progress_cb(38, 100)
    if status_cb:
        status_cb("2/4 단계: RMVPE 피치 및 ContentVec 음성 특징 추출 중...")
    _run_applio_cmd(
        [
            str(APPLIO_PYTHON),
            str(APPLIO_CORE),
            "extract",
            "--model-name",
            safe_name,
            "--f0-method",
            "rmvpe",
            "--cpu-cores",
            str(cpu_cores),
            "--gpu",
            gpu_arg,
            "--sample-rate",
            str(sample_rate),
            "--embedder-model",
            "contentvec",
        ],
        status_cb=status_cb,
        log_cb=log_cb,
    )

    if progress_cb:
        progress_cb(50, 100)
    if status_cb:
        status_cb(
            f"3/4 단계: 48kHz RVC 신경망 학습 시작 (총 {total_epoch} 에포크 · "
            f"{env_info['gpu_name'] or 'CPU'})..."
        )

    epoch_re = re.compile(r"Epoch\s*[:=]?\s*(\d+)", re.IGNORECASE)

    def _on_train_line(line: str) -> None:
        m = epoch_re.search(line)
        if m and progress_cb:
            ep = int(m.group(1))
            pct = 50 + int(44 * min(1.0, ep / max(1, total_epoch)))
            progress_cb(pct, 100)
            if status_cb:
                status_cb(f"3/4 단계: 48kHz RVC 학습 진행 중 — Epoch {ep}/{total_epoch}")

    _run_applio_cmd(
        [
            str(APPLIO_PYTHON),
            str(APPLIO_CORE),
            "train",
            "--model-name",
            safe_name,
            "--save-every-epoch",
            str(max(1, min(100, save_every_epoch))),
            "--save-only-latest",
            "--save-every-weights",
            "--total-epoch",
            str(total_epoch),
            "--sample-rate",
            str(sample_rate),
            "--batch-size",
            str(batch_size),
            "--gpu",
            gpu_arg,
            "--pretrained",
            "--index-algorithm",
            "Auto",
        ],
        log_cb=log_cb,
        line_cb=_on_train_line,
    )

    if progress_cb:
        progress_cb(95, 100)
    if status_cb:
        status_cb("4/4 단계: 학습된 모델(.pth · .index) 정리 및 등록 중...")

    applio_model_dir = APPLIO_DIR / "logs" / safe_name
    pth_candidates = [
        p
        for p in sorted(applio_model_dir.glob("*.pth"), key=lambda x: x.stat().st_mtime, reverse=True)
        if not p.name.upper().startswith(("G_", "D_"))
    ]
    if not pth_candidates:
        raise RuntimeError(f"학습은 종료되었으나 최종 .pth 모델 파일을 찾을 수 없습니다: {applio_model_dir}")

    src_pth = pth_candidates[0]
    index_candidates = sorted(applio_model_dir.glob("*.index"), key=lambda x: x.stat().st_mtime, reverse=True)
    src_index = index_candidates[0] if index_candidates else None

    target_dir = RVC_MODELS_DIR / safe_name
    target_dir.mkdir(parents=True, exist_ok=True)
    dst_pth = target_dir / f"{safe_name}.pth"
    shutil.copy2(src_pth, dst_pth)

    dst_index: Path | None = None
    if src_index is not None:
        dst_index = target_dir / src_index.name
        shutil.copy2(src_index, dst_index)

    if progress_cb:
        progress_cb(100, 100)
    return dst_pth, dst_index


def infer_rvc_audio(
    input_wav: Path | str,
    output_wav: Path | str,
    pth_path: Path | str,
    index_path: Path | str | None = None,
    *,
    pitch: int = 0,
    index_rate: float = 0.85,
    protect: float = 0.33,
    volume_envelope: float = 0.85,
    f0_method: str = "rmvpe",
    formant_timbre: float = 1.0,
    formant_qfrency: float = 1.0,
    status_cb: Callable[[str], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """학습된 48kHz RVC 모델로 단일 WAV 오디오를 내 목소리로 고음질 변환합니다."""
    ensure_applio_prerequisites(status_cb=status_cb, log_cb=log_cb)
    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)

    cmd = build_infer_command(
        input_wav,
        out,
        pth_path,
        index_path,
        pitch=pitch,
        index_rate=index_rate,
        protect=protect,
        volume_envelope=volume_envelope,
        f0_method=f0_method,
        formant_timbre=formant_timbre,
        formant_qfrency=formant_qfrency,
    )
    if status_cb:
        idx_note = f"인덱스 {index_rate:.2f}" if index_path else "인덱스 없음"
        status_cb(f"48kHz RVC 내 목소리 추론 중 (피치 {pitch:+d}반음, {idx_note}, 포먼트 {formant_timbre:.2f})...")
    _run_applio_cmd(cmd, status_cb=status_cb, log_cb=log_cb)

    if not out.exists():
        raise RuntimeError(f"RVC 변환 출력 파일이 생성되지 않았습니다: {out}")
    return out


def synthesize_korean_male_tts(
    script_text: str,
    output_wav: Path | str,
    *,
    voice: str = "ko-KR-InJoonNeural",
    rate: str = "+0%",
    pitch: str = "+0Hz",
    sample_rate: int = 48000,
    status_cb: Callable[[str], None] | None = None,
) -> Path:
    """대본 텍스트를 자연스러운 한국어 남성 AI 성우(Edge-TTS) 48kHz WAV로 합성합니다."""
    cleaned = script_text.strip()
    if not cleaned:
        raise ValueError("변환할 강의 대본 텍스트를 입력해 주세요.")

    import edge_tts

    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)

    if status_cb:
        status_cb(f"한국어 남성 성우({voice})로 대본 음성 생성 중...")

    with tempfile.TemporaryDirectory(prefix="edge_tts_") as td:
        tmp_mp3 = Path(td) / "narrator.mp3"

        async def _generate() -> None:
            comm = edge_tts.Communicate(cleaned, voice=voice, rate=rate, pitch=pitch)
            await comm.save(str(tmp_mp3))

        asyncio.run(_generate())
        if not tmp_mp3.exists() or tmp_mp3.stat().st_size == 0:
            raise RuntimeError("Edge-TTS 음성 합성에 실패했습니다. 인터넷 연결을 확인해 주세요.")

        return extract_audio_to_wav(tmp_mp3, out, sample_rate=sample_rate, normalize=False)


def _apply_vad_breath_gate_wav(wav_path: Path, out_wav: Path) -> Path:
    """WAV 파일에 문장 간 거친 들숨(숨소리)을 줄이는 VAD 게이트를 적용합니다."""
    y, sr = sf.read(str(wav_path), dtype="float32")
    if y.ndim > 1:
        y = np.mean(y, axis=1)
    if y.size > sr // 4:
        mask = build_speech_envelope_mask(y, sr=sr, floor_gain=0.05)
        y = (y * mask).astype(np.float32)
    sf.write(str(out_wav), y, sr, subtype="PCM_16")
    return out_wav


def script_to_my_voice_rvc(
    script_text: str,
    pth_path: Path | str,
    index_path: Path | str | None,
    output_path: Path | str,
    *,
    narrator_voice: str = "ko-KR-InJoonNeural",
    rate: str = "+0%",
    pitch_shift: int = 0,
    index_rate: float = 0.85,
    protect: float = 0.33,
    formant_timbre: float = 1.0,
    studio_eq: bool = True,
    background_video: Path | str | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """대본 → 한국어 남성 성우(Edge-TTS) → 48kHz RVC 내 목소리 → 스튜디오 EQ (선택: MP4 합성)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="script_rvc_") as td:
        work = Path(td)
        if progress_cb:
            progress_cb(10, 100)
        tts_wav = synthesize_korean_male_tts(
            script_text,
            work / "male_tts.wav",
            voice=narrator_voice,
            rate=rate,
            sample_rate=48000,
            status_cb=status_cb,
        )

        if progress_cb:
            progress_cb(35, 100)
        rvc_wav = infer_rvc_audio(
            tts_wav,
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
            progress_cb(80, 100)
        final_wav = rvc_wav
        if studio_eq:
            if status_cb:
                status_cb("방송용 스튜디오 EQ 및 유튜브 표준 음량(-14 LUFS) 적용 중...")
            final_wav = apply_studio_postprocess(rvc_wav, work / "studio_48k.wav", sample_rate=48000)

        bg = Path(background_video) if background_video else None
        if bg and bg.exists() and out.suffix.lower() in VIDEO_EXTENSIONS:
            if status_cb:
                status_cb("배경 MP4 영상에 새 내 목소리 오디오를 무손실 합성하는 중...")
            mux_audio_with_video(bg, final_wav, out)
        else:
            if out.suffix.lower() != ".wav":
                out = out.with_suffix(".wav")
            shutil.copy2(final_wav, out)

    if progress_cb:
        progress_cb(100, 100)
    return out


def convert_media_with_rvc(
    source_media: Path | str,
    pth_path: Path | str,
    index_path: Path | str | None,
    output_path: Path | str,
    *,
    pitch_mode: str = "auto",  # "auto" | integer string like "0", "-5", "-6"
    index_rate: float = 0.85,
    protect: float = 0.33,
    formant_timbre: float = 1.0,
    remove_breath: bool = True,
    studio_eq: bool = True,
    preview_sec: float | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """기존 MP4/오디오 → 48kHz RVC 내 목소리 변환 → 스튜디오 EQ → MP4 무손실 재합성."""
    src = Path(source_media)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    is_video = src.suffix.lower() in VIDEO_EXTENSIONS

    with tempfile.TemporaryDirectory(prefix="media_rvc_") as td:
        work = Path(td)
        if status_cb:
            status_cb("원본 미디어에서 48kHz 고음질 오디오를 추출하는 중...")
        if progress_cb:
            progress_cb(10, 100)

        src_wav = extract_audio_to_wav(
            src,
            work / "source_48k.wav",
            sample_rate=48000,
            duration_sec=preview_sec,
            normalize=True,
        )

        # 피치 결정: "auto"일 때 모델 학습 화자의 실제 평균 음높이(F0)에 맞춰 자동 계산
        if pitch_mode == "auto":
            try:
                target_f0 = estimate_model_target_f0_hz(pth_path)
                src_f0 = estimate_median_f0_hz(src_wav)
                pitch_shift = int(round(12.0 * np.log2(max(75.0, target_f0) / max(75.0, src_f0))))
                pitch_shift = max(-12, min(12, pitch_shift))
            except Exception:
                pitch_shift = -5
        else:
            try:
                pitch_shift = int(pitch_mode)
            except ValueError:
                pitch_shift = 0

        infer_input = src_wav
        if remove_breath:
            if status_cb:
                status_cb("원본 들숨(숨소리) 구간을 부드럽게 정리하는 중...")
            infer_input = _apply_vad_breath_gate_wav(src_wav, work / "source_clean_48k.wav")

        if progress_cb:
            progress_cb(25, 100)
        rvc_wav = infer_rvc_audio(
            infer_input,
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
            progress_cb(78, 100)
        final_wav = rvc_wav
        if remove_breath:
            final_wav = _apply_vad_breath_gate_wav(rvc_wav, work / "rvc_clean_48k.wav")

        if studio_eq:
            if status_cb:
                status_cb("방송용 스튜디오 EQ 및 유튜브 표준 음량(-14 LUFS) 적용 중...")
            final_wav = apply_studio_postprocess(final_wav, work / "studio_48k.wav", sample_rate=48000)

        if progress_cb:
            progress_cb(92, 100)
        if is_video and out.suffix.lower() in VIDEO_EXTENSIONS:
            if status_cb:
                status_cb("원본 화질 그대로 새 48kHz 내 목소리 오디오를 MP4에 재합성하는 중...")
            mux_audio_with_video(src, final_wav, out, duration_sec=preview_sec)
        else:
            if out.suffix.lower() != ".wav":
                out = out.with_suffix(".wav")
            shutil.copy2(final_wav, out)

    if progress_cb:
        progress_cb(100, 100)
    return out
