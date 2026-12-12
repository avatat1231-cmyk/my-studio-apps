"""벽돌깨기 전용 앱 아이콘(.ico) 생성기."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ICON_PATH = Path(__file__).resolve().parent / "brick_breaker.ico"


def _draw_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(1, size // 16)
    r = max(3, size // 5)

    draw.rounded_rectangle(
        [pad, pad, size - pad - 1, size - pad - 1],
        radius=r,
        fill=(15, 23, 42, 255),
        outline=(56, 189, 248, 255),
        width=max(1, size // 24),
    )

    # 상단 벽돌 2줄
    colors = [(239, 68, 68, 255), (245, 158, 11, 255), (34, 197, 94, 255)]
    bw = (size * 0.72) / 3.0
    bh = max(2.0, size * 0.13)
    sx = size * 0.14
    for row in range(2):
        y0 = size * (0.20 + row * 0.17)
        for col in range(3):
            x0 = sx + col * bw + 1
            draw.rectangle([x0, y0, x0 + bw - 2, y0 + bh], fill=colors[(col + row) % 3])

    # 공
    br = max(2.0, size * 0.08)
    cx, cy = size * 0.56, size * 0.60
    draw.ellipse([cx - br, cy - br, cx + br, cy + br], fill=(255, 255, 255, 255))

    # 하단 패들
    pw = size * 0.44
    ph = max(2.0, size * 0.09)
    px = (size - pw) / 2.0
    py = size * 0.78
    draw.rounded_rectangle([px, py, px + pw, py + ph], radius=max(1, int(ph // 2)), fill=(56, 189, 248, 255))
    return img


def ensure_icon(path: Path | None = None) -> Path:
    target = path or ICON_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = [_draw_icon(s) for s in sizes]
    imgs[-1].save(target, format="ICO", sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    return target
