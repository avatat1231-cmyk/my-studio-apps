"""외부 이미지 라이브러리 없이 Windows용 다중 해상도 PDF 편집기 아이콘(.ico) 생성."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

DEFAULT_ICON_PATH = Path(__file__).resolve().parent / "pdf_editor.ico"


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _rounded_rect(
    nx: float,
    ny: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    radius: float,
) -> bool:
    if nx < x0 or nx > x1 or ny < y0 or ny > y1:
        return False
    cx = min(max(nx, x0 + radius), x1 - radius)
    cy = min(max(ny, y0 + radius), y1 - radius)
    return math.hypot(nx - cx, ny - cy) <= radius


def _sample_rgba(nx: float, ny: float) -> tuple[int, int, int, int]:
    """정규화 좌표 (0..1, 0..1)의 픽셀 RGBA 색상을 계산합니다."""
    if not _rounded_rect(nx, ny, 0.06, 0.06, 0.94, 0.94, 0.20):
        return (0, 0, 0, 0)

    # 레드-코랄 그라데이션 배경
    t = min(1.0, max(0.0, 0.3 * nx + 0.7 * ny))
    r = int(_lerp(225, 185, t))
    g = int(_lerp(56, 28, t))
    b = int(_lerp(56, 46, t))

    # 흰색 문서 카드 (오른쪽 위 접힌 모서리)
    in_doc = _rounded_rect(nx, ny, 0.25, 0.18, 0.75, 0.82, 0.05)
    if in_doc and (nx + (1.0 - ny) <= 1.38):
        # 문서 안쪽 가로선 3개
        if 0.33 <= nx <= 0.67:
            if (0.42 <= ny <= 0.47) or (0.54 <= ny <= 0.59) or (0.66 <= ny <= 0.71):
                return (220, 52, 52, 255)
        # 접힌 모서리 삼각형 음영
        if nx >= 0.59 and ny <= 0.34:
            return (245, 200, 200, 255)
        return (255, 255, 255, 255)

    return (r, g, b, 255)


def _render_rgba(size: int, supersample: int = 4) -> bytes:
    pixels = bytearray(size * size * 4)
    samples = supersample * supersample
    for y in range(size):
        for x in range(size):
            acc_r = acc_g = acc_b = acc_a = 0
            for sy in range(supersample):
                for sx in range(supersample):
                    nx = (x + (sx + 0.5) / supersample) / size
                    ny = (y + (sy + 0.5) / supersample) / size
                    sr, sg, sb, sa = _sample_rgba(nx, ny)
                    acc_r += sr * sa
                    acc_g += sg * sa
                    acc_b += sb * sa
                    acc_a += sa
            avg_a = acc_a // samples
            offset = (y * size + x) * 4
            if avg_a > 0:
                pixels[offset] = min(255, acc_r // acc_a)
                pixels[offset + 1] = min(255, acc_g // acc_a)
                pixels[offset + 2] = min(255, acc_b // acc_a)
            pixels[offset + 3] = avg_a
    return bytes(pixels)


def _encode_png(size: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_rows = bytearray()
    stride = size * 4
    for y in range(size):
        raw_rows.append(0)
        raw_rows.extend(rgba[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _encode_bmp_dib(size: int, rgba: bytes) -> bytes:
    header = struct.pack(
        "<IIIHHIIIIII",
        40,
        size,
        size * 2,
        1,
        32,
        0,
        size * size * 4,
        0,
        0,
        0,
        0,
    )
    xor_mask = bytearray(size * size * 4)
    and_stride = ((size + 31) // 32) * 4
    and_mask = bytearray(and_stride * size)

    for y in range(size):
        src_y = size - 1 - y
        for x in range(size):
            src_off = (src_y * size + x) * 4
            dst_off = (y * size + x) * 4
            r, g, b, a = rgba[src_off : src_off + 4]
            xor_mask[dst_off] = b
            xor_mask[dst_off + 1] = g
            xor_mask[dst_off + 2] = r
            xor_mask[dst_off + 3] = a
            if a < 128:
                and_mask[y * and_stride + (x // 8)] |= 0x80 >> (x % 8)

    return header + bytes(xor_mask) + bytes(and_mask)


def build_ico_bytes(sizes: tuple[int, ...] = (16, 32, 48, 256)) -> bytes:
    frames: list[tuple[int, bytes]] = []
    for size in sizes:
        rgba = _render_rgba(size, supersample=2 if size >= 128 else 4)
        payload = _encode_png(size, rgba) if size >= 256 else _encode_bmp_dib(size, rgba)
        frames.append((size, payload))

    header = struct.pack("<HHH", 0, 1, len(frames))
    directory = bytearray()
    offset = 6 + 16 * len(frames)
    for size, payload in frames:
        dim = 0 if size >= 256 else size
        directory.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(payload), offset))
        offset += len(payload)

    return header + bytes(directory) + b"".join(payload for _, payload in frames)


def ensure_icon(path: Path | None = None) -> Path:
    import sys

    if path is None:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            bundled = Path(meipass) / "apps" / "pdf_editor" / "pdf_editor.ico"
            if bundled.exists():
                return bundled
    target = path or DEFAULT_ICON_PATH
    if not target.exists():
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(build_ico_bytes())
        except OSError:
            pass
    return target


if __name__ == "__main__":
    out = ensure_icon()
    print(f"아이콘 생성 완료: {out}")
