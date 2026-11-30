"""외부 이미지 라이브러리 없이 Windows용 다중 해상도 MP3 플레이어 아이콘(.ico) 생성."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

DEFAULT_ICON_PATH = Path(__file__).resolve().parent / "mp3_player.ico"


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _point_in_triangle(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
    cx: float,
    cy: float,
) -> bool:
    def sign(x1: float, y1: float, x2: float, y2: float, x3: float, y3: float) -> float:
        return (x1 - x3) * (y2 - y3) - (x2 - x3) * (y1 - y3)

    d1 = sign(px, py, ax, ay, bx, by)
    d2 = sign(px, py, bx, by, cx, cy)
    d3 = sign(px, py, cx, cy, ax, ay)
    has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
    has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
    return not (has_neg and has_pos)


def _rounded_rect_alpha(nx: float, ny: float, radius: float = 0.22, margin: float = 0.06) -> bool:
    x0, x1 = margin, 1.0 - margin
    y0, y1 = margin, 1.0 - margin
    if nx < x0 or nx > x1 or ny < y0 or ny > y1:
        return False
    cx = min(max(nx, x0 + radius), x1 - radius)
    cy = min(max(ny, y0 + radius), y1 - radius)
    return math.hypot(nx - cx, ny - cy) <= radius


def _sample_rgba(nx: float, ny: float) -> tuple[int, int, int, int]:
    """정규화 좌표 (0..1, 0..1)의 픽셀 RGBA 색상을 계산합니다."""
    if not _rounded_rect_alpha(nx, ny):
        return (0, 0, 0, 0)

    # 파랑-보라 그라데이션 배경
    t = min(1.0, max(0.0, 0.35 * nx + 0.65 * ny))
    r = int(_lerp(59, 99, t))
    g = int(_lerp(130, 102, t))
    b = int(_lerp(246, 241, t))

    # 중앙 재생 삼각형 (시각적 무게중심을 맞추기 위해 약간 오른쪽 배치)
    if _point_in_triangle(nx, ny, 0.38, 0.28, 0.38, 0.72, 0.74, 0.50):
        return (255, 255, 255, 255)

    return (r, g, b, 255)


def _render_rgba(size: int, supersample: int = 4) -> bytes:
    """안티앨리어싱이 적용된 Top-Down RGBA 바이트열을 생성합니다."""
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
        raw_rows.append(0)  # filter type 0
        raw_rows.extend(rgba[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _encode_bmp_dib(size: int, rgba: bytes) -> bytes:
    """32-bit BGRA DIB + 1-bpp AND 마스크 (tkinter iconbitmap 및 구형 툴 호환)."""
    header = struct.pack(
        "<IIIHHIIIIII",
        40,  # biSize
        size,  # biWidth
        size * 2,  # biHeight (XOR + AND)
        1,  # biPlanes
        32,  # biBitCount
        0,  # biCompression (BI_RGB)
        size * size * 4,  # biSizeImage
        0,
        0,
        0,
        0,
    )
    xor_mask = bytearray(size * size * 4)
    and_stride = ((size + 31) // 32) * 4
    and_mask = bytearray(and_stride * size)

    for y in range(size):
        src_y = size - 1 - y  # bottom-up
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
    """지정한 크기들을 포함한 Windows `.ico` 바이너리를 생성합니다."""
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
    """아이콘 파일이 없으면 생성하고 경로를 반환합니다."""
    target = path or DEFAULT_ICON_PATH
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(build_ico_bytes())
    return target


if __name__ == "__main__":
    out = ensure_icon()
    print(f"아이콘 생성 완료: {out}")

