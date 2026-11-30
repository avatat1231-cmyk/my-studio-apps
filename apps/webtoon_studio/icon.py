"""Webtoon Studio 전용 앱 아이콘(.ico) 생성기."""

from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

ICON_PATH = Path(__file__).resolve().parent / "webtoon_studio.ico"


def _draw_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(1, size // 16)
    r = max(3, size // 5)

    # 딥 인디고 -> 바이올렛 느낌의 라운드 카드 배경
    draw.rounded_rectangle(
        [pad, pad, size - pad - 1, size - pad - 1],
        radius=r,
        fill=(79, 70, 229, 255),
    )

    # 웹툰 컷 프레임 2칸 (상단 밝은 컷 + 하단 코랄 컷)
    m = max(2, int(size * 0.17))
    gap = max(1, int(size * 0.06))
    mid_y = int(size * 0.52)
    draw.rounded_rectangle(
        [m, m, size - m, mid_y - gap // 2],
        radius=max(2, size // 16),
        fill=(255, 255, 255, 250),
    )
    draw.rounded_rectangle(
        [m, mid_y + gap // 2, size - m, size - m],
        radius=max(2, size // 16),
        fill=(254, 240, 138, 250),
    )

    # 우하단 말풍선 포인트
    bx1 = int(size * 0.48)
    by1 = int(size * 0.56)
    bx2 = int(size * 0.86)
    by2 = int(size * 0.82)
    draw.ellipse([bx1, by1, bx2, by2], fill=(236, 72, 153, 255))
    draw.polygon(
        [
            (int(size * 0.56), int(size * 0.78)),
            (int(size * 0.46), int(size * 0.89)),
            (int(size * 0.65), int(size * 0.81)),
        ],
        fill=(236, 72, 153, 255),
    )
    return img


def build_ico_bytes(sizes: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)) -> bytes:
    png_blobs: list[tuple[int, bytes]] = []
    for sz in sizes:
        buf = io.BytesIO()
        _draw_icon(sz).save(buf, format="PNG")
        png_blobs.append((sz, buf.getvalue()))

    count = len(png_blobs)
    header = struct.pack("<HHH", 0, 1, count)
    entries = bytearray()
    offset = 6 + 16 * count
    for sz, blob in png_blobs:
        dim = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset))
        offset += len(blob)

    return header + bytes(entries) + b"".join(blob for _, blob in png_blobs)


def ensure_icon() -> Path:
    if not ICON_PATH.exists():
        ICON_PATH.write_bytes(build_ico_bytes())
    return ICON_PATH
