"""로컬 RTX 5060 Ti (CUDA cu128) Diffusers + IP-Adapter 캐릭터 얼굴 고정 웹툰 작화 워커."""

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


def _load_pipeline(model_id: str, *, img2img: bool, device: str, dtype, use_ip_adapter: bool = False):
    from diffusers import (
        AutoPipelineForImage2Image,
        AutoPipelineForText2Image,
        EulerAncestralDiscreteScheduler,
    )

    cls = AutoPipelineForImage2Image if img2img else AutoPipelineForText2Image
    extra_kwargs = {}
    ip_loaded = False

    if use_ip_adapter:
        try:
            from transformers import CLIPVisionModelWithProjection

            print("STATUS:IP-Adapter 캐릭터 얼굴 고정 모듈 로드 중... (최초 1회 다운로드)", flush=True)
            image_encoder = CLIPVisionModelWithProjection.from_pretrained(
                "h94/IP-Adapter",
                subfolder="models/image_encoder",
                torch_dtype=dtype,
            )
            extra_kwargs["image_encoder"] = image_encoder
        except Exception as exc:
            print(f"STATUS:IP-Adapter 인코더 로드 생략 (기본 작화 진행): {exc}", flush=True)

    pipe = cls.from_pretrained(model_id, torch_dtype=dtype, use_safetensors=True, **extra_kwargs)
    if "turbo" not in model_id.lower():
        try:
            pipe.scheduler = EulerAncestralDiscreteScheduler.from_config(pipe.scheduler.config)
        except Exception:
            pass
    pipe = pipe.to(device)

    if use_ip_adapter and "image_encoder" in extra_kwargs:
        for weight_name in ("ip-adapter-plus-face_sdxl_vit-h.safetensors", "ip-adapter_sdxl_vit-h.safetensors"):
            try:
                pipe.load_ip_adapter("h94/IP-Adapter", subfolder="sdxl_models", weight_name=weight_name)
                ip_loaded = True
                print(f"STATUS:IP-Adapter 얼굴 고정 활성화 완료 ({weight_name})", flush=True)
                break
            except Exception:
                continue

    # 주의: enable_attention_slicing()은 IPAdapterAttnProcessor를 덮어써 tuple.shape 오류를 유발하므로
    # IP-Adapter가 로드되지 않았을 때만 활성화합니다 (RTX 5060 Ti 16GB는 슬라이싱 불필요).
    if not ip_loaded:
        try:
            pipe.enable_attention_slicing()
        except Exception:
            pass
    return pipe, ip_loaded


def _run_single(
    pipe,
    job: dict,
    *,
    is_turbo: bool,
    default_w: int,
    default_h: int,
    device: str,
    ip_loaded: bool = False,
) -> Path:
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
    ip_img_path = str(job.get("ip_adapter_image") or "")
    ip_scale = float(job.get("ip_adapter_scale", 0.60))

    generator = None
    if seed is not None:
        generator = torch.Generator(device=device).manual_seed(int(seed))

    steps = 4 if is_turbo else 24
    guidance = 0.0 if is_turbo else 6.5

    extra_call: dict = {}
    if ip_loaded and ip_img_path and Path(ip_img_path).exists():
        pipe.set_ip_adapter_scale(max(0.15, min(0.95, ip_scale)))
        extra_call["ip_adapter_image"] = Image.open(ip_img_path).convert("RGB")
    elif ip_loaded:
        # IP-Adapter가 로드된 파이프라인에 참조 이미지가 없는 컷(사물 컷 등)은 scale=0.0 + 중립 이미지
        pipe.set_ip_adapter_scale(0.0)
        extra_call["ip_adapter_image"] = Image.new("RGB", (224, 224), (128, 128, 128))

    def _invoke(call_kwargs: dict):
        if init_img_path and Path(init_img_path).exists():
            init_im = Image.open(init_img_path).convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
            return pipe(
                prompt=prompt,
                negative_prompt=None if is_turbo else negative,
                image=init_im,
                strength=max(0.25, min(0.90, strength)),
                num_inference_steps=max(2, int(steps / max(0.3, strength))) if is_turbo else steps,
                guidance_scale=guidance,
                generator=generator,
                **call_kwargs,
            ).images[0]
        return pipe(
            prompt=prompt,
            negative_prompt=None if is_turbo else negative,
            width=w,
            height=h,
            num_inference_steps=steps,
            guidance_scale=guidance,
            generator=generator,
            **call_kwargs,
        ).images[0]

    try:
        image = _invoke(extra_call)
    except Exception as exc:
        if ip_loaded and "ip_adapter_image" in extra_call:
            print(f"STATUS:IP-Adapter 호환 폴백 전환 후 재시도: {exc}", flush=True)
            try:
                pipe.unload_ip_adapter()
            except Exception:
                pass
            image = _invoke({})
        else:
            raise

    image.save(str(out_path), format="PNG")
    print(f"SAVED:{out_path}", flush=True)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Local RTX Diffusers + IP-Adapter Worker")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--negative-prompt", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--width", type=int, default=768)
    parser.add_argument("--height", type=int, default=1152)
    parser.add_argument("--model", default="cagliostrolab/animagine-xl-3.1")
    parser.add_argument("--init-image", default="")
    parser.add_argument("--strength", type=float, default=0.55)
    parser.add_argument("--ip-adapter-image", default="")
    parser.add_argument("--ip-adapter-scale", type=float, default=0.60)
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
        need_ip = any(bool(j.get("ip_adapter_image") and Path(str(j["ip_adapter_image"])).exists()) for j in jobs)
        print(f"STATUS:로컬 AI 모델({args.model}) 로드 중...", flush=True)
        txt_pipe, txt_ip = None, False
        img_pipe, img_ip = None, False
        for idx, job in enumerate(jobs, start=1):
            has_init = bool(job.get("init_image") and Path(str(job["init_image"])).exists())
            ip_tag = " · 얼굴 고정" if (need_ip and job.get("ip_adapter_image")) else ""
            print(f"PROGRESS:{idx}:{len(jobs)}:컷 {idx}/{len(jobs)} RTX 5060 Ti 작화 중{ip_tag}...", flush=True)
            if has_init:
                if img_pipe is None:
                    img_pipe, img_ip = _load_pipeline(args.model, img2img=True, device=device, dtype=dtype, use_ip_adapter=need_ip)
                _run_single(img_pipe, job, is_turbo=is_turbo, default_w=args.width, default_h=args.height, device=device, ip_loaded=img_ip)
            else:
                if txt_pipe is None:
                    txt_pipe, txt_ip = _load_pipeline(args.model, img2img=False, device=device, dtype=dtype, use_ip_adapter=need_ip)
                _run_single(txt_pipe, job, is_turbo=is_turbo, default_w=args.width, default_h=args.height, device=device, ip_loaded=txt_ip)
        return 0

    if not args.prompt or not args.output:
        print("Error: --prompt and --output are required", file=sys.stderr)
        return 2

    has_init = bool(args.init_image and Path(args.init_image).exists())
    need_ip = bool(args.ip_adapter_image and Path(args.ip_adapter_image).exists())
    pipe, ip_loaded = _load_pipeline(args.model, img2img=has_init, device=device, dtype=dtype, use_ip_adapter=need_ip)
    _run_single(
        pipe,
        {
            "prompt": args.prompt,
            "negative_prompt": args.negative_prompt or DEFAULT_NEGATIVE,
            "output": args.output,
            "width": args.width,
            "height": args.height,
            "init_image": args.init_image,
            "strength": args.strength,
            "ip_adapter_image": args.ip_adapter_image,
            "ip_adapter_scale": args.ip_adapter_scale,
        },
        is_turbo=is_turbo,
        default_w=args.width,
        default_h=args.height,
        device=device,
        ip_loaded=ip_loaded,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
