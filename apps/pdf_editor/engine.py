"""PyMuPDF(fitz) 기반 PDF 문서 모델 및 편집 엔진."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import fitz  # PyMuPDF

RectTuple = tuple[float, float, float, float]
PointTuple = tuple[float, float]
RGBTuple = tuple[float, float, float]

_KOREAN_FONT_CANDIDATES = (
    "malgun.ttf",
    "malgunbd.ttf",
    "NanumGothic.ttf",
    "gulim.ttc",
    "batang.ttc",
    "arialuni.ttf",
)


def find_korean_font_path() -> Path | None:
    """Windows 시스템 폰트 폴더에서 한글 지원 TTF/TTC 폰트를 찾습니다."""
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    font_dirs = [
        windir / "Fonts",
        Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts",
    ]
    for folder in font_dirs:
        if not folder.exists():
            continue
        for name in _KOREAN_FONT_CANDIDATES:
            candidate = folder / name
            if candidate.exists():
                return candidate
    return None


def list_system_fonts() -> list[dict[str, object]]:
    """PC에 설치된 TTF/TTC/OTF 글꼴 목록을 수집하고 옛한글(중세국어) 지원 여부를 판별합니다."""
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    font_dirs = [
        windir / "Fonts",
        Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts",
    ]
    seen_names: set[str] = set()
    fonts: list[dict[str, object]] = []
    for folder in font_dirs:
        if not folder.exists():
            continue
        for p in sorted(folder.iterdir()):
            if p.suffix.lower() not in (".ttf", ".ttc", ".otf"):
                continue
            try:
                font = fitz.Font(fontfile=str(p))
                disp_name = (font.name or p.stem).strip()
                if disp_name in seen_names:
                    continue
                seen_names.add(disp_name)
                has_modern = bool(font.has_glyph(0xAC00))  # '가'
                has_old = bool(font.has_glyph(0x119E) and font.has_glyph(0x1100))  # 아래아 'ㆍ' + 초성 'ᄀ'
                if not has_modern and not has_old:
                    continue
                fonts.append(
                    {
                        "name": disp_name,
                        "filename": p.name,
                        "path": str(p),
                        "old_hangul": has_old,
                    }
                )
            except Exception:
                continue

    fonts.sort(key=lambda item: (not bool(item["old_hangul"]), str(item["name"]).lower()))
    return fonts


def _has_old_hangul_or_broken(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            0x1100 <= code <= 0x11FF
            or 0x3130 <= code <= 0x318F
            or 0xA960 <= code <= 0xA97F
            or 0xD7B0 <= code <= 0xD7FF
            or code == 0xFFFD
        ):
            return True
    return False


def _int_color_to_rgb(color_int: int) -> RGBTuple:
    r = ((color_int >> 16) & 0xFF) / 255.0
    g = ((color_int >> 8) & 0xFF) / 255.0
    b = (color_int & 0xFF) / 255.0
    return (r, g, b)


def parse_page_ranges(expr: str, total_pages: int) -> list[int]:
    """'1-3, 5, 8-10' 형식의 1-기반 페이지 범위 문자열을 0-기반 인덱스 목록으로 변환합니다."""
    if total_pages <= 0:
        raise ValueError("문서에 페이지가 없습니다.")
    cleaned = expr.strip()
    if not cleaned:
        raise ValueError("페이지 범위를 입력해 주세요.")

    indices: list[int] = []
    seen: set[int] = set()
    for token in cleaned.split(","):
        part = token.strip()
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-", 1)
            try:
                start = int(bounds[0].strip())
                end = int(bounds[1].strip())
            except ValueError as exc:
                raise ValueError(f"잘못된 페이지 범위입니다: '{part}'") from exc
            if start > end:
                start, end = end, start
            if start < 1 or end > total_pages:
                raise ValueError(
                    f"페이지 범위({start}-{end})가 전체 페이지 수(1-{total_pages})를 벗어났습니다."
                )
            for p in range(start - 1, end):
                if p not in seen:
                    seen.add(p)
                    indices.append(p)
        else:
            try:
                page_num = int(part)
            except ValueError as exc:
                raise ValueError(f"잘못된 페이지 번호입니다: '{part}'") from exc
            if page_num < 1 or page_num > total_pages:
                raise ValueError(
                    f"페이지 번호({page_num})가 전체 페이지 수(1-{total_pages})를 벗어났습니다."
                )
            idx = page_num - 1
            if idx not in seen:
                seen.add(idx)
                indices.append(idx)

    if not indices:
        raise ValueError("선택된 페이지가 없습니다.")
    return indices


def format_page_ranges(indices: Sequence[int]) -> str:
    """0-기반 페이지 인덱스 목록을 '1-3, 5, 8-9' 형식의 1-기반 문자열로 변환합니다."""
    unique = sorted({int(i) for i in indices if i >= 0})
    if not unique:
        return ""
    parts: list[str] = []
    start = prev = unique[0]
    for idx in unique[1:]:
        if idx == prev + 1:
            prev = idx
        else:
            parts.append(f"{start + 1}" if start == prev else f"{start + 1}-{prev + 1}")
            start = prev = idx
    parts.append(f"{start + 1}" if start == prev else f"{start + 1}-{prev + 1}")
    return ", ".join(parts)


@dataclass(frozen=True)
class TextBlockInfo:
    """페이지 내 편집 가능한 텍스트 블록 정보."""

    bbox: RectTuple
    text: str
    fontsize: float


@dataclass(frozen=True)
class TextCharInfo:
    """페이지 내 드래그 선택 가능한 단일 문자 위치 정보."""

    bbox: RectTuple
    char: str
    line_id: tuple[int, int]


class PdfDocument:
    """Undo/Redo 히스토리와 한글 폰트 지원을 포함한 PDF 편집 엔진."""

    MAX_HISTORY = 25

    def __init__(self, doc: fitz.Document | None = None, file_path: Path | None = None) -> None:
        self._doc: fitz.Document = doc if doc is not None else fitz.open()
        self.file_path: Path | None = file_path
        self.modified: bool = False
        self._undo_stack: list[bytes] = []
        self._redo_stack: list[bytes] = []
        self._font_path: Path | None = find_korean_font_path()

    @classmethod
    def open(cls, path: Path | str, password: str | None = None) -> "PdfDocument":
        target = Path(path)
        doc = fitz.open(target)
        if doc.needs_pass:
            if not password or not doc.authenticate(password):
                doc.close()
                raise PermissionError("비밀번호가 필요하거나 올바르지 않습니다.")
        return cls(doc=doc, file_path=target)

    @classmethod
    def new_blank(cls, width: float = 595.0, height: float = 842.0) -> "PdfDocument":
        doc = fitz.open()
        doc.new_page(width=width, height=height)
        return cls(doc=doc, file_path=None)

    def close(self) -> None:
        if not self._doc.is_closed:
            self._doc.close()

    @property
    def raw(self) -> fitz.Document:
        return self._doc

    @property
    def page_count(self) -> int:
        return len(self._doc)

    @property
    def is_encrypted(self) -> bool:
        return bool(self._doc.is_encrypted)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def _snapshot(self) -> bytes:
        return self._doc.tobytes(deflate=True)

    def _push_undo(self) -> None:
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > self.MAX_HISTORY:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self.modified = True

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(self._snapshot())
        prev_bytes = self._undo_stack.pop()
        self._doc.close()
        self._doc = fitz.open(stream=prev_bytes, filetype="pdf")
        self.modified = True
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(self._snapshot())
        next_bytes = self._redo_stack.pop()
        self._doc.close()
        self._doc = fitz.open(stream=next_bytes, filetype="pdf")
        self.modified = True
        return True

    def _get_page(self, page_idx: int) -> fitz.Page:
        if page_idx < 0 or page_idx >= self.page_count:
            raise IndexError(f"페이지 인덱스 범위 오류: {page_idx}")
        return self._doc[page_idx]

    # ------------------------------------------------------------------
    # 렌더링 및 영역 스크린샷
    # ------------------------------------------------------------------
    def page_size(self, page_idx: int) -> tuple[float, float]:
        rect = self._get_page(page_idx).rect
        return (float(rect.width), float(rect.height))

    def render_page_png(self, page_idx: int, zoom: float = 1.5) -> bytes:
        page = self._get_page(page_idx)
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        return pix.tobytes("png")

    def render_thumbnail_png(self, page_idx: int, max_width: int = 130) -> bytes:
        page = self._get_page(page_idx)
        scale = max_width / max(page.rect.width, 1.0)
        mat = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        return pix.tobytes("png")

    def capture_region_png(
        self,
        page_idx: int,
        rect_pts: RectTuple,
        dpi: int = 250,
    ) -> bytes:
        """페이지 내 지정 영역(PDF 포인트 좌표)을 고해상도 PNG로 캡처합니다."""
        page = self._get_page(page_idx)
        clip = fitz.Rect(*rect_pts).normalize()
        clip = clip & page.rect
        if clip.is_empty or clip.width < 1 or clip.height < 1:
            raise ValueError("캡처 영역이 너무 작거나 페이지 밖입니다.")
        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, alpha=False)
        return pix.tobytes("png")

    def save_page_as_image(
        self,
        page_idx: int,
        output_path: Path | str,
        *,
        fmt: str | None = None,
        dpi: int = 200,
    ) -> Path:
        """지정한 페이지를 PNG 또는 JPG 이미지 파일로 저장합니다."""
        page = self._get_page(page_idx)
        out = Path(output_path)
        ext = (fmt or out.suffix or "png").lower().lstrip(".")
        if ext == "jpeg":
            ext = "jpg"
        if ext not in ("png", "jpg"):
            raise ValueError(f"지원하지 않는 이미지 형식입니다: {ext}")
        if out.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            out = out.with_suffix(f".{ext}")
        out.parent.mkdir(parents=True, exist_ok=True)

        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        if ext == "png":
            pix.save(out)
        else:
            from PIL import Image

            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            img.save(out, format="JPEG", quality=92)
        return out

    # ------------------------------------------------------------------
    # 페이지 관리 (병합/분할/회전/삭제/순서변경)
    # ------------------------------------------------------------------
    def rotate_page(self, page_idx: int, delta_deg: int = 90) -> None:
        self.rotate_pages([page_idx], delta_deg)

    def rotate_pages(self, page_indices: Sequence[int], delta_deg: int = 90) -> None:
        unique = sorted({int(i) for i in page_indices})
        if not unique:
            return
        for idx in unique:
            self._get_page(idx)
        self._push_undo()
        for idx in unique:
            page = self._get_page(idx)
            page.set_rotation((page.rotation + delta_deg) % 360)

    def delete_page(self, page_idx: int) -> None:
        self.delete_pages([page_idx])

    def delete_pages(self, page_indices: Sequence[int]) -> None:
        unique = sorted({int(i) for i in page_indices})
        if not unique:
            return
        if len(unique) >= self.page_count:
            raise ValueError("최소 1개 이상의 페이지가 남아 있어야 합니다.")
        for idx in unique:
            self._get_page(idx)
        self._push_undo()
        for idx in reversed(unique):
            self._doc.delete_page(idx)

    def duplicate_page(self, page_idx: int) -> int:
        self._get_page(page_idx)
        self._push_undo()
        self._doc.fullcopy_page(page_idx, to=page_idx + 1)
        return page_idx + 1

    def insert_blank_page(
        self,
        index: int = -1,
        width: float = 595.0,
        height: float = 842.0,
    ) -> int:
        self._push_undo()
        pno = index if 0 <= index <= self.page_count else self.page_count
        self._doc.new_page(pno=pno, width=width, height=height)
        return pno

    def move_page(self, from_idx: int, to_idx: int) -> None:
        if from_idx == to_idx:
            return
        self._get_page(from_idx)
        if to_idx < 0 or to_idx >= self.page_count:
            raise IndexError(f"대상 페이지 인덱스 범위 오류: {to_idx}")
        self._push_undo()
        # fitz.Document.move_page는 뒤로 이동 시 to+1 규칙을 사용하므로 select로 명확히 재배치
        order = list(range(self.page_count))
        moved = order.pop(from_idx)
        order.insert(to_idx, moved)
        self._doc.select(order)

    def append_pdf(self, other_path: Path | str, password: str | None = None) -> int:
        """다른 PDF 파일의 모든 페이지를 현재 문서 끝에 합칩니다."""
        src = fitz.open(Path(other_path))
        try:
            if src.needs_pass and (not password or not src.authenticate(password)):
                raise PermissionError(f"암호화된 PDF입니다: {other_path}")
            added = len(src)
            self._push_undo()
            self._doc.insert_pdf(src)
            return added
        finally:
            src.close()

    @staticmethod
    def merge_files(paths: Sequence[Path | str], output_path: Path | str) -> Path:
        """여러 PDF 파일을 순서대로 합쳐 새 파일로 저장합니다."""
        if not paths:
            raise ValueError("병합할 PDF 파일이 없습니다.")
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        merged = fitz.open()
        try:
            for p in paths:
                src = fitz.open(Path(p))
                try:
                    merged.insert_pdf(src)
                finally:
                    src.close()
            merged.save(out, deflate=True, garbage=3)
        finally:
            merged.close()
        return out

    def extract_pages(self, page_indices: Sequence[int], output_path: Path | str) -> Path:
        """지정한 페이지 인덱스만 추출하여 새 PDF로 저장합니다."""
        if not page_indices:
            raise ValueError("추출할 페이지가 없습니다.")
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        new_doc = fitz.open()
        try:
            for idx in page_indices:
                self._get_page(idx)
                new_doc.insert_pdf(self._doc, from_page=idx, to_page=idx)
            new_doc.save(out, deflate=True, garbage=3)
        finally:
            new_doc.close()
        return out

    def split_all_pages(self, output_dir: Path | str, prefix: str = "page") -> list[Path]:
        """모든 페이지를 개별 PDF 파일로 분할 저장합니다."""
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        created: list[Path] = []
        width = max(2, len(str(self.page_count)))
        for idx in range(self.page_count):
            target = out_dir / f"{prefix}_{idx + 1:0{width}d}.pdf"
            self.extract_pages([idx], target)
            created.append(target)
        return created

    # ------------------------------------------------------------------
    # 텍스트 검색 · 추가 · 기존 텍스트 수정 · 이미지/서명 삽입
    # ------------------------------------------------------------------
    def search_text(self, query: str) -> dict[int, list[RectTuple]]:
        """문서 전체에서 검색어가 일치하는 영역(페이지별 Rect 목록)을 반환합니다."""
        q = query.strip()
        if not q:
            return {}
        results: dict[int, list[RectTuple]] = {}
        for idx in range(self.page_count):
            rects = self._doc[idx].search_for(q)
            if rects:
                results[idx] = [(r.x0, r.y0, r.x1, r.y1) for r in rects]
        return results

    def get_text_blocks(self, page_idx: int) -> list[TextBlockInfo]:
        """페이지 내 텍스트 블록 목록(위치, 내용, 대표 폰트 크기)을 반환합니다."""
        page = self._get_page(page_idx)
        data = page.get_text("dict")
        blocks: list[TextBlockInfo] = []
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            lines_text: list[str] = []
            sizes: list[float] = []
            for line in block.get("lines", []):
                spans_text: list[str] = []
                for span in line.get("spans", []):
                    t = span.get("text", "")
                    if t:
                        spans_text.append(t)
                        sizes.append(float(span.get("size", 11.0)))
                if spans_text:
                    lines_text.append("".join(spans_text))
            joined = "\n".join(lines_text).strip()
            if not joined:
                continue
            x0, y0, x1, y1 = block["bbox"]
            avg_size = sum(sizes) / len(sizes) if sizes else 11.0
            blocks.append(TextBlockInfo(bbox=(x0, y0, x1, y1), text=joined, fontsize=avg_size))
        return blocks

    def page_has_selectable_text(self, page_idx: int) -> bool:
        """해당 페이지에 선택 가능한 텍스트 레이어가 있는지 반환합니다."""
        return bool(self._get_page(page_idx).get_text("text").strip())

    def get_text_chars(self, page_idx: int) -> list[TextCharInfo]:
        """페이지 내 모든 문자의 좌표와 줄 번호를 읽기 순서대로 반환합니다."""
        page = self._get_page(page_idx)
        data = page.get_text("rawdict")
        chars: list[TextCharInfo] = []
        for b_idx, block in enumerate(data.get("blocks", [])):
            if block.get("type") != 0:
                continue
            for l_idx, line in enumerate(block.get("lines", [])):
                line_id = (b_idx, l_idx)
                for span in line.get("spans", []):
                    for ch in span.get("chars", []):
                        c = ch.get("c", "")
                        if not c:
                            continue
                        x0, y0, x1, y1 = ch["bbox"]
                        chars.append(TextCharInfo(bbox=(x0, y0, x1, y1), char=c, line_id=line_id))
        return chars

    def apply_ocr_text_layer(
        self,
        page_indices: Sequence[int] | None = None,
        *,
        dpi: int = 200,
        progress_cb=None,
    ) -> int:
        """현재 열린 문서의 지정 페이지에 투명 OCR 텍스트 레이어를 직접 입힙니다."""
        from apps.pdf_editor.ocr import ocr_image_bytes

        targets = list(range(self.page_count)) if page_indices is None else sorted(set(page_indices))
        if not targets:
            return 0
        for idx in targets:
            self._get_page(idx)

        scale = dpi / 72.0
        # OCR 인식은 먼저 수행한 뒤 한 번에 Undo 스냅샷을 저장하고 적용
        recognized: dict[int, list] = {}
        total = len(targets)
        for step, idx in enumerate(targets, start=1):
            page = self._get_page(idx)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            recognized[idx] = ocr_image_bytes(pix.tobytes("png"))
            if progress_cb is not None:
                progress_cb(step, total)

        return self.embed_ocr_results(recognized, dpi=dpi)

    def embed_ocr_results(self, recognized: dict[int, list], *, dpi: int = 200) -> int:
        """이미 인식된 OCR 결과(페이지별 OcrLine 목록)를 현재 문서에 투명 텍스트 레이어로 삽입합니다."""
        if not recognized:
            return 0
        scale = dpi / 72.0
        self._push_undo()
        fontname, fontfile = self._font_kwargs()
        total_lines = 0
        for idx, lines in recognized.items():
            page = self._get_page(idx)
            if fontfile:
                page.insert_font(fontname=fontname, fontfile=fontfile)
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
                    render_mode=3,
                )
                total_lines += 1
        return total_lines

    def _font_kwargs(self) -> tuple[str, str | None]:
        if self._font_path and self._font_path.exists():
            return ("korean_ui", str(self._font_path))
        return ("helv", None)

    def insert_text(
        self,
        page_idx: int,
        point_pts: PointTuple,
        text: str,
        fontsize: float = 12.0,
        color: RGBTuple = (0.0, 0.0, 0.0),
    ) -> None:
        if not text.strip():
            return
        self._get_page(page_idx)
        self._push_undo()
        page = self._get_page(page_idx)
        fontname, fontfile = self._font_kwargs()
        if fontfile:
            page.insert_font(fontname=fontname, fontfile=fontfile)
        # 여러 줄 텍스트 지원
        lines = text.splitlines()
        x, y = point_pts
        line_height = fontsize * 1.35
        for i, line in enumerate(lines):
            page.insert_text(
                fitz.Point(x, y + i * line_height),
                line,
                fontsize=fontsize,
                fontname=fontname,
                color=color,
            )

    def replace_text_in_rect(
        self,
        page_idx: int,
        rect_pts: RectTuple,
        new_text: str,
        fontsize: float = 11.0,
        color: RGBTuple = (0.0, 0.0, 0.0),
        bg_color: RGBTuple = (1.0, 1.0, 1.0),
    ) -> None:
        """지정 영역의 기존 텍스트를 가리고(Redact) 새 텍스트로 대체합니다."""
        self._get_page(page_idx)
        rect = fitz.Rect(*rect_pts).normalize()
        if rect.is_empty:
            raise ValueError("편집 영역이 비어 있습니다.")
        self._push_undo()
        page = self._get_page(page_idx)

        # 기존 텍스트 제거 및 배경색 채우기
        padded = fitz.Rect(rect.x0 - 1, rect.y0 - 1, rect.x1 + 1, rect.y1 + 1)
        page.add_redact_annot(padded, fill=bg_color)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)

        if new_text.strip():
            fontname, fontfile = self._font_kwargs()
            if fontfile:
                page.insert_font(fontname=fontname, fontfile=fontfile)
            # 텍스트가 박스보다 약간 커도 잘리지 않도록 아래/오른쪽 여유 확보
            target_rect = fitz.Rect(
                rect.x0,
                rect.y0,
                max(rect.x1 + 40, rect.x0 + 120),
                max(rect.y1 + fontsize * 1.5, rect.y0 + fontsize * 2.0),
            ) & page.rect
            rc = page.insert_textbox(
                target_rect,
                new_text,
                fontsize=fontsize,
                fontname=fontname,
                color=color,
                align=fitz.TEXT_ALIGN_LEFT,
            )
            if rc < 0:
                # 박스가 부족하면 단일 시작점 기준 출력으로 폴백
                page.insert_text(
                    fitz.Point(rect.x0, rect.y0 + fontsize),
                    new_text.replace("\n", " "),
                    fontsize=fontsize,
                    fontname=fontname,
                    color=color,
                )

    def insert_image(
        self,
        page_idx: int,
        rect_pts: RectTuple,
        image_source: Path | str | bytes,
    ) -> None:
        """페이지의 지정 사각형 영역에 이미지(또는 투명 서명 PNG)를 삽입합니다."""
        self._get_page(page_idx)
        rect = fitz.Rect(*rect_pts).normalize()
        if rect.is_empty:
            raise ValueError("이미지 삽입 영역이 비어 있습니다.")
        self._push_undo()
        page = self._get_page(page_idx)
        if isinstance(image_source, (bytes, bytearray)):
            page.insert_image(rect, stream=bytes(image_source), keep_proportion=True)
        else:
            page.insert_image(rect, filename=str(image_source), keep_proportion=True)

    # ------------------------------------------------------------------
    # 주석 및 마크업
    # ------------------------------------------------------------------
    def add_markup(
        self,
        page_idx: int,
        rect_pts: RectTuple,
        kind: str = "highlight",
        color: RGBTuple | None = None,
    ) -> None:
        """형광펜(highlight), 밑줄(underline), 취소선(strikeout) 주석을 추가합니다."""
        self._get_page(page_idx)
        rect = fitz.Rect(*rect_pts).normalize()
        if rect.is_empty:
            return
        self._push_undo()
        page = self._get_page(page_idx)

        default_colors = {
            "highlight": (1.0, 0.92, 0.23),
            "underline": (0.12, 0.45, 0.92),
            "strikeout": (0.90, 0.20, 0.20),
        }
        chosen_color = color or default_colors.get(kind, (1.0, 0.92, 0.23))

        if kind == "highlight":
            annot = page.add_highlight_annot(rect)
        elif kind == "underline":
            annot = page.add_underline_annot(rect)
        elif kind == "strikeout":
            annot = page.add_strikeout_annot(rect)
        else:
            raise ValueError(f"지원하지 않는 마크업 종류입니다: {kind}")

        annot.set_colors(stroke=chosen_color)
        annot.update()

    def add_sticky_note(
        self,
        page_idx: int,
        point_pts: PointTuple,
        text: str,
        title: str = "메모",
    ) -> None:
        if not text.strip():
            return
        self._get_page(page_idx)
        self._push_undo()
        page = self._get_page(page_idx)
        annot = page.add_text_annot(fitz.Point(*point_pts), text, icon="Note")
        annot.set_info(title=title, content=text)
        annot.update()

    def add_shape(
        self,
        page_idx: int,
        shape_type: str,
        p1: PointTuple,
        p2: PointTuple,
        color: RGBTuple = (0.88, 0.16, 0.16),
        width: float = 2.0,
    ) -> None:
        """사각형(rect), 타원(oval), 직선(line), 화살표(arrow) 주석을 추가합니다."""
        self._get_page(page_idx)
        self._push_undo()
        page = self._get_page(page_idx)

        pt1, pt2 = fitz.Point(*p1), fitz.Point(*p2)
        rect = fitz.Rect(pt1, pt2).normalize()

        if shape_type == "rect":
            annot = page.add_rect_annot(rect)
        elif shape_type == "oval":
            annot = page.add_circle_annot(rect)
        elif shape_type in ("line", "arrow"):
            annot = page.add_line_annot(pt1, pt2)
            if shape_type == "arrow":
                annot.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_OPEN_ARROW)
        else:
            raise ValueError(f"지원하지 않는 도형 종류입니다: {shape_type}")

        annot.set_colors(stroke=color)
        annot.set_border(width=width)
        annot.update()

    def add_ink(
        self,
        page_idx: int,
        strokes: Sequence[Sequence[PointTuple]],
        color: RGBTuple = (0.88, 0.16, 0.16),
        width: float = 2.0,
    ) -> None:
        """자유 그리기(펜) 주석을 추가합니다."""
        cleaned = [list(s) for s in strokes if len(s) >= 2]
        if not cleaned:
            return
        self._get_page(page_idx)
        self._push_undo()
        page = self._get_page(page_idx)
        annot = page.add_ink_annot(cleaned)
        annot.set_colors(stroke=color)
        annot.set_border(width=width)
        annot.update()

    def delete_annot_at(self, page_idx: int, point_pts: PointTuple, tolerance: float = 6.0) -> bool:
        """지정 좌표를 포함하는 가장 위 주석을 삭제합니다."""
        page = self._get_page(page_idx)
        pt = fitz.Point(*point_pts)
        hit = None
        for annot in page.annots() or []:
            r = annot.rect
            expanded = fitz.Rect(
                r.x0 - tolerance, r.y0 - tolerance, r.x1 + tolerance, r.y1 + tolerance
            )
            if expanded.contains(pt):
                hit = annot
        if hit is None:
            return False
        xref = hit.xref
        self._push_undo()
        page = self._get_page(page_idx)
        for annot in page.annots() or []:
            if annot.xref == xref:
                page.delete_annot(annot)
                return True
        return False

    # ------------------------------------------------------------------
    # 워터마크 · 암호화 · 압축 저장
    # ------------------------------------------------------------------
    def add_watermark(
        self,
        text: str,
        *,
        fontsize: float = 48.0,
        color: RGBTuple = (0.65, 0.65, 0.65),
        opacity: float = 0.25,
        angle: float = 45.0,
        page_indices: Iterable[int] | None = None,
    ) -> None:
        if not text.strip():
            raise ValueError("워터마크 문구를 입력해 주세요.")
        targets = list(range(self.page_count)) if page_indices is None else list(page_indices)
        self._push_undo()

        fontname, fontfile = self._font_kwargs()
        for idx in targets:
            page = self._get_page(idx)
            if fontfile:
                page.insert_font(fontname=fontname, fontfile=fontfile)
            cx = page.rect.width / 2.0
            cy = page.rect.height / 2.0
            tw = fitz.TextWriter(page.rect, opacity=max(0.05, min(1.0, opacity)), color=color)
            font = fitz.Font(fontfile=fontfile) if fontfile else fitz.Font("helv")
            text_len = font.text_length(text, fontsize=fontsize)
            origin = fitz.Point(cx - text_len / 2.0, cy + fontsize / 3.0)
            tw.append(origin, text, font=font, fontsize=fontsize)
            morph = (fitz.Point(cx, cy), fitz.Matrix(angle))
            tw.write_text(page, morph=morph, overlay=True)

    def convert_font_in_pages(
        self,
        font_path: Path | str,
        *,
        page_indices: Iterable[int] | None = None,
        rect: RectTuple | None = None,
        only_old_hangul: bool = False,
    ) -> int:
        """지정한 페이지(또는 영역)의 텍스트를 사용자가 고른 PC 내장 글꼴로 일괄/부분 변환합니다."""
        fpath = Path(font_path)
        if not fpath.exists():
            raise FileNotFoundError(f"글꼴 파일을 찾을 수 없습니다: {fpath}")
        targets = list(range(self.page_count)) if page_indices is None else list(page_indices)
        clip_rect = fitz.Rect(rect) if rect is not None else None

        self._push_undo()
        converted_spans = 0
        custom_font_id = "user_sys_font"

        for idx in targets:
            page = self._get_page(idx)
            text_dict = page.get_text("dict")
            spans_to_replace: list[dict[str, object]] = []

            for block in text_dict.get("blocks", []):
                if block.get("type", 0) != 0:
                    continue
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        txt = str(span.get("text") or "")
                        if not txt.strip():
                            continue
                        sbbox = fitz.Rect(span["bbox"])
                        if clip_rect is not None and not sbbox.intersects(clip_rect):
                            continue
                        if only_old_hangul and not _has_old_hangul_or_broken(txt):
                            continue
                        spans_to_replace.append(
                            {
                                "text": txt,
                                "bbox": sbbox,
                                "origin": fitz.Point(span["origin"]),
                                "size": max(5.0, float(span.get("size") or 11.0)),
                                "color": _int_color_to_rgb(int(span.get("color") or 0)),
                            }
                        )

            if not spans_to_replace:
                continue

            for sp in spans_to_replace:
                page.add_redact_annot(sp["bbox"], fill=(1.0, 1.0, 1.0))  # type: ignore[arg-type]
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
            page.insert_font(fontname=custom_font_id, fontfile=str(fpath))

            for sp in spans_to_replace:
                page.insert_text(
                    sp["origin"],  # type: ignore[arg-type]
                    str(sp["text"]),
                    fontsize=float(sp["size"]),
                    fontname=custom_font_id,
                    color=sp["color"],  # type: ignore[arg-type]
                    overlay=True,
                )
                converted_spans += 1

        return converted_spans

    def save(
        self,
        path: Path | str | None = None,
        *,
        compress: bool = False,
        user_password: str | None = None,
        owner_password: str | None = None,
        remove_encryption: bool = False,
    ) -> Path:
        """문서를 저장합니다. 압축 및 비밀번호 설정/해제를 지원합니다."""
        target = Path(path) if path is not None else self.file_path
        if target is None:
            raise ValueError("저장할 파일 경로를 지정해 주세요.")
        target.parent.mkdir(parents=True, exist_ok=True)

        save_kwargs: dict[str, object] = {
            "deflate": True,
            "garbage": 4 if compress else 2,
            "clean": compress,
        }

        if remove_encryption:
            save_kwargs["encryption"] = fitz.PDF_ENCRYPT_NONE
        elif user_password or owner_password:
            save_kwargs["encryption"] = fitz.PDF_ENCRYPT_AES_256
            save_kwargs["user_pw"] = user_password or ""
            save_kwargs["owner_pw"] = owner_password or user_password or ""
            save_kwargs["permissions"] = int(
                fitz.PDF_PERM_ACCESSIBILITY
                | fitz.PDF_PERM_PRINT
                | fitz.PDF_PERM_COPY
                | fitz.PDF_PERM_ANNOTATE
            )

        # 원본과 같은 경로로 덮어쓸 때는 임시 파일에 쓴 뒤 교체 (PyMuPDF 제약 및 안전성)
        same_file = self.file_path is not None and target.resolve() == self.file_path.resolve()
        if same_file:
            tmp_path = target.with_suffix(target.suffix + ".tmp_save")
            self._doc.save(tmp_path, **save_kwargs)
            self._doc.close()
            os.replace(tmp_path, target)
            pw = None if remove_encryption else (user_password or owner_password)
            self._doc = fitz.open(target)
            if self._doc.needs_pass and pw:
                self._doc.authenticate(pw)
        else:
            self._doc.save(target, **save_kwargs)
            self.file_path = target

        self.modified = False
        return target
