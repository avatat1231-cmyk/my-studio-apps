"""Windows 네이티브 프린터 기본 설정(DEVMODEW: 스테이플러·용지함·양면·펀칭 등) 및 GDI 인쇄 모듈."""

from __future__ import annotations

import ctypes
import struct
import sys
from ctypes import wintypes
from typing import Callable, Sequence

from PySide6.QtGui import QImage

from apps.pdf_editor.engine import PdfDocument

DM_OUT_BUFFER = 0x02
DM_IN_PROMPT = 0x04
DM_IN_BUFFER = 0x08
IDOK = 1

HORZRES = 8
VERTRES = 10
LOGPIXELSX = 88
LOGPIXELSY = 90
HALFTONE = 4
DIB_RGB_COLORS = 0
SRCCOPY = 0x00CC0020


class _DOCINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_int),
        ("lpszDocName", wintypes.LPCWSTR),
        ("lpszOutput", wintypes.LPCWSTR),
        ("lpszDatatype", wintypes.LPCWSTR),
        ("fwType", wintypes.DWORD),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


def is_windows_print_supported() -> bool:
    return sys.platform == "win32"


def summarize_devmode(devmode_bytes: bytes) -> dict[str, object]:
    """Win32 DEVMODEW 바이트 버퍼에서 방향·매수·컬러·양면·드라이버 추가 설정 크기를 요약합니다."""
    if len(devmode_bytes) < 96:
        return {"valid": False}
    dm_size, dm_driver_extra = struct.unpack_from("<HH", devmode_bytes, 68)
    orientation = struct.unpack_from("<h", devmode_bytes, 76)[0]
    copies = struct.unpack_from("<h", devmode_bytes, 86)[0]
    color = struct.unpack_from("<h", devmode_bytes, 92)[0]
    duplex = struct.unpack_from("<h", devmode_bytes, 94)[0]
    return {
        "valid": True,
        "dm_size": dm_size,
        "dm_driver_extra": dm_driver_extra,
        "orientation": "landscape" if orientation == 2 else "portrait",
        "copies": max(1, copies),
        "grayscale": color == 1,
        "duplex": {1: "단면", 2: "양면(긴쪽)", 3: "양면(짧은쪽)"}.get(duplex, "기본"),
    }


def open_printer_properties_dialog(
    printer_name: str,
    *,
    hwnd: int = 0,
    existing_devmode: bytes | None = None,
) -> bytes | None:
    """제조사 프린터 드라이버의 기본 설정 대화상자(스테이플러·용지함·펀칭 등)를 열고 수정된 DEVMODEW를 반환합니다."""
    if not is_windows_print_supported():
        raise RuntimeError("Windows 환경에서만 프린터 기본 설정 창을 열 수 있습니다.")

    winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    winspool.OpenPrinterW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p]
    winspool.OpenPrinterW.restype = wintypes.BOOL
    winspool.ClosePrinter.argtypes = [wintypes.HANDLE]
    winspool.ClosePrinter.restype = wintypes.BOOL
    winspool.DocumentPropertiesW.argtypes = [
        wintypes.HWND,
        wintypes.HANDLE,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    winspool.DocumentPropertiesW.restype = wintypes.LONG

    h_printer = wintypes.HANDLE()
    if not winspool.OpenPrinterW(printer_name, ctypes.byref(h_printer), None):
        raise RuntimeError(f"프린터를 열 수 없습니다: {printer_name}")

    try:
        needed = winspool.DocumentPropertiesW(hwnd, h_printer, printer_name, None, None, 0)
        if needed <= 0:
            raise RuntimeError(f"프린터 설정 크기를 확인할 수 없습니다: {printer_name}")

        buf_in = ctypes.create_string_buffer(needed)
        if existing_devmode is not None and len(existing_devmode) == needed:
            ctypes.memmove(buf_in, existing_devmode, needed)
        else:
            rc_init = winspool.DocumentPropertiesW(
                hwnd, h_printer, printer_name, buf_in, None, DM_OUT_BUFFER
            )
            if rc_init < 0:
                raise RuntimeError("프린터 기본 설정을 불러오지 못했습니다.")

        buf_out = ctypes.create_string_buffer(needed)
        rc = winspool.DocumentPropertiesW(
            hwnd,
            h_printer,
            printer_name,
            buf_out,
            buf_in,
            DM_IN_PROMPT | DM_IN_BUFFER | DM_OUT_BUFFER,
        )
        if rc == IDOK:
            return bytes(buf_out.raw)
        return None
    finally:
        winspool.ClosePrinter(h_printer)


def compute_draw_rect(
    page_w_pt: float,
    page_h_pt: float,
    img_w: float,
    img_h: float,
    target_w: float,
    target_h: float,
    dpi_x: float,
    dpi_y: float,
    *,
    scale_mode: str = "fit",
    custom_scale_pct: float = 100.0,
) -> tuple[float, float, float, float]:
    """인쇄 크기 모드(fit / actual / custom %)에 따른 출력 사각형 (x, y, w, h)을 계산합니다."""
    if scale_mode == "fit":
        scale = min(target_w / max(img_w, 1.0), target_h / max(img_h, 1.0))
        draw_w = img_w * scale
        draw_h = img_h * scale
    else:
        ratio = 1.0 if scale_mode == "actual" else max(0.1, min(5.0, custom_scale_pct / 100.0))
        draw_w = page_w_pt * (dpi_x / 72.0) * ratio
        draw_h = page_h_pt * (dpi_y / 72.0) * ratio

    draw_x = (target_w - draw_w) / 2.0
    draw_y = (target_h - draw_h) / 2.0
    return (draw_x, draw_y, draw_w, draw_h)


def print_document_via_win32_gdi(
    doc: PdfDocument,
    printer_name: str,
    page_indices: Sequence[int],
    devmode_bytes: bytes,
    *,
    scale_mode: str = "fit",
    custom_scale_pct: float = 100.0,
    grayscale: bool = False,
    doc_name: str = "PDF Studio 문서",
    progress_cb: Callable[[int, int], None] | None = None,
) -> int:
    """사용자가 프린터 기본 설정(스테이플러 등)에서 지정한 DEVMODEW를 그대로 유지해 GDI로 인쇄합니다."""
    indices = list(page_indices)
    if not indices:
        return 0
    if not is_windows_print_supported():
        raise RuntimeError("Windows 환경에서만 GDI 드라이버 인쇄를 지원합니다.")

    gdi32 = ctypes.WinDLL("gdi32.dll", use_last_error=True)
    gdi32.CreateDCW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
    gdi32.CreateDCW.restype = wintypes.HDC
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.GetDeviceCaps.restype = ctypes.c_int
    gdi32.StartDocW.argtypes = [wintypes.HDC, ctypes.POINTER(_DOCINFOW)]
    gdi32.StartDocW.restype = ctypes.c_int
    gdi32.EndDoc.argtypes = [wintypes.HDC]
    gdi32.EndDoc.restype = ctypes.c_int
    gdi32.StartPage.argtypes = [wintypes.HDC]
    gdi32.StartPage.restype = ctypes.c_int
    gdi32.EndPage.argtypes = [wintypes.HDC]
    gdi32.EndPage.restype = ctypes.c_int
    gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.SetStretchBltMode.restype = ctypes.c_int
    gdi32.StretchDIBits.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
        wintypes.DWORD,
    ]
    gdi32.StretchDIBits.restype = ctypes.c_int

    dm_buf = ctypes.create_string_buffer(devmode_bytes, len(devmode_bytes))
    hdc = gdi32.CreateDCW("WINSPOOL", printer_name, None, dm_buf)
    if not hdc:
        raise RuntimeError(f"프린터 출력 장치(DC)를 열 수 없습니다: {printer_name}")

    printed = 0
    doc_started = False
    try:
        target_w = float(gdi32.GetDeviceCaps(hdc, HORZRES))
        target_h = float(gdi32.GetDeviceCaps(hdc, VERTRES))
        dpi_x = float(gdi32.GetDeviceCaps(hdc, LOGPIXELSX) or 300)
        dpi_y = float(gdi32.GetDeviceCaps(hdc, LOGPIXELSY) or 300)
        render_dpi = max(150.0, min(dpi_x, 300.0))
        zoom = render_dpi / 72.0

        di = _DOCINFOW()
        di.cbSize = ctypes.sizeof(_DOCINFOW)
        di.lpszDocName = doc_name
        if gdi32.StartDocW(hdc, ctypes.byref(di)) <= 0:
            raise RuntimeError("프린터 인쇄 작업(StartDoc)을 시작하지 못했습니다.")
        doc_started = True
        gdi32.SetStretchBltMode(hdc, HALFTONE)

        total = len(indices)
        for i, page_idx in enumerate(indices):
            if gdi32.StartPage(hdc) <= 0:
                raise RuntimeError(f"{page_idx + 1}페이지 인쇄(StartPage)에 실패했습니다.")

            png_bytes = doc.render_page_png(page_idx, zoom=zoom)
            img = QImage.fromData(png_bytes, "PNG")
            if img.isNull():
                raise RuntimeError(f"{page_idx + 1}페이지 이미지를 생성하지 못했습니다.")
            if grayscale:
                img = img.convertToFormat(QImage.Format.Format_Grayscale8)
            img32 = img.convertToFormat(QImage.Format.Format_RGB32)
            w_px = img32.width()
            h_px = img32.height()
            raw_bits = bytes(img32.constBits())

            page_w_pt, page_h_pt = doc.page_size(page_idx)
            draw_x, draw_y, draw_w, draw_h = compute_draw_rect(
                page_w_pt,
                page_h_pt,
                float(w_px),
                float(h_px),
                target_w,
                target_h,
                dpi_x,
                dpi_y,
                scale_mode=scale_mode,
                custom_scale_pct=custom_scale_pct,
            )

            bmi = _BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = w_px
            bmi.bmiHeader.biHeight = -h_px  # Top-down 32-bit BGRA DIB
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0  # BI_RGB

            gdi32.StretchDIBits(
                hdc,
                int(round(draw_x)),
                int(round(draw_y)),
                max(1, int(round(draw_w))),
                max(1, int(round(draw_h))),
                0,
                0,
                w_px,
                h_px,
                raw_bits,
                ctypes.byref(bmi),
                DIB_RGB_COLORS,
                SRCCOPY,
            )
            gdi32.EndPage(hdc)
            printed += 1
            if progress_cb is not None:
                progress_cb(i + 1, total)
    finally:
        if doc_started:
            gdi32.EndDoc(hdc)
        gdi32.DeleteDC(hdc)

    return printed
