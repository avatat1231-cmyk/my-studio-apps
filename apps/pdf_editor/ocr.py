"""RapidOCR(ONNX) 기반 스캔 PDF OCR 및 검색 가능한 PDF 생성 모듈."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import fitz

from apps.pdf_editor.engine import find_korean_font_path

_OCR_ENGINE = None


@dataclass(frozen=True)
class OcrLine:
    """OCR로 인식된 한 줄 텍스트와 픽셀 좌표 박스."""

    bbox_px: tuple[float, float, float, float]
    text: str
    score: float


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def ocr_image_bytes(png_bytes: bytes) -> list[OcrLine]:
    """PNG 이미지 바이트에서 텍스트와 좌표 목록을 추출합니다."""
    engine = _get_ocr_engine()
    result, _ = engine(png_bytes)
    lines: list[OcrLine] = []
    if not result:
        return lines
    for box, text, score in result:
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        lines.append(
            OcrLine(
                bbox_px=(min(xs), min(ys), max(xs), max(ys)),
                text=str(text),
                score=float(score),
            )
        )
    return lines


def ocr_pdf_pages(
    pdf_source: Path | str | fitz.Document,
    *,
    page_indices: Sequence[int] | None = None,
    dpi: int = 200,
    progress_cb: Callable[[int, int], None] | None = None,
) -> dict[int, list[OcrLine]]:
    """PDF 페이지들을 렌더링하여 OCR 결과(페이지별 OcrLine 목록)를 반환합니다."""
    owns_doc = not isinstance(pdf_source, fitz.Document)
    doc = fitz.open(Path(pdf_source)) if owns_doc else pdf_source
    try:
        targets = list(range(len(doc))) if page_indices is None else list(page_indices)
        scale = dpi / 72.0
        output: dict[int, list[OcrLine]] = {}
        total = len(targets)
        for step, idx in enumerate(targets, start=1):
            page = doc[idx]
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            output[idx] = ocr_image_bytes(pix.tobytes("png"))
            if progress_cb is not None:
                progress_cb(step, total)
        return output
    finally:
        if owns_doc:
            doc.close()


def format_ocr_text(results: dict[int, list[OcrLine]]) -> str:
    """페이지별 OCR 결과를 읽기 좋은 문자열로 정리합니다."""
    chunks: list[str] = []
    for idx in sorted(results.keys()):
        lines = [item.text for item in results[idx] if item.text.strip()]
        body = "\n".join(lines) if lines else "(인식된 텍스트 없음)"
        chunks.append(f"=== {idx + 1} 페이지 ===\n{body}")
    return "\n\n".join(chunks)


def make_searchable_pdf(
    pdf_source: Path | str | fitz.Document,
    output_pdf: Path | str,
    *,
    page_indices: Sequence[int] | None = None,
    dpi: int = 200,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """스캔 PDF에 투명 텍스트 레이어(render_mode=3)를 덧입혀 검색 가능한 PDF로 저장합니다."""
    out = Path(output_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)

    owns_doc = not isinstance(pdf_source, fitz.Document)
    src_doc = fitz.open(Path(pdf_source)) if owns_doc else pdf_source
    try:
        work_bytes = src_doc.tobytes(deflate=True)
    finally:
        if owns_doc:
            src_doc.close()

    doc = fitz.open(stream=work_bytes, filetype="pdf")
    try:
        targets = list(range(len(doc))) if page_indices is None else list(page_indices)
        scale = dpi / 72.0
        font_path = find_korean_font_path()
        fontname = "ocr_kr" if font_path else "helv"

        total = len(targets)
        for step, idx in enumerate(targets, start=1):
            page = doc[idx]
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            lines = ocr_image_bytes(pix.tobytes("png"))
            if font_path:
                page.insert_font(fontname=fontname, fontfile=str(font_path))
            for item in lines:
                if not item.text.strip():
                    continue
                x0, y0, x1, y1 = item.bbox_px
                pt_x0 = x0 / scale
                pt_y1 = y1 / scale
                box_h = max(6.0, (y1 - y0) / scale)
                fontsize = max(6.0, min(48.0, box_h * 0.85))
                page.insert_text(
                    fitz.Point(pt_x0, pt_y1),
                    item.text,
                    fontsize=fontsize,
                    fontname=fontname,
                    render_mode=3,  # 투명 텍스트 레이어 (화면에는 안 보이고 검색/복사만 가능)
                )
            if progress_cb is not None:
                progress_cb(step, total)

        doc.save(out, deflate=True, garbage=3)
    finally:
        doc.close()

    return out
