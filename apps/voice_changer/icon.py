"""외부 이미지 라이브러리 없이 Windows용 다중 해상도 Voice Studio 아이콘(.ico) 생성."""

from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

DEFAULT_ICON_PATH = Path(__file__).resolve().parent / "voice_changer.ico"


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _rounded_rect(nx: float, ny: float, margin: float = 0.06, radius: float = 0.22) -> bool:
    x0, x1 = margin, 1.0 - margin
    y0, y1 = margin, 1.0 - margin
    if nx < x0 or nx > x1 or ny < y0 or ny > y1:
        return False
    cx = min(max(nx, x0 + radius), x1 - radius)
    cy = min(max(ny, y0 + radius), y1 - radius)
    return math.hypot(nx - cx, ny - cy) <= radius


def _sample_rgba(nx: float, ny: float) -> tuple[int, int, int, int]:
    if not _rounded_rect(nx, ny):
        return (0, 0, 0, 0)

    # 바이올렛-블루 그라데이션 배경
    t = min(1.0, max(0.0, 0.35 * nx + 0.65 * ny))
    r = int(_lerp(124, 37, t))
    g = int(_lerp(58, 99, t))
    b = int(_lerp(237, 235, t))

    # 중앙 마이크 캡슐
    if _rounded_rect(nx, ny, margin=0.0, radius=0.10):
        pass
    if 0.40 <= nx <= 0.60 and 0.22 <= ny <= 0.56:
        cx, cy = 0.50, min(max(ny, 0.32), 0.46)
        if math.hypot(nx - cx, ny - cy) <= 0.10:
            return (255, 255, 255, 255)
    # 마이크 U자 홀더
    dist_arc = math.hypot(nx - 0.50, ny - 0.46)
    if ny >= 0.44 and 0.155 <= dist_arc <= 0.195:
        return (255, 255, 255, 255)
    # 마이크 스탠드 및 받침
    if 0.48 <= nx <= 0.52 and 0.63 <= ny <= 0.77:
        return (255, 255, 255, 255)
    if 0.36 <= nx <= 0.64 and 0.75 <= ny <= 0.80:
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
            off = (y * size + x) * 4
            if avg_a > 0:
                pixels[off] = min(255, acc_r // acc_a)
                pixels[off + 1] = min(255, acc_g // acc_a)
                pixels[off + 2] = min(255, acc_b // acc_a)
            pixels[off + 3] = avg_a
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
    header = struct.pack("<IIIHHIIIIII", 40, size, size * 2, 1, 32, 0, size * size * 4, 0, 0, 0, 0)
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
    frames = []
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
    return header + bytes(directory) + b"".join(p for _, p in frames)


def ensure_icon(path: Path | None = None) -> Path:
    if path is None:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            bundled = Path(meipass) / "apps" / "voice_changer" / "voice_changer.ico"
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
