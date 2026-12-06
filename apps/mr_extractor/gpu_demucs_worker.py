"""RTX 5060 Ti (CUDA) Demucs AI 음원 분리 워커 — 보컬 제거(MR) & 보컬 추출."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from demucs.apply import apply_model
from demucs.pretrained import get_model


def separate_wav(
    input_wav: Path,
    mr_wav: Path,
    *,
    vocals_wav: Path | None = None,
    model_name: str = "htdemucs",
    shifts: int = 1,
) -> None:
    device = "cuda" if torch.cuda.is_available() else "cpu"
    gpu_name = torch.cuda.get_device_name(0) if device == "cuda" else "CPU"
    print(f"STATUS:AI 모델({model_name}) 로드 중... ({gpu_name})", flush=True)
    print("PROGRESS:15:100:AI 음원 분리 모델 준비 중...", flush=True)

    model = get_model(model_name)
    model.to(device)
    model.eval()

    print("PROGRESS:30:100:오디오 파형 읽는 중...", flush=True)
    audio, sr = sf.read(str(input_wav), dtype="float32", always_2d=True)
    # (samples, channels) -> (channels, samples)
    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    elif audio.shape[1] > 2:
        audio = audio[:, :2]

    wav = torch.from_numpy(audio.T.copy()).to(device)
    ref = wav.mean(0)
    wav = (wav - ref.mean()) / (ref.std() + 1e-8)

    print(f"PROGRESS:45:100:RTX GPU로 가수 목소리와 반주(MR)를 분리하는 중... ({model_name})", flush=True)
    with torch.no_grad():
        sources = apply_model(
            model,
            wav.unsqueeze(0),
            device=device,
            shifts=max(1, int(shifts)),
            split=True,
            overlap=0.25,
            progress=False,
        )[0]
    sources = sources * (ref.std() + 1e-8) + ref.mean()

    # model.sources 예: ['drums', 'bass', 'other', 'vocals']
    src_names = list(model.sources)
    if "vocals" not in src_names:
        raise RuntimeError(f"모델({model_name})에 vocals 스템이 없습니다: {src_names}")
    v_idx = src_names.index("vocals")
    vocals_t = sources[v_idx]
    mr_t = torch.zeros_like(vocals_t)
    for idx, _nm in enumerate(src_names):
        if idx != v_idx:
            mr_t = mr_t + sources[idx]

    print("PROGRESS:85:100:고음질 MR 파형 저장 중...", flush=True)
    mr_np = np.clip(mr_t.cpu().numpy().T, -1.0, 1.0)
    mr_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(mr_wav), mr_np, sr, subtype="PCM_16")
    print(f"SAVED_MR:{mr_wav}", flush=True)

    if vocals_wav is not None:
        v_np = np.clip(vocals_t.cpu().numpy().T, -1.0, 1.0)
        vocals_wav.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(vocals_wav), v_np, sr, subtype="PCM_16")
        print(f"SAVED_VOCALS:{vocals_wav}", flush=True)

    print("PROGRESS:100:100:AI 음원 분리 완료!", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="RTX GPU Demucs MR Extractor Worker")
    parser.add_argument("--input", required=True)
    parser.add_argument("--mr-output", required=True)
    parser.add_argument("--vocals-output", default="")
    parser.add_argument("--model", default="htdemucs")
    parser.add_argument("--shifts", type=int, default=1)
    args = parser.parse_args()

    separate_wav(
        Path(args.input),
        Path(args.mr_output),
        vocals_wav=Path(args.vocals_output) if args.vocals_output else None,
        model_name=args.model,
        shifts=args.shifts,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
