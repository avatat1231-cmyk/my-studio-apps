"""MR Studio 앱 전용 아이콘(.ico) 생성기."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

ICON_PATH = Path(__file__).resolve().parent / "mr_studio.ico"


def ensure_icon(force: bool = False) -> Path:
    if ICON_PATH.exists() and not force:
        return ICON_PATH

    size = 256
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)

    # 둥근 딥 인디고 배경
    draw.rounded_rectangle([12, 12, 244, 244], radius=54, fill=(30, 27, 75, 255), outline=(99, 102, 241, 255), width=6)

    # 이퀄라이저 막대 (시안-바이올렛 그라데이션 느낌)
    bars = [
        (48, 138, 68, 204, (56, 189, 248, 255)),
        (80, 96, 100, 204, (99, 102, 241, 255)),
        (112, 64, 132, 204, (168, 85, 247, 255)),
        (144, 88, 164, 204, (56, 189, 248, 255)),
        (176, 122, 196, 204, (34, 211, 238, 255)),
    ]
    for x0, y0, x1, y1, col in bars:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=col)

    # 상단 음표 배지 (MR 상징)
    draw.ellipse([162, 34, 224, 96], fill=(244, 63, 94, 255), outline=(255, 255, 255, 230), width=4)
    draw.ellipse([180, 68, 198, 82], fill=(255, 255, 255, 255))
    draw.rectangle([194, 46, 200, 74], fill=(255, 255, 255, 255))
    draw.polygon([(194, 46), (212, 52), (212, 60), (194, 54)], fill=(255, 255, 255, 255))

    ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    im.save(str(ICON_PATH), format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    return ICON_PATH
