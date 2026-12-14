"""사진/그림 → 웹툰 4단계 변환, 연출 필터, 말풍선/효과음 합성 및 세로 웹툰/16:9/PDF 내보내기 엔진."""

from __future__ import annotations

import math
import textwrap
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from apps.webtoon_studio.models import PanelItem, SfxItem, SpeechBubble

_WIN_FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/malgunbd.ttf"),
    Path("C:/Windows/Fonts/malgun.ttf"),
    Path("C:/Windows/Fonts/gulim.ttc"),
    Path("C:/Windows/Fonts/batang.ttc"),
]

_SFX_FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/H2HDRM.TTF"),
    Path("C:/Windows/Fonts/malgunbd.ttf"),
    Path("C:/Windows/Fonts/malgun.ttf"),
]


def load_korean_font(size: int, *, sfx: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _SFX_FONT_CANDIDATES if sfx else _WIN_FONT_CANDIDATES
    for fp in candidates:
        if fp.exists():
            try:
                return ImageFont.truetype(str(fp), max(10, int(size)))
            except OSError:
                continue
    return ImageFont.load_default()


def _pil_to_bgr(img: Image.Image) -> np.ndarray:
    rgb = np.array(img.convert("RGB"), dtype=np.uint8)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _bgr_to_pil(bgr: np.ndarray) -> Image.Image:
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    return Image.fromarray(rgb)


def fit_image_to_canvas(img: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """이미지를 비율 왜곡 없이(센터 크롭) 목표 캔버스 크기에 깔끔하게 맞춥니다."""
    tw, th = target_size
    src = img.convert("RGB")
    sw, sh = src.size
    if sw == tw and sh == th:
        return src
    scale = max(tw / max(1, sw), th / max(1, sh))
    nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max(0, (nw - tw) // 2)
    top = max(0, (nh - th) // 2)
    return resized.crop((left, top, left + tw, top + th))


# ----------------------------------------------------------------------
# 1. 사진/그림 → 웹툰 4단계 변환 (콘티 / 밑그림 / 선화 / 채색)
# ----------------------------------------------------------------------
def make_conti_layout(img: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """사진/원본 구도를 옅은 블루/그레이 톤의 웹툰 콘티(러프 구도) 이미지로 변환합니다."""
    fitted = fit_image_to_canvas(img, target_size)
    bgr = _pil_to_bgr(fitted)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (9, 9), 0)
    edges = cv2.Canny(blur, 35, 110)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8), iterations=1)

    # 연필 블루 콘티 느낌의 흰 종이 + 옅은 청회색 구도선
    canvas = np.full_like(bgr, (250, 248, 245))
    mask = edges > 0
    canvas[mask] = (180, 125, 85)  # BGR -> 연한 코발트 블루 스케치선
    out = _bgr_to_pil(canvas)
    draw = ImageDraw.Draw(out)
    tw, th = out.size
    # 3분할 구도 가이드선(아주 옅게)
    for frac in (1 / 3, 2 / 3):
        draw.line([(int(tw * frac), 0), (int(tw * frac), th)], fill=(215, 225, 238), width=1)
        draw.line([(0, int(th * frac)), (tw, int(th * frac))], fill=(215, 225, 238), width=1)
    return out


def make_rough_sketch(img: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """연필 밑그림(러프 스케치) 단계 이미지를 생성합니다."""
    fitted = fit_image_to_canvas(img, target_size)
    bgr = _pil_to_bgr(fitted)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    inv = 255 - gray
    blur = cv2.GaussianBlur(inv, (21, 21), 0)
    dodge = cv2.divide(gray, 255 - blur, scale=256.0)
    dodge = np.clip(dodge * 0.96, 0, 255).astype(np.uint8)

    # 따뜻한 스케치북 종이 톤 입히기
    warm = np.stack(
        [
            np.clip(dodge * 0.96, 0, 255).astype(np.uint8),
            np.clip(dodge * 0.98, 0, 255).astype(np.uint8),
            dodge,
        ],
        axis=-1,
    )
    return _bgr_to_pil(warm)


def make_clean_lineart(img: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """웹툰 펜선(잉킹 선화) 단계 이미지를 생성합니다."""
    fitted = fit_image_to_canvas(img, target_size)
    bgr = _pil_to_bgr(fitted)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    smooth = cv2.bilateralFilter(gray, 7, 50, 50)
    edges = cv2.adaptiveThreshold(
        smooth,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY,
        blockSize=9,
        C=5,
    )
    # 미세 점 노이즈 정리
    kernel = np.ones((2, 2), np.uint8)
    cleaned = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    rgb = cv2.cvtColor(cleaned, cv2.COLOR_GRAY2RGB)
    return Image.fromarray(rgb)


def make_webtoon_color(
    img: Image.Image,
    target_size: tuple[int, int],
    *,
    art_style: str = "korean_webtoon",
) -> Image.Image:
    """셀 채색 + 선명한 웹툰 펜선 합성으로 최종 채색 컷을 생성합니다."""
    fitted = fit_image_to_canvas(img, target_size)
    bgr = _pil_to_bgr(fitted)

    # 1) 에지 보존 다중 스무딩으로 피부·배경 텍스처를 웹툰 셀 채색처럼 매끄럽게 단순화
    smooth = bgr.copy()
    for _ in range(3):
        smooth = cv2.bilateralFilter(smooth, d=9, sigmaColor=65, sigmaSpace=65)

    # 2) 색상 양자화(셀 셰이딩 느낌)
    if art_style == "traditional_ink":
        gray = cv2.cvtColor(smooth, cv2.COLOR_BGR2GRAY)
        soft_color = cv2.addWeighted(smooth, 0.42, cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), 0.58, 0)
        color_layer = soft_color
    elif art_style == "literature_watercolor":
        color_layer = cv2.stylization(bgr, sigma_s=60, sigma_r=0.45)
    else:
        # 부드러운 20단계 톤 양자화 + 채도 보강
        quant = (smooth // 18) * 18 + 9
        color_layer = cv2.addWeighted(smooth, 0.65, quant, 0.35, 0)

    # 3) 선화 추출 후 채색 레이어 위에 합성
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray_blur = cv2.medianBlur(gray, 5)
    edges = cv2.adaptiveThreshold(
        gray_blur, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, blockSize=9, C=6
    )
    edges_bgr = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
    # 완전 검정 대신 짙은 먹색/갈색 선으로 부드럽게 합성
    ink_blend = np.where(edges_bgr < 128, (color_layer * 0.28).astype(np.uint8), color_layer)

    pil_out = _bgr_to_pil(ink_blend)
    if art_style in ("korean_webtoon", "action_fantasy", "clean_daily"):
        pil_out = ImageEnhance.Color(pil_out).enhance(1.25)
        pil_out = ImageEnhance.Contrast(pil_out).enhance(1.08)
    elif art_style == "literature_watercolor":
        pil_out = ImageEnhance.Color(pil_out).enhance(1.10)
    return pil_out


def apply_moodboard_color_transfer(
    img: Image.Image,
    moodboard_path: Path | str,
    *,
    strength: float = 0.55,
) -> Image.Image:
    """화풍 무드보드 이미지의 색감·조명 분위기(Lab 평균·표준편차)를 자연스럽게 이식합니다."""
    p = Path(moodboard_path)
    if not p.exists():
        return img.convert("RGB")

    src_bgr = _pil_to_bgr(img)
    ref_bgr = _pil_to_bgr(Image.open(p).convert("RGB"))
    src_lab = cv2.cvtColor(src_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    ref_lab = cv2.cvtColor(ref_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)

    out_lab = src_lab.copy()
    for ch in range(3):
        s_mean, s_std = float(src_lab[:, :, ch].mean()), float(src_lab[:, :, ch].std()) + 1e-5
        r_mean, r_std = float(ref_lab[:, :, ch].mean()), float(ref_lab[:, :, ch].std()) + 1e-5
        scale = min(1.6, max(0.6, r_std / s_std))
        transferred = (src_lab[:, :, ch] - s_mean) * scale + r_mean
        blend = strength if ch > 0 else strength * 0.55  # 밝기(L)는 과하지 않게, 색감(a/b) 중심으로 이식
        out_lab[:, :, ch] = src_lab[:, :, ch] * (1.0 - blend) + transferred * blend

    out_bgr = cv2.cvtColor(np.clip(out_lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    return _bgr_to_pil(out_bgr)


# ----------------------------------------------------------------------
# 2. 오프라인/고속 모드용 스토리보드 컷 일러스트 카드 생성
# ----------------------------------------------------------------------
def render_storyboard_card(
    stage: str,
    title: str,
    scene_desc: str,
    camera_angle: str,
    target_size: tuple[int, int],
    *,
    art_style: str = "korean_webtoon",
) -> Image.Image:
    """API 키나 로컬 SD 모델 없이도 4단계(콘티·밑그림·선화·채색)의 깔끔한 웹툰 시안을 생성합니다."""
    w, h = target_size
    palettes = {
        "conti": ((248, 250, 252), (100, 116, 139), (203, 213, 225)),
        "sketch": ((253, 251, 245), (71, 85, 105), (214, 211, 209)),
        "lineart": ((255, 255, 255), (15, 23, 42), (30, 41, 59)),
        "color": ((238, 242, 255), (30, 27, 75), (99, 102, 241)),
    }
    bg_col, fg_col, accent = palettes.get(stage, palettes["color"])
    img = Image.new("RGB", (w, h), bg_col)
    draw = ImageDraw.Draw(img)

    # 채색 단계일 때 부드러운 하늘/배경 그라데이션
    if stage == "color":
        grad_top = (199, 210, 254) if art_style != "traditional_ink" else (231, 229, 228)
        grad_bot = (254, 243, 199) if art_style != "action_fantasy" else (224, 231, 255)
        for y in range(h):
            t = y / max(1, h - 1)
            col = tuple(int(grad_top[i] * (1 - t) + grad_bot[i] * t) for i in range(3))
            draw.line([(0, y), (w, y)], fill=col)

    # 컷 외곽 테두리
    margin = max(14, min(w, h) // 36)
    draw.rectangle([margin, margin, w - margin, h - margin], outline=accent, width=3)

    # 중앙 구도 실루엣 (인물/배경 위치 가이드)
    cx, cy = w // 2, int(h * 0.54)
    head_r = max(28, min(w, h) // 11)
    if stage in ("conti", "sketch"):
        draw.ellipse([cx - head_r, cy - head_r * 2, cx + head_r, cy], outline=accent, width=3)
        draw.arc(
            [cx - head_r * 2, cy - head_r // 3, cx + head_r * 2, cy + head_r * 3],
            start=180,
            end=360,
            fill=accent,
            width=3,
        )
    else:
        fill_body = (129, 140, 248) if stage == "color" else (241, 245, 249)
        draw.ellipse(
            [cx - head_r, cy - head_r * 2, cx + head_r, cy],
            fill=fill_body,
            outline=fg_col,
            width=3,
        )
        draw.rounded_rectangle(
            [cx - int(head_r * 1.5), cy + 4, cx + int(head_r * 1.5), cy + int(head_r * 2.2)],
            radius=head_r // 2,
            fill=fill_body,
            outline=fg_col,
            width=3,
        )

    # 상단 단계/카메라 배지 + 장면 설명
    f_title = load_korean_font(max(20, min(w, h) // 30))
    f_body = load_korean_font(max(16, min(w, h) // 38))
    stage_badge = f"[{stage.upper()}] {camera_angle} · {title}".strip()
    draw.rounded_rectangle(
        [margin + 14, margin + 14, w - margin - 14, margin + 62],
        radius=8,
        fill=(255, 255, 255),
        outline=accent,
        width=2,
    )
    draw.text((margin + 28, margin + 24), stage_badge[:45], fill=fg_col, font=f_title)

    # 하단 장면 연출 노트
    wrapped = textwrap.wrap(scene_desc.strip() or "장면 설명을 입력해 주세요.", width=max(18, w // 26))
    box_h = max(76, 26 + len(wrapped[:4]) * 28)
    y0 = h - margin - box_h - 14
    draw.rounded_rectangle(
        [margin + 14, y0, w - margin - 14, h - margin - 14],
        radius=10,
        fill=(255, 255, 255),
        outline=accent,
        width=2,
    )
    for idx, line in enumerate(wrapped[:4]):
        draw.text((margin + 28, y0 + 14 + idx * 28), line, fill=fg_col, font=f_body)

    return img


# ----------------------------------------------------------------------
# 3. 연출 필터 (집중선 / 비네트 / 노을 / 야경 / 스크린톤)
# ----------------------------------------------------------------------
def apply_webtoon_effects(img: Image.Image, effect_preset: str) -> Image.Image:
    if not effect_preset or effect_preset == "none":
        return img.convert("RGB")

    base = img.convert("RGB")
    w, h = base.size

    if effect_preset == "speed_lines":
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        cx, cy = w / 2.0, h / 2.0
        max_r = math.hypot(w, h) * 0.65
        inner_r = min(w, h) * 0.30
        for deg in range(0, 360, 4):
            rad = math.radians(deg)
            jitter = (deg * 17) % 35
            r0 = inner_r + jitter
            x1 = cx + math.cos(rad) * r0
            y1 = cy + math.sin(rad) * r0
            x2 = cx + math.cos(rad) * max_r
            y2 = cy + math.sin(rad) * max_r
            width = 3 if deg % 12 == 0 else 1
            draw.line([(x1, y1), (x2, y2)], fill=(15, 23, 42, 175), width=width)
        return Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")

    if effect_preset == "vignette":
        yy, xx = np.ogrid[:h, :w]
        nx = (xx - w / 2.0) / (w / 2.0)
        ny = (yy - h / 2.0) / (h / 2.0)
        dist = np.sqrt(nx * nx + ny * ny)
        mask = np.clip(1.0 - np.maximum(0.0, dist - 0.55) * 0.78, 0.32, 1.0).astype(np.float32)
        arr = np.array(base, dtype=np.float32) * mask[:, :, None]
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    if effect_preset == "sunset_warm":
        arr = np.array(base, dtype=np.float32)
        arr[:, :, 0] = np.clip(arr[:, :, 0] * 1.14 + 14, 0, 255)
        arr[:, :, 1] = np.clip(arr[:, :, 1] * 1.02 + 4, 0, 255)
        arr[:, :, 2] = np.clip(arr[:, :, 2] * 0.84, 0, 255)
        return Image.fromarray(arr.astype(np.uint8))

    if effect_preset == "night_dramatic":
        arr = np.array(base, dtype=np.float32)
        arr[:, :, 0] = np.clip(arr[:, :, 0] * 0.72, 0, 255)
        arr[:, :, 1] = np.clip(arr[:, :, 1] * 0.84, 0, 255)
        arr[:, :, 2] = np.clip(arr[:, :, 2] * 1.12 + 16, 0, 255)
        return Image.fromarray(arr.astype(np.uint8))

    if effect_preset == "halftone":
        gray = base.convert("L")
        arr = np.array(gray, dtype=np.float32)
        step = max(6, min(w, h) // 110)
        dots = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(dots)
        for y in range(0, h, step):
            for x in range(0, w, step):
                lum = float(arr[y, x])
                if lum < 190:
                    r = max(1, int((1.0 - lum / 255.0) * (step * 0.45)))
                    draw.ellipse([x - r, y - r, x + r, y + r], fill=(15, 23, 42, 75))
        return Image.alpha_composite(base.convert("RGBA"), dots).convert("RGB")

    return base


# ----------------------------------------------------------------------
# 4. 말풍선 & 한글 효과음(SFX) 합성 렌더러
# ----------------------------------------------------------------------
def _draw_speech_bubble(canvas: Image.Image, bubble: SpeechBubble) -> None:
    text = bubble.text.strip()
    if not text:
        return
    w, h = canvas.size
    draw = ImageDraw.Draw(canvas)
    font = load_korean_font(bubble.font_size)

    max_chars = max(8, int((w * 0.55) / max(12, bubble.font_size * 0.85)))
    lines: list[str] = []
    for para in text.splitlines():
        lines.extend(textwrap.wrap(para, width=max_chars) or [""])

    line_bboxes = [draw.textbbox((0, 0), ln or "가", font=font) for ln in lines]
    text_w = max((bb[2] - bb[0]) for bb in line_bboxes)
    line_h = max((bb[3] - bb[1]) for bb in line_bboxes) + 8
    total_h = line_h * len(lines)

    pad_x = max(20, bubble.font_size)
    pad_y = max(16, int(bubble.font_size * 0.75))
    bw = text_w + pad_x * 2
    bh = total_h + pad_y * 2

    cx = int(np.clip(bubble.x_pct, 0.12, 0.88) * w)
    cy = int(np.clip(bubble.y_pct, 0.08, 0.90) * h)
    x1 = max(12, min(w - bw - 12, cx - bw // 2))
    y1 = max(12, min(h - bh - 12, cy - bh // 2))
    x2, y2 = x1 + bw, y1 + bh

    if bubble.style == "narration":
        draw.rectangle([x1, y1, x2, y2], fill=(255, 253, 240, 240), outline=(15, 23, 42, 255), width=3)
    elif bubble.style == "shout":
        # 뾰족한 외침 말풍선(별 모양 다각형)
        pts = []
        n_spikes = 16
        rx, ry = bw / 2.0, bh / 2.0
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        for i in range(n_spikes * 2):
            ang = math.pi * i / n_spikes
            mul = 1.18 if i % 2 == 0 else 0.92
            pts.append((mx + math.cos(ang) * rx * mul, my + math.sin(ang) * ry * mul))
        draw.polygon(pts, fill=(255, 255, 255, 248), outline=(15, 23, 42, 255))
    elif bubble.style == "thought":
        draw.rounded_rectangle([x1, y1, x2, y2], radius=min(36, bh // 2), fill=(255, 255, 255, 242), outline=(71, 85, 105, 255), width=3)
        draw.ellipse([cx - 8, y2 + 4, cx + 8, y2 + 20], fill=(255, 255, 255, 242), outline=(71, 85, 105, 255), width=2)
        draw.ellipse([cx - 14, y2 + 24, cx - 4, y2 + 34], fill=(255, 255, 255, 242), outline=(71, 85, 105, 255), width=2)
    else:
        draw.rounded_rectangle([x1, y1, x2, y2], radius=min(32, bh // 2), fill=(255, 255, 255, 246), outline=(15, 23, 42, 255), width=3)
        # 말풍선 꼬리
        tail = [(cx - 10, y2 - 2), (cx - 22, y2 + 22), (cx + 10, y2 - 2)]
        draw.polygon(tail, fill=(255, 255, 255, 246))
        draw.line([tail[0], tail[1], tail[2]], fill=(15, 23, 42, 255), width=3)

    # 화자 라벨(선택)
    ty = y1 + pad_y
    for idx, ln in enumerate(lines):
        bb = draw.textbbox((0, 0), ln or " ", font=font)
        lw = bb[2] - bb[0]
        tx = x1 + (bw - lw) // 2
        draw.text((tx, ty + idx * line_h), ln, fill=(15, 23, 42, 255), font=font)


def _draw_sfx_item(canvas: Image.Image, sfx: SfxItem) -> None:
    text = sfx.text.strip()
    if not text:
        return
    w, h = canvas.size
    font = load_korean_font(sfx.font_size, sfx=True)
    tmp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tmp)
    bb = draw.textbbox((0, 0), text, font=font, stroke_width=5)
    tw, th = bb[2] - bb[0] + 24, bb[3] - bb[1] + 24

    patch = Image.new("RGBA", (max(1, tw), max(1, th)), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(patch)
    # 흰색 굵은 외곽선 + 컬러 효과음 본문
    pdraw.text(
        (12, 12),
        text,
        fill=sfx.color or "#ef4444",
        font=font,
        stroke_width=5,
        stroke_fill="#ffffff",
    )
    if abs(sfx.angle) > 0.5:
        patch = patch.rotate(sfx.angle, expand=True, resample=Image.Resampling.BICUBIC)

    cx = int(np.clip(sfx.x_pct, 0.08, 0.92) * w)
    cy = int(np.clip(sfx.y_pct, 0.08, 0.92) * h)
    px = max(0, min(w - patch.width, cx - patch.width // 2))
    py = max(0, min(h - patch.height, cy - patch.height // 2))
    canvas.alpha_composite(patch, dest=(px, py))


def apply_color_mode(img: Image.Image, color_mode: str = "color") -> Image.Image:
    """저장 색상 모드(color / grayscale / bw_ink)를 적용합니다."""
    rgb = img.convert("RGB")
    if color_mode == "grayscale":
        gray = rgb.convert("L")
        # 80년대 인쇄 만화책처럼 명암이 또렷한 그레이스케일 톤 보정
        gray = ImageEnhance.Contrast(gray).enhance(1.18)
        return gray.convert("RGB")
    if color_mode == "bw_ink":
        gray = np.array(rgb.convert("L"), dtype=np.uint8)
        # 고대비 순수 흑백 잉크 (프린트/복사 시 번짐 없는 선명한 펜선)
        bw = cv2.adaptiveThreshold(
            cv2.GaussianBlur(gray, (3, 3), 0),
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            blockSize=15,
            C=8,
        )
        return Image.fromarray(bw).convert("RGB")
    return rgb


def render_panel_with_overlays(
    panel: PanelItem,
    *,
    base_image_path: str | Path | None = None,
    target_size: tuple[int, int] = (720, 1280),
    stage_override: str = "auto",
    color_mode: str = "color",
) -> Image.Image:
    """컷 이미지에 연출 필터 + 색상 모드(컬러/흑백) + 말풍선 + 효과음을 합성한 최종 RGB 이미지를 반환합니다."""
    if base_image_path:
        img_path = str(base_image_path)
    elif stage_override in ("conti", "sketch", "lineart", "color"):
        picked = panel.get_stage_path(stage_override)  # type: ignore[arg-type]
        img_path = picked if (picked and Path(picked).exists()) else panel.best_available_image()
    else:
        img_path = panel.best_available_image()

    if img_path and Path(img_path).exists():
        base = Image.open(img_path).convert("RGB")
    else:
        fallback_stage = stage_override if stage_override in ("conti", "sketch", "lineart", "color") else "color"
        base = render_storyboard_card(
            fallback_stage,
            panel.title or f"컷 {panel.index}",
            panel.scene_desc,
            panel.camera_angle,
            target_size,
        )

    styled = apply_webtoon_effects(base, panel.effect_preset)
    styled = apply_color_mode(styled, color_mode).convert("RGBA")
    for bubble in panel.bubbles:
        _draw_speech_bubble(styled, bubble)
    for sfx in panel.sfx_items:
        _draw_sfx_item(styled, sfx)
    out_rgb = styled.convert("RGB")
    if color_mode in ("grayscale", "bw_ink"):
        # 말풍선·효과음까지 전체 출력물을 깔끔한 흑백으로 통일
        out_rgb = out_rgb.convert("L").convert("RGB")
    return out_rgb


# ----------------------------------------------------------------------
# 5. 최종 내보내기 (세로 웹툰 합본 PNG / 16:9 유튜브 슬라이드 / 개별 PNG / PDF)
# ----------------------------------------------------------------------
def apply_geukhwa_panel_frame(img: Image.Image, panel_index: int) -> Image.Image:
    """80년대 고전 극화체 스타일: 따뜻한 빈티지 지면 색감 + 굵은 검정 테두리 + 좌상단 컷 번호 배지."""
    # 살짝 따뜻한 뉴스프린트 톤 보정
    warm = img.copy().convert("RGB")
    arr = np.asarray(warm, dtype=np.float32)
    arr[:, :, 0] = np.clip(arr[:, :, 0] * 1.02 + 6, 0, 255)
    arr[:, :, 1] = np.clip(arr[:, :, 1] * 1.00 + 3, 0, 255)
    arr[:, :, 2] = np.clip(arr[:, :, 2] * 0.90, 0, 255)
    framed = Image.fromarray(arr.astype(np.uint8), mode="RGB")

    draw = ImageDraw.Draw(framed)
    w, h = framed.size
    bw = max(3, w // 180)
    for i in range(bw):
        draw.rectangle([i, i, w - 1 - i, h - 1 - i], outline=(18, 18, 18))

    badge_sz = max(24, min(38, w // 22))
    draw.rectangle([0, 0, badge_sz, badge_sz], fill=(18, 18, 18))
    font = load_korean_font(max(14, int(badge_sz * 0.58)))
    num_txt = str(panel_index)
    tb = draw.textbbox((0, 0), num_txt, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    draw.text(
        ((badge_sz - tw) / 2, (badge_sz - th) / 2 - 2),
        num_txt,
        fill=(248, 244, 232),
        font=font,
    )
    return framed


def export_vertical_scroll_png(
    panels: Sequence[PanelItem],
    output_path: Path | str,
    *,
    target_width: int = 800,
    panel_gap: int = 28,
    bg_color: tuple[int, int, int] = (255, 255, 255),
    target_size: tuple[int, int] = (720, 1280),
    stage_override: str = "auto",
    color_mode: str = "color",
    geukhwa_mode: bool = False,
    title: str = "",
) -> Path:
    """모든 컷을 네이버/카카오 웹툰 스타일의 세로 연속 스크롤 PNG 1장으로 합쳐 저장합니다."""
    if not panels:
        raise ValueError("내보낼 컷이 없습니다.")
    rendered: list[Image.Image] = []
    for idx, p in enumerate(panels, start=1):
        img = render_panel_with_overlays(
            p,
            target_size=target_size,
            stage_override=stage_override,
            color_mode=color_mode,
        )
        scale = target_width / max(1, img.width)
        nh = max(1, int(round(img.height * scale)))
        resized = img.resize((target_width, nh), Image.Resampling.LANCZOS)
        if geukhwa_mode:
            resized = apply_geukhwa_panel_frame(resized, p.index or idx)
        rendered.append(resized)

    margin_x = 24 if geukhwa_mode else 0
    header_h = 96 if geukhwa_mode else 0
    actual_bg = (243, 235, 216) if geukhwa_mode else bg_color
    total_w = target_width + margin_x * 2
    total_h = header_h + panel_gap + sum(im.height + panel_gap for im in rendered)
    canvas = Image.new("RGB", (total_w, total_h), actual_bg)

    if geukhwa_mode:
        draw = ImageDraw.Draw(canvas)
        banner_title = f"극화 (劇畵) - {title.strip() or '웹툰'}"
        tfont = load_korean_font(34)
        tb = draw.textbbox((0, 0), banner_title, font=tfont)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        bx0, by0 = max(24, (total_w - tw) // 2 - 36), 20
        bx1, by1 = min(total_w - 24, bx0 + tw + 72), by0 + th + 28
        draw.rectangle([bx0, by0, bx1, by1], fill=(235, 224, 198), outline=(24, 24, 24), width=3)
        draw.text(((total_w - tw) / 2, by0 + 12), banner_title, fill=(18, 18, 18), font=tfont)

    y = header_h + panel_gap
    for im in rendered:
        canvas.paste(im, (margin_x, y))
        y += im.height + panel_gap

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(out), format="PNG")
    return out


def export_vertical_scroll_by_sections(
    sections: Sequence[dict],
    output_dir: Path | str,
    title: str = "webtoon",
    *,
    target_width: int = 800,
    panel_gap: int = 28,
    bg_color: tuple[int, int, int] = (255, 255, 255),
    target_size: tuple[int, int] = (720, 1280),
    stage_override: str = "auto",
    color_mode: str = "color",
) -> list[Path]:
    """4~6개 영역(기·승·전·결 등)별로 각각 세로 스크롤 웹툰 합본 PNG 파일을 분할 저장합니다."""
    import re

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_title = re.sub(r"[^A-Za-z0-9가-힣_-]+", "_", title.strip()).strip("_") or "webtoon"
    saved: list[Path] = []
    for sec in sections:
        sec_panels = sec.get("panels") or []
        if not sec_panels:
            continue
        sec_idx = int(sec.get("idx", len(saved))) + 1
        sec_name = re.sub(r"[^A-Za-z0-9가-힣_-]+", "_", str(sec.get("name") or f"part{sec_idx}")).strip("_")
        out_p = out_dir / f"{safe_title}_{sec_idx:02d}_{sec_name}.png"
        export_vertical_scroll_png(
            sec_panels,
            out_p,
            target_width=target_width,
            panel_gap=panel_gap,
            bg_color=bg_color,
            target_size=target_size,
            stage_override=stage_override,
            color_mode=color_mode,
        )
        saved.append(out_p)
    if not saved:
        raise ValueError("내보낼 컷이 없습니다.")
    return saved


def export_slides_16_9(
    panels: Sequence[PanelItem],
    output_dir: Path | str,
    *,
    slide_size: tuple[int, int] = (1920, 1080),
    bg_color: tuple[int, int, int] = (15, 23, 42),
    target_size: tuple[int, int] = (1280, 720),
    stage_override: str = "auto",
    color_mode: str = "color",
) -> list[Path]:
    """각 컷을 16:9 유튜브 강의 슬라이드 PNG 세트로 내보냅니다."""
    if not panels:
        raise ValueError("내보낼 컷이 없습니다.")
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sw, sh = slide_size
    saved: list[Path] = []
    for idx, p in enumerate(panels, start=1):
        img = render_panel_with_overlays(
            p,
            target_size=target_size,
            stage_override=stage_override,
            color_mode=color_mode,
        )
        scale = min(sw / max(1, img.width), sh / max(1, img.height))
        nw, nh = max(1, int(round(img.width * scale))), max(1, int(round(img.height * scale)))
        resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
        slide = Image.new("RGB", (sw, sh), bg_color)
        slide.paste(resized, ((sw - nw) // 2, (sh - nh) // 2))
        fp = out_dir / f"slide_{idx:02d}.png"
        slide.save(str(fp), format="PNG")
        saved.append(fp)
    return saved


def export_webtoon_pdf(
    panels: Sequence[PanelItem],
    output_pdf: Path | str,
    *,
    target_size: tuple[int, int] = (720, 1280),
    manga_80s_layout: bool = False,
    title: str = "",
    stage_override: str = "auto",
    color_mode: str = "color",
) -> Path:
    """모든 컷을 고화질 PDF 문서로 내보냅니다 (80년대 만화책 규격 선택 시 A4 4컷 페이지 자동 조판)."""
    import io
    import pymupdf

    if not panels:
        raise ValueError("내보낼 컷이 없습니다.")
    out = Path(output_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open()
    if manga_80s_layout:
        # 80년대 한국 만화책(A4 인쇄 배포용): 페이지당 2×2(4컷) + 굵은 검정 테두리 + 여백 + 페이지 번호
        pw, ph = 1240, 1754  # A4 @ 150 DPI
        margin_x, margin_y = 66, 90
        gutter = 28
        header_h = 64
        footer_h = 46
        cell_w = (pw - margin_x * 2 - gutter) // 2
        cell_h = (ph - margin_y * 2 - header_h - footer_h - gutter) // 2
        f_hdr = load_korean_font(28)
        f_num = load_korean_font(20)

        for page_idx in range(0, len(panels), 4):
            batch = panels[page_idx : page_idx + 4]
            page_im = Image.new("RGB", (pw, ph), (255, 255, 255) if color_mode != "color" else (252, 250, 245))
            draw = ImageDraw.Draw(page_im)

            # 상단 작품 제목 & 페이지 헤더
            page_no = page_idx // 4 + 1
            hdr_text = f"{title or '만화 교재'}  —  p.{page_no}"
            draw.text((margin_x, margin_y - 12), hdr_text, fill=(30, 41, 59), font=f_hdr)
            draw.line(
                [(margin_x, margin_y + 34), (pw - margin_x, margin_y + 34)],
                fill=(15, 23, 42),
                width=2,
            )

            for slot_i, p in enumerate(batch):
                r, c = divmod(slot_i, 2)
                x0 = margin_x + c * (cell_w + gutter)
                y0 = margin_y + header_h + r * (cell_h + gutter)
                rendered = render_panel_with_overlays(
                    p,
                    target_size=target_size,
                    stage_override=stage_override,
                    color_mode=color_mode,
                )
                fitted = fit_image_to_canvas(rendered, (cell_w, cell_h))
                page_im.paste(fitted, (x0, y0))
                # 80년대 만화책 특유의 또렷한 검정 컷 외곽선
                draw.rectangle([x0, y0, x0 + cell_w, y0 + cell_h], outline=(15, 23, 42), width=4)

            # 하단 중앙 페이지 번호
            num_txt = f"- {page_no} -"
            bb = draw.textbbox((0, 0), num_txt, font=f_num)
            nw = bb[2] - bb[0]
            draw.text(((pw - nw) // 2, ph - margin_y + 8), num_txt, fill=(71, 85, 105), font=f_num)

            buf = io.BytesIO()
            page_im.save(buf, format="PNG")
            w_pt, h_pt = 595.0, 842.0  # 표준 A4 인쇄 규격 (pt)
            page = doc.new_page(width=w_pt, height=h_pt)
            page.insert_image(pymupdf.Rect(0, 0, w_pt, h_pt), stream=buf.getvalue())
    else:
        for p in panels:
            img = render_panel_with_overlays(
                p,
                target_size=target_size,
                stage_override=stage_override,
                color_mode=color_mode,
            )
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            w_pt, h_pt = float(img.width) * 0.75, float(img.height) * 0.75
            page = doc.new_page(width=w_pt, height=h_pt)
            page.insert_image(pymupdf.Rect(0, 0, w_pt, h_pt), stream=buf.getvalue())

    doc.save(str(out))
    doc.close()
    return out
