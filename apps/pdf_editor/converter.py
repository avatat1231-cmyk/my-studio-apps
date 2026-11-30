"""PDF ↔ 이미지(PNG/JPG) 및 PDF → Word(.docx) 변환 모듈."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import fitz
from PIL import Image


def pdf_to_images(
    pdf_path: Path | str,
    output_dir: Path | str,
    *,
    fmt: str = "png",
    dpi: int = 200,
    page_indices: Sequence[int] | None = None,
    prefix: str | None = None,
) -> list[Path]:
    """PDF 페이지를 PNG 또는 JPG 이미지 파일로 내보냅니다."""
    src = Path(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = fmt.lower().lstrip(".")
    if ext not in ("png", "jpg", "jpeg"):
        raise ValueError(f"지원하지 않는 이미지 형식입니다: {fmt}")

    stem = prefix or src.stem
    scale = dpi / 72.0
    created: list[Path] = []

    doc = fitz.open(src)
    try:
        targets = list(range(len(doc))) if page_indices is None else list(page_indices)
        pad = max(2, len(str(len(doc))))
        for idx in targets:
            page = doc[idx]
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            out_file = out_dir / f"{stem}_p{idx + 1:0{pad}d}.{ext}"
            if ext == "png":
                pix.save(out_file)
            else:
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                img.save(out_file, format="JPEG", quality=92)
            created.append(out_file)
    finally:
        doc.close()

    return created


def images_to_pdf(image_paths: Sequence[Path | str], output_pdf: Path | str) -> Path:
    """여러 이미지 파일을 순서대로 합쳐 하나의 PDF로 생성합니다."""
    if not image_paths:
        raise ValueError("변환할 이미지 파일이 없습니다.")

    out = Path(output_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = fitz.open()
    try:
        for img_path in image_paths:
            with Image.open(img_path) as im:
                rgb = im.convert("RGB")
                w_px, h_px = rgb.size
                # 96 DPI 기준으로 PDF 포인트 크기 계산
                w_pt = w_px * 72.0 / 96.0
                h_pt = h_px * 72.0 / 96.0
                page = doc.new_page(width=w_pt, height=h_pt)
                import io

                buf = io.BytesIO()
                rgb.save(buf, format="PNG")
                page.insert_image(fitz.Rect(0, 0, w_pt, h_pt), stream=buf.getvalue())
        doc.save(out, deflate=True, garbage=3)
    finally:
        doc.close()

    return out


def pdf_to_word(
    pdf_path: Path | str,
    output_docx: Path | str,
    *,
    start: int = 0,
    end: int | None = None,
) -> Path:
    """PDF 파일을 Word(.docx) 문서로 변환합니다."""
    from pdf2docx import Converter

    src = Path(pdf_path)
    out = Path(output_docx)
    out.parent.mkdir(parents=True, exist_ok=True)

    cv = Converter(str(src))
    try:
        cv.convert(str(out), start=start, end=end)
    finally:
        cv.close()

    return out
