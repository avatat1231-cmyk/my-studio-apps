"""초지능 AI 오라클 전용 앱 아이콘(.ico) 생성기."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ICON_PATH = Path(__file__).resolve().parent / "oracle_web.ico"


def _draw_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(1, size // 16)
    r = max(3, size // 5)

    # 딥 크림슨/오브시디언 라운드 배경
    draw.rounded_rectangle(
        [pad, pad, size - pad - 1, size - pad - 1],
        radius=r,
        fill=(28, 17, 36, 255),
        outline=(229, 184, 105, 255),
        width=max(1, size // 24),
    )

    cx = size / 2.0
    cy = size / 2.0
    outer_r = size * 0.34
    inner_r = size * 0.14

    # 8각 오라클 별/나침반 문양 (금색)
    pts: list[tuple[float, float]] = []
    for i in range(16):
        angle = -math.pi / 2 + i * (math.pi / 8)
        rad = outer_r if i % 2 == 0 else inner_r
        pts.append((cx + rad * math.cos(angle), cy + rad * math.sin(angle)))
    draw.polygon(pts, fill=(229, 184, 105, 245))

    # 중앙 크림슨 코어
    core_r = max(2.0, size * 0.11)
    draw.ellipse(
        [cx - core_r, cy - core_r, cx + core_r, cy + core_r],
        fill=(184, 50, 79, 255),
        outline=(255, 244, 214, 255),
        width=max(1, size // 32),
    )
    return img


def ensure_icon(path: Path | None = None) -> Path:
    """여러 해상도가 포함된 .ico 파일을 생성(또는 기존 경로 반환)."""
    target = path or ICON_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = [_draw_icon(s) for s in sizes]
    imgs[-1].save(
        target,
        format="ICO",
        sizes=[(s, s) for s in sizes],
        append_images=imgs[:-1],
    )
    return target
