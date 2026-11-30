"""Windows용 데스크톱 PDF 뷰어 및 편집기 패키지."""

from __future__ import annotations

from apps.pdf_editor.engine import PdfDocument, parse_page_ranges

__all__ = ["PdfDocument", "parse_page_ranges"]
