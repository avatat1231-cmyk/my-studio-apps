"""로컬 RTX 5060 Ti (CUDA cu128) Diffusers 웹툰 이미지 생성 워커 (단일 + 일괄 고속 생성 지원)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

DEFAULT_NEGATIVE = (
    "lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, "
    "fewer digits, cropped, worst quality, low quality, normal quality, jpeg artifacts, "
    "signature, watermark, username, blurry, speech bubble, dialogue box, comic panel border"
)


def _snap64(val: int, lo: int = 512, hi: int = 1216) -> int:
    return max(lo, min(hi, (int(val) // 64) * 64))


def _load_pipeline(model_id: str, *, img2img: bool, device: str, dtype):
    from diffusers import (
        AutoPipelineForImage2Image,
        AutoPipelineForText2Image,
        EulerAncestralDiscreteScheduler,
    )

    cls = AutoPipelineForImage2Image if img2img else AutoPipelineForText2Image
    pipe = cls.from_pretrained(model_id, torch_dtype=dtype, use_safetensors=True)
    if "turbo" not in model_id.lower():
        try:
            pipe.scheduler = EulerAncestralDiscreteScheduler.from_config(pipe.scheduler.config)
        except Exception:
            pass
    pipe = pipe.to(device)
    try:
        pipe.enable_attention_slicing()
    except Exception:
        pass
    return pipe


def _run_single(pipe, job: dict, *, is_turbo: bool, default_w: int, default_h: int, device: str) -> Path:
    import torch

    out_path = Path(job["output"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w = _snap64(job.get("width", default_w))
    h = _snap64(job.get("height", default_h))
    prompt = str(job["prompt"])
    negative = str(job.get("negative_prompt") or DEFAULT_NEGATIVE)
    init_img_path = str(job.get("init_image") or "")
    strength = float(job.get("strength", 0.55))
    seed = job.get("seed")

    generator = None
    if seed is not None:
        generator = torch.Generator(device=device).manual_seed(int(seed))

    steps = 4 if is_turbo else 24
    guidance = 0.0 if is_turbo else 6.5

    if init_img_path and Path(init_img_path).exists():
        init_im = Image.open(init_img_path).convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
        image = pipe(
            prompt=prompt,
            negative_prompt=None if is_turbo else negative,
            image=init_im,
            strength=max(0.25, min(0.90, strength)),
            num_inference_steps=max(2, int(steps / max(0.3, strength))) if is_turbo else steps,
            guidance_scale=guidance,
            generator=generator,
        ).images[0]
    else:
        image = pipe(
            prompt=prompt,
            negative_prompt=None if is_turbo else negative,
            width=w,
            height=h,
            num_inference_steps=steps,
            guidance_scale=guidance,
            generator=generator,
        ).images[0]

    image.save(str(out_path), format="PNG")
    print(f"SAVED:{out_path}", flush=True)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Local RTX Diffusers Worker")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--width", type=int, default=768)
    parser.add_argument("--height", type=int, default=1152)
    parser.add_argument("--model", default="cagliostrolab/animagine-xl-3.1")
    parser.add_argument("--init-image", default="")
    parser.add_argument("--strength", type=float, default=0.55)
    parser.add_argument("--batch-json", default="")
    args = parser.parse_args()

    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    is_turbo = "turbo" in args.model.lower()

    if args.batch_json:
        jobs = json.loads(Path(args.batch_json).read_text(encoding="utf-8"))
        if not jobs:
            return 0
        print(f"STATUS:로컬 AI 모델({args.model}) 로드 중... (최초 1회 다운로드 약 6GB 소요)", flush=True)
        txt_pipe = None
        img_pipe = None
        for idx, job in enumerate(jobs, start=1):
            has_init = bool(job.get("init_image") and Path(str(job["init_image"])).exists())
            print(f"PROGRESS:{idx}:{len(jobs)}:컷 {idx}/{len(jobs)} RTX 5060 Ti 웹툰 작화 중...", flush=True)
            if has_init:
                if img_pipe is None:
                    img_pipe = _load_pipeline(args.model, img2img=True, device=device, dtype=dtype)
                _run_single(img_pipe, job, is_turbo=is_turbo, default_w=args.width, default_h=args.height, device=device)
            else:
                if txt_pipe is None:
                    txt_pipe = _load_pipeline(args.model, img2img=False, device=device, dtype=dtype)
                _run_single(txt_pipe, job, is_turbo=is_turbo, default_w=args.width, default_h=args.height, device=device)
        return 0

    if not args.prompt or not args.output:
        print("Error: --prompt and --output are required", file=sys.stderr)
        return 2

    has_init = bool(args.init_image and Path(args.init_image).exists())
    pipe = _load_pipeline(args.model, img2img=has_init, device=device, dtype=dtype)
    _run_single(
        pipe,
        {
            "prompt": args.prompt,
            "output": args.output,
            "width": args.width,
            "height": args.height,
            "init_image": args.init_image,
            "strength": args.strength,
        },
        is_turbo=is_turbo,
        default_w=args.width,
        default_h=args.height,
        device=device,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
