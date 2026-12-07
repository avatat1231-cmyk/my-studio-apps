"""PDF 페이지 렌더링 및 마우스 상호작용(텍스트 드래그 선택·영역 캡처·텍스트/주석/도형/펜 편집) 캔버스."""

from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from apps.pdf_editor.engine import PointTuple, RectTuple, TextBlockInfo, TextCharInfo


class ToolMode(str, Enum):
    SELECT = "select"
    SNAPSHOT = "snapshot"
    EDIT_TEXT = "edit_text"
    ADD_TEXT = "add_text"
    ADD_IMAGE = "add_image"
    SIGNATURE = "signature"
    HIGHLIGHT = "highlight"
    UNDERLINE = "underline"
    STRIKEOUT = "strikeout"
    NOTE = "note"
    RECT = "rect"
    OVAL = "oval"
    LINE = "line"
    ARROW = "arrow"
    PEN = "pen"
    ERASER = "eraser"


VIEW_LAYOUT_MODES: tuple[str, ...] = ("single", "two_up", "facing")


def compute_spread_pages(current_page: int, page_count: int, layout_mode: str) -> list[int | None]:
    """보기 모드(single | two_up | facing)에 따라 화면에 배치할 [좌측, 우측] 페이지 인덱스를 계산합니다.
    - single: [current_page]
    - two_up (두쪽 보기): 홀수 쪽 왼쪽 | 짝수 쪽 오른쪽 (1|2, 3|4, ...)
    - facing (맞쪽 보기 / 책 제본): 1쪽은 단독 오른쪽 [None, 0], 이후 짝수 쪽 왼쪽 | 홀수 쪽 오른쪽 (2|3, 4|5, ...)
    """
    if page_count <= 0:
        return [None]
    cur = max(0, min(int(current_page), page_count - 1))
    mode = (layout_mode or "single").strip().lower()
    if mode == "two_up":
        left = (cur // 2) * 2
        right = left + 1 if left + 1 < page_count else None
        return [left, right]
    if mode == "facing":
        if cur == 0:
            return [None, 0]
        left = cur if (cur % 2 == 1) else cur - 1
        right = left + 1 if left + 1 < page_count else None
        return [left, right]
    return [cur]


def step_spread_page(current_page: int, page_count: int, layout_mode: str, direction: int) -> int:
    """보기 모드에 맞춰 이전(-1) / 다음(+1) 스프레드의 대표 페이지 인덱스를 반환합니다."""
    if page_count <= 0:
        return 0
    cur = max(0, min(int(current_page), page_count - 1))
    step = 1 if direction >= 0 else -1
    mode = (layout_mode or "single").strip().lower()
    if mode == "two_up":
        pair_start = (cur // 2) * 2
        return max(0, min(page_count - 1, pair_start + step * 2))
    if mode == "facing":
        if step > 0:
            if cur == 0:
                return 1 if page_count > 1 else 0
            left = cur if (cur % 2 == 1) else cur - 1
            return min(page_count - 1, left + 2)
        if cur == 0:
            return 0
        if cur <= 2:
            return 0
        left = cur if (cur % 2 == 1) else cur - 1
        return max(0, left - 2)
    return max(0, min(page_count - 1, cur + step))


class PdfCanvas(QWidget):
    """단일 PDF 페이지를 표시하고 도구 모드에 따라 텍스트 선택 및 편집 이벤트를 전달하는 캔버스."""

    regionCaptured = Signal(tuple)  # (x0, y0, x1, y1) in PDF pts
    textBlockClicked = Signal(object)  # TextBlockInfo
    addTextRequested = Signal(tuple)  # (x, y) in PDF pts
    placeImageRequested = Signal(tuple, str)  # (rect_pts, "image" | "signature")
    markupRequested = Signal(tuple, str)  # (rect_pts, kind)
    noteRequested = Signal(tuple)  # (x, y) in PDF pts
    shapeRequested = Signal(str, tuple, tuple)  # (shape_type, p1, p2) in PDF pts
    inkRequested = Signal(list)  # list[list[tuple[float, float]]] in PDF pts
    eraseRequested = Signal(tuple)  # (x, y) in PDF pts
    zoomRequested = Signal(float)  # delta zoom factor
    textSelectionChanged = Signal(str)  # selected text
    copyTextRequested = Signal(str)  # copied text
    highlightSelectionRequested = Signal(list)  # list[RectTuple]
    pageActivated = Signal(int)  # page_index

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._page_index: int = 0
        self._is_blank_spacer: bool = False
        self._pixmap: QPixmap | None = None
        self._zoom: float = 1.35
        self._tool: ToolMode = ToolMode.SELECT
        self._stroke_color: QColor = QColor(225, 42, 42)
        self._stroke_width: float = 2.0

        self._search_rects: list[RectTuple] = []
        self._text_blocks: list[TextBlockInfo] = []
        self._text_chars: list[TextCharInfo] = []
        self._hovered_block: TextBlockInfo | None = None

        # 보기 모드 텍스트 드래그 선택 상태
        self._selecting_text: bool = False
        self._sel_anchor: int | None = None
        self._sel_end: int | None = None

        self._dragging: bool = False
        self._drag_start: QPointF | None = None
        self._drag_current: QPointF | None = None
        self._ink_points: list[QPointF] = []

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_tool(self, tool: ToolMode) -> None:
        self._tool = tool
        self._hovered_block = None
        self._dragging = False
        self._selecting_text = False
        self._ink_points.clear()
        if tool != ToolMode.SELECT:
            self.clear_text_selection()

        if tool in (
            ToolMode.SNAPSHOT,
            ToolMode.ADD_IMAGE,
            ToolMode.SIGNATURE,
            ToolMode.HIGHLIGHT,
            ToolMode.UNDERLINE,
            ToolMode.STRIKEOUT,
            ToolMode.RECT,
            ToolMode.OVAL,
            ToolMode.LINE,
            ToolMode.ARROW,
            ToolMode.PEN,
        ):
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif tool in (ToolMode.ADD_TEXT, ToolMode.EDIT_TEXT):
            self.setCursor(Qt.CursorShape.IBeamCursor)
        elif tool in (ToolMode.NOTE, ToolMode.ERASER):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def set_stroke_style(self, color: QColor, width: float) -> None:
        self._stroke_color = color
        self._stroke_width = width

    def set_page_image(
        self,
        png_bytes: bytes,
        zoom: float,
        search_rects: list[RectTuple] | None = None,
        text_blocks: list[TextBlockInfo] | None = None,
        text_chars: list[TextCharInfo] | None = None,
        page_index: int = 0,
    ) -> None:
        image = QImage.fromData(png_bytes, "PNG")
        self._page_index = int(page_index)
        self._is_blank_spacer = False
        self._pixmap = QPixmap.fromImage(image)
        self._zoom = zoom
        self._search_rects = list(search_rects or [])
        self._text_blocks = list(text_blocks or [])
        self._text_chars = list(text_chars or [])
        self._hovered_block = None
        self._sel_anchor = None
        self._sel_end = None
        self._selecting_text = False
        self.setFixedSize(self._pixmap.size())
        self.update()

    def set_blank_spacer(self, width_px: int, height_px: int) -> None:
        """맞쪽 보기(책 표지 1쪽 앞 등)에서 반대편 여백을 표시합니다."""
        self._is_blank_spacer = True
        self._pixmap = None
        self._search_rects.clear()
        self._text_blocks.clear()
        self._text_chars.clear()
        self._hovered_block = None
        self._sel_anchor = None
        self._sel_end = None
        self._selecting_text = False
        self.setFixedSize(max(120, int(width_px)), max(160, int(height_px)))
        self.update()

    def clear_page(self) -> None:
        self._is_blank_spacer = False
        self._pixmap = None
        self._search_rects.clear()
        self._text_blocks.clear()
        self._text_chars.clear()
        self._hovered_block = None
        self._sel_anchor = None
        self._sel_end = None
        self._selecting_text = False
        self.setFixedSize(640, 840)
        self.update()

    def clear_text_selection(self) -> None:
        if self._sel_anchor is not None or self._sel_end is not None:
            self._sel_anchor = None
            self._sel_end = None
            self.textSelectionChanged.emit("")
            self.update()

    def selected_text(self) -> str:
        """현재 마우스로 드래그해 선택한 텍스트 문자열을 반환합니다."""
        if self._sel_anchor is None or self._sel_end is None or not self._text_chars:
            return ""
        lo = max(0, min(self._sel_anchor, self._sel_end))
        hi = min(len(self._text_chars) - 1, max(self._sel_anchor, self._sel_end))
        if lo > hi:
            return ""
        parts: list[str] = []
        prev_line = self._text_chars[lo].line_id
        for idx in range(lo, hi + 1):
            ch = self._text_chars[idx]
            if ch.line_id != prev_line:
                parts.append("\n")
                prev_line = ch.line_id
            parts.append(ch.char)
        return "".join(parts)

    def selected_line_rects(self) -> list[RectTuple]:
        """선택된 텍스트의 줄별 PDF 좌표 사각형 목록을 반환합니다."""
        if self._sel_anchor is None or self._sel_end is None or not self._text_chars:
            return []
        lo = max(0, min(self._sel_anchor, self._sel_end))
        hi = min(len(self._text_chars) - 1, max(self._sel_anchor, self._sel_end))
        if lo > hi:
            return []
        rects: list[RectTuple] = []
        cur_line = self._text_chars[lo].line_id
        x0, y0, x1, y1 = self._text_chars[lo].bbox
        for idx in range(lo + 1, hi + 1):
            ch = self._text_chars[idx]
            cx0, cy0, cx1, cy1 = ch.bbox
            if ch.line_id == cur_line:
                x0 = min(x0, cx0)
                y0 = min(y0, cy0)
                x1 = max(x1, cx1)
                y1 = max(y1, cy1)
            else:
                rects.append((x0, y0, x1, y1))
                cur_line = ch.line_id
                x0, y0, x1, y1 = cx0, cy0, cx1, cy1
        rects.append((x0, y0, x1, y1))
        return rects

    def copy_selected_text(self) -> bool:
        text = self.selected_text()
        if not text:
            return False
        QApplication.clipboard().setText(text)
        self.copyTextRequested.emit(text)
        return True

    def _to_pdf_point(self, pt: QPointF) -> PointTuple:
        return (pt.x() / self._zoom, pt.y() / self._zoom)

    def _to_pdf_rect(self, p1: QPointF, p2: QPointF) -> RectTuple:
        x0 = min(p1.x(), p2.x()) / self._zoom
        y0 = min(p1.y(), p2.y()) / self._zoom
        x1 = max(p1.x(), p2.x()) / self._zoom
        y1 = max(p1.y(), p2.y()) / self._zoom
        return (x0, y0, x1, y1)

    def _find_block_at(self, pt: QPointF) -> TextBlockInfo | None:
        px, py = self._to_pdf_point(pt)
        for blk in self._text_blocks:
            x0, y0, x1, y1 = blk.bbox
            if (x0 - 2) <= px <= (x1 + 2) and (y0 - 2) <= py <= (y1 + 2):
                return blk
        return None

    def _find_char_at(self, pt: QPointF, tolerance: float = 3.0) -> int | None:
        if not self._text_chars:
            return None
        px, py = self._to_pdf_point(pt)
        for idx, ch in enumerate(self._text_chars):
            x0, y0, x1, y1 = ch.bbox
            if (x0 - tolerance) <= px <= (x1 + tolerance) and (y0 - tolerance) <= py <= (y1 + tolerance):
                return idx
        return None

    def _find_nearest_char(self, pt: QPointF) -> int | None:
        if not self._text_chars:
            return None
        hit = self._find_char_at(pt, tolerance=2.0)
        if hit is not None:
            return hit
        px, py = self._to_pdf_point(pt)
        best_idx = 0
        best_dist = float("inf")
        for idx, ch in enumerate(self._text_chars):
            x0, y0, x1, y1 = ch.bbox
            cx = (x0 + x1) * 0.5
            cy = (y0 + y1) * 0.5
            # 같은 줄을 우선하도록 y 거리 가중치 부여
            dy = (py - cy) * 2.5
            dx = px - cx
            d2 = dx * dx + dy * dy
            if d2 < best_dist:
                best_dist = d2
                best_idx = idx
        return best_idx

    # ------------------------------------------------------------------
    # Qt 이벤트
    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self._pixmap is None:
            if self._is_blank_spacer:
                painter.fillRect(self.rect(), QColor(235, 238, 243))
                pen = QPen(QColor(180, 188, 200), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
                return
            painter.fillRect(self.rect(), QColor(245, 246, 248))
            painter.setPen(QColor(130, 136, 145))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "PDF 파일을 열거나 여기로 드래그해 주세요.",
            )
            return

        painter.drawPixmap(0, 0, self._pixmap)

        # 검색 결과 하이라이트
        if self._search_rects:
            painter.setPen(QPen(QColor(245, 158, 11, 220), 1.5))
            painter.setBrush(QColor(253, 224, 71, 105))
            for x0, y0, x1, y1 in self._search_rects:
                r = QRectF(
                    x0 * self._zoom,
                    y0 * self._zoom,
                    (x1 - x0) * self._zoom,
                    (y1 - y0) * self._zoom,
                )
                painter.drawRect(r)

        # 보기 모드 텍스트 드래그 선택 하이라이트
        if self._tool == ToolMode.SELECT and self._sel_anchor is not None and self._sel_end is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(59, 130, 246, 95))
            for x0, y0, x1, y1 in self.selected_line_rects():
                r = QRectF(
                    x0 * self._zoom,
                    y0 * self._zoom,
                    max(2.0, (x1 - x0) * self._zoom),
                    max(2.0, (y1 - y0) * self._zoom),
                )
                painter.drawRect(r)

        # 기존 텍스트 수정 모드일 때 편집 가능 블록 표시
        if self._tool == ToolMode.EDIT_TEXT and self._text_blocks:
            for blk in self._text_blocks:
                x0, y0, x1, y1 = blk.bbox
                r = QRectF(
                    x0 * self._zoom,
                    y0 * self._zoom,
                    (x1 - x0) * self._zoom,
                    (y1 - y0) * self._zoom,
                )
                if blk == self._hovered_block:
                    painter.setPen(QPen(QColor(37, 99, 235), 2.0))
                    painter.setBrush(QColor(59, 130, 246, 45))
                else:
                    pen = QPen(QColor(59, 130, 246, 130), 1.0, Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(r)

        # 드래그 미리보기
        if self._dragging and self._drag_start is not None and self._drag_current is not None:
            rect = QRectF(self._drag_start, self._drag_current).normalized()
            if self._tool == ToolMode.SNAPSHOT:
                painter.setPen(QPen(QColor(14, 165, 233), 2.0, Qt.PenStyle.DashLine))
                painter.setBrush(QColor(14, 165, 233, 45))
                painter.drawRect(rect)
            elif self._tool in (ToolMode.ADD_IMAGE, ToolMode.SIGNATURE):
                painter.setPen(QPen(QColor(16, 185, 129), 2.0, Qt.PenStyle.DashLine))
                painter.setBrush(QColor(16, 185, 129, 35))
                painter.drawRect(rect)
            elif self._tool == ToolMode.HIGHLIGHT:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(253, 224, 71, 110))
                painter.drawRect(rect)
            elif self._tool == ToolMode.UNDERLINE:
                painter.setPen(QPen(QColor(37, 99, 235), 2.0))
                painter.drawLine(rect.bottomLeft(), rect.bottomRight())
            elif self._tool == ToolMode.STRIKEOUT:
                painter.setPen(QPen(QColor(220, 38, 38), 2.0))
                mid_y = rect.center().y()
                painter.drawLine(QPointF(rect.left(), mid_y), QPointF(rect.right(), mid_y))
            elif self._tool == ToolMode.RECT:
                painter.setPen(QPen(self._stroke_color, self._stroke_width))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(rect)
            elif self._tool == ToolMode.OVAL:
                painter.setPen(QPen(self._stroke_color, self._stroke_width))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(rect)
            elif self._tool in (ToolMode.LINE, ToolMode.ARROW):
                painter.setPen(QPen(self._stroke_color, self._stroke_width))
                painter.drawLine(self._drag_start, self._drag_current)
            elif self._tool == ToolMode.PEN and len(self._ink_points) >= 2:
                painter.setPen(
                    QPen(
                        self._stroke_color,
                        self._stroke_width,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                path = QPainterPath(self._ink_points[0])
                for pt in self._ink_points[1:]:
                    path.lineTo(pt)
                painter.drawPath(path)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoomRequested.emit(0.15)
            elif delta < 0:
                self.zoomRequested.emit(-0.15)
            event.accept()
            return
        # 일반 스크롤은 부모 QScrollArea에서 자연스러운 페이지 전환까지 처리하도록 위임
        event.ignore()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.Copy):
            if self.copy_selected_text():
                event.accept()
                return
        elif event.matches(QKeySequence.StandardKey.SelectAll) and self._tool == ToolMode.SELECT:
            if self._text_chars:
                self._sel_anchor = 0
                self._sel_end = len(self._text_chars) - 1
                self.textSelectionChanged.emit(self.selected_text())
                self.update()
                event.accept()
                return
        elif event.key() == Qt.Key.Key_Escape:
            self.clear_text_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:
        if self._tool != ToolMode.SELECT:
            return
        sel = self.selected_text()
        if not sel:
            return
        menu = QMenu(self)
        menu.addAction("선택한 텍스트 복사 (Ctrl+C)", self.copy_selected_text)
        menu.addAction(
            "선택 영역 형광펜 표시",
            lambda: self.highlightSelectionRequested.emit(self.selected_line_rects()),
        )
        menu.exec(event.globalPos())

    def mousePressEvent(self, event) -> None:
        if self._pixmap is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self.pageActivated.emit(self._page_index)
        self.setFocus()
        pos = event.position()

        if self._tool == ToolMode.SELECT:
            idx = self._find_char_at(pos, tolerance=6.0)
            if idx is not None:
                self._selecting_text = True
                self._sel_anchor = idx
                self._sel_end = idx
                self.update()
            else:
                self.clear_text_selection()
            return

        if self._tool == ToolMode.ADD_TEXT:
            self.addTextRequested.emit(self._to_pdf_point(pos))
            return
        if self._tool == ToolMode.NOTE:
            self.noteRequested.emit(self._to_pdf_point(pos))
            return
        if self._tool == ToolMode.ERASER:
            self.eraseRequested.emit(self._to_pdf_point(pos))
            return
        if self._tool == ToolMode.EDIT_TEXT:
            blk = self._find_block_at(pos)
            if blk is not None:
                self.textBlockClicked.emit(blk)
            return

        self._dragging = True
        self._drag_start = pos
        self._drag_current = pos
        if self._tool == ToolMode.PEN:
            self._ink_points = [pos]
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._pixmap is None:
            return
        pos = event.position()

        if self._tool == ToolMode.SELECT:
            if self._selecting_text:
                idx = self._find_nearest_char(pos)
                if idx is not None and idx != self._sel_end:
                    self._sel_end = idx
                    self.update()
                return
            over_text = self._find_char_at(pos, tolerance=3.0) is not None
            self.setCursor(
                Qt.CursorShape.IBeamCursor if over_text else Qt.CursorShape.ArrowCursor
            )
            return

        if self._tool == ToolMode.EDIT_TEXT and not self._dragging:
            blk = self._find_block_at(pos)
            if blk != self._hovered_block:
                self._hovered_block = blk
                self.update()
            return

        if self._dragging:
            self._drag_current = pos
            if self._tool == ToolMode.PEN:
                self._ink_points.append(pos)
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return

        if self._selecting_text:
            self._selecting_text = False
            idx = self._find_nearest_char(event.position())
            if idx is not None:
                self._sel_end = idx
            if self._sel_anchor == self._sel_end:
                # 단순 클릭은 선택 해제
                self.clear_text_selection()
            else:
                self.textSelectionChanged.emit(self.selected_text())
                self.update()
            return

        if not self._dragging:
            return
        self._dragging = False
        start = self._drag_start
        end = event.position()
        self._drag_start = None
        self._drag_current = None
        self.update()

        if start is None:
            return

        if self._tool == ToolMode.PEN:
            if len(self._ink_points) >= 2:
                stroke = [self._to_pdf_point(p) for p in self._ink_points]
                self.inkRequested.emit([stroke])
            self._ink_points.clear()
            return

        dist = (end - start).manhattanLength()
        if dist < 6:
            return

        rect_pts = self._to_pdf_rect(start, end)
        if self._tool == ToolMode.SNAPSHOT:
            self.regionCaptured.emit(rect_pts)
        elif self._tool == ToolMode.ADD_IMAGE:
            self.placeImageRequested.emit(rect_pts, "image")
        elif self._tool == ToolMode.SIGNATURE:
            self.placeImageRequested.emit(rect_pts, "signature")
        elif self._tool in (ToolMode.HIGHLIGHT, ToolMode.UNDERLINE, ToolMode.STRIKEOUT):
            self.markupRequested.emit(rect_pts, self._tool.value)
        elif self._tool in (ToolMode.RECT, ToolMode.OVAL, ToolMode.LINE, ToolMode.ARROW):
            self.shapeRequested.emit(
                self._tool.value,
                self._to_pdf_point(start),
                self._to_pdf_point(end),
            )
