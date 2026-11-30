"""PWA 앱 아이콘(192x192, 512x512 PNG) 생성기."""

from __future__ import annotations

from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _draw_parking_icon(size: int):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    margin = int(size * 0.06)
    radius = int(size * 0.22)
    draw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=radius,
        fill=(37, 99, 235, 255),
    )

    inner = int(size * 0.14)
    draw.rounded_rectangle(
        [inner, inner, size - inner, size - inner],
        radius=int(size * 0.16),
        outline=(255, 255, 255, 235),
        width=max(4, size // 28),
    )

    # 중앙 'P' 글자 (폰트 없으면 도형으로 깔끔하게 그리기)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", int(size * 0.56))
        bbox = draw.textbbox((0, 0), "P", font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        tx = (size - tw) / 2 - bbox[0]
        ty = (size - th) / 2 - bbox[1]
        draw.text((tx, ty), "P", fill=(255, 255, 255, 255), font=font)
    except OSError:
        stroke = max(10, size // 12)
        x0 = int(size * 0.34)
        y0 = int(size * 0.25)
        y1 = int(size * 0.75)
        draw.rectangle([x0, y0, x0 + stroke, y1], fill=(255, 255, 255, 255))
        draw.arc(
            [x0 - stroke, y0, int(size * 0.68), int(size * 0.54)],
            start=270,
            end=90,
            fill=(255, 255, 255, 255),
            width=stroke,
        )
    return img


def ensure_pwa_icons(static_dir: Path | None = None) -> list[Path]:
    target_dir = static_dir or STATIC_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for size in (192, 512):
        out = target_dir / f"icon-{size}.png"
        if not out.exists():
            _draw_parking_icon(size).save(out, format="PNG")
        paths.append(out)
    return paths
