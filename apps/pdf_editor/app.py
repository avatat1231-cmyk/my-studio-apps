"""PySide6 기반 Windows PDF 편집기 메인 애플리케이션."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QElapsedTimer, QSettings, QSize, Qt, QThread, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QImage,
    QKeyEvent,
    QKeySequence,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apps.pdf_editor.canvas import (
    PdfCanvas,
    ToolMode,
    compute_spread_pages,
    step_spread_page,
)
from apps.pdf_editor.converter import images_to_pdf, pdf_to_images, pdf_to_word
from apps.pdf_editor.dialogs import (
    FontConvertDialog,
    MergeDialog,
    OcrResultDialog,
    SecurityDialog,
    SignaturePadDialog,
    SnapshotPreviewDialog,
    SplitExtractDialog,
    TextEditDialog,
    WatermarkDialog,
    qcolor_to_rgb_float,
)
from apps.pdf_editor.engine import PdfDocument, TextBlockInfo, list_system_fonts, parse_page_ranges
from apps.pdf_editor.icon import ensure_icon
from apps.pdf_editor.ocr import format_ocr_text, make_searchable_pdf, ocr_pdf_pages
from apps.pdf_editor.printer import AcrobatPrintDialog
from shared.runtime import ensure_utf8_console

_KEY_RECENT_FILES = "files/recent_json"
_MAX_RECENT_FILES = 10


def _recent_settings_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home())
    return base / "PDFStudio" / "settings.ini"


def load_recent_files(settings_path: Path | None = None, max_items: int = _MAX_RECENT_FILES) -> list[str]:
    """최근에 열었던 PDF 파일 경로 목록을 불러옵니다."""
    path = settings_path or _recent_settings_path()
    if not path.exists():
        return []
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    raw = str(settings.value(_KEY_RECENT_FILES, "") or "").strip()
    if not raw:
        return []
    try:
        items = json.loads(raw)
        if not isinstance(items, list):
            return []
        return [str(p) for p in items if str(p).strip()][:max_items]
    except ValueError:
        return []


def _save_recent_files(items: list[str], settings_path: Path | None = None) -> None:
    path = settings_path or _recent_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    settings.setValue(_KEY_RECENT_FILES, json.dumps(items, ensure_ascii=False))
    settings.sync()


def record_recent_file(
    file_path: Path | str,
    settings_path: Path | None = None,
    max_items: int = _MAX_RECENT_FILES,
) -> list[str]:
    """열거나 저장한 PDF 파일 경로를 최근 목록 맨 앞에 기록합니다."""
    resolved = str(Path(file_path).resolve())
    norm = os.path.normcase(resolved)
    existing = load_recent_files(settings_path, max_items=max_items)
    updated = [resolved] + [p for p in existing if os.path.normcase(p) != norm]
    updated = updated[:max_items]
    _save_recent_files(updated, settings_path)
    return updated


def remove_recent_file(file_path: Path | str, settings_path: Path | None = None) -> list[str]:
    norm_raw = os.path.normcase(str(Path(file_path)))
    norm_res = os.path.normcase(str(Path(file_path).resolve()))
    existing = load_recent_files(settings_path)
    updated = [
        p
        for p in existing
        if os.path.normcase(p) not in (norm_raw, norm_res)
        and os.path.normcase(str(Path(p).resolve())) != norm_res
    ]
    _save_recent_files(updated, settings_path)
    return updated


def clear_recent_files(settings_path: Path | None = None) -> None:
    _save_recent_files([], settings_path)


class _WorkerThread(QThread):
    finished_ok = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(self, fn: Callable, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn(lambda cur, tot: self.progress.emit(cur, tot))
            self.finished_ok.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class _PdfScrollArea(QScrollArea):
    """페이지 상단/하단 끝에서 마우스 휠로 다음·이전 페이지로 자연스럽게 넘어가는 스크롤 영역."""

    nextPageRequested = Signal()
    prevPageRequested = Signal()
    zoomRequested = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._page_turn_timer = QElapsedTimer()
        self._page_turn_timer.start()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if delta > 0:
                self.zoomRequested.emit(0.15)
            elif delta < 0:
                self.zoomRequested.emit(-0.15)
            event.accept()
            return

        vbar = self.verticalScrollBar()
        if delta < 0 and vbar.value() >= vbar.maximum():
            if self._page_turn_timer.elapsed() >= 140:
                self._page_turn_timer.restart()
                self.nextPageRequested.emit()
            event.accept()
            return
        if delta > 0 and vbar.value() <= vbar.minimum():
            if self._page_turn_timer.elapsed() >= 140:
                self._page_turn_timer.restart()
                self.prevPageRequested.emit()
            event.accept()
            return

        super().wheelEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_PageDown:
            self.nextPageRequested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_PageUp:
            self.prevPageRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _ThumbnailList(QListWidget):
    """Shift/Ctrl 다중 선택 및 드래그 앤 드롭 순서 변경을 지원하는 썸네일 리스트."""

    pageReordered = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setFlow(QListWidget.Flow.TopToBottom)
        self.setWrapping(False)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setIconSize(QSize(124, 168))
        self.setGridSize(QSize(148, 198))
        self.setSpacing(6)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._drag_from: int = -1

    def startDrag(self, supportedActions) -> None:
        # 여러 페이지가 동시에 선택된 상태에서는 순서 변경 드래그를 막아 선택을 보존
        if len(self.selectedIndexes()) != 1:
            self._drag_from = -1
            return
        self._drag_from = self.currentRow()
        super().startDrag(supportedActions)

    def dropEvent(self, event: QDropEvent) -> None:
        if self._drag_from < 0:
            event.ignore()
            return
        super().dropEvent(event)
        to_row = self.currentRow()
        if self._drag_from >= 0 and to_row >= 0 and self._drag_from != to_row:
            self.pageReordered.emit(self._drag_from, to_row)
        self._drag_from = -1


class PdfEditorWindow(QMainWindow):
    def __init__(self, initial_file: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle("PDF Studio - PDF 뷰어 & 편집기")
        self.resize(1340, 860)
        self.setAcceptDrops(True)

        icon_path = ensure_icon()
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.doc: PdfDocument | None = None
        self.current_page: int = 0
        self.zoom: float = 1.35
        self.view_layout_mode: str = "single"  # single | two_up | facing
        self.stroke_color: QColor = QColor(225, 42, 42)
        self.stroke_width: float = 2.0
        self._search_results: dict[int, list[tuple[float, float, float, float]]] = {}
        self._search_pages: list[int] = []
        self._search_cursor: int = -1
        self._pending_signature: bytes | None = None
        self._worker: _WorkerThread | None = None
        self._ocr_banner_dismissed: bool = False
        self._pending_font_convert: dict[str, object] | None = None

        self._setup_ui()
        self._setup_menus()
        self._setup_toolbars()
        self._apply_style()
        self._update_ui_state()

        if initial_file is not None and initial_file.exists():
            self.open_pdf(initial_file)

    # ------------------------------------------------------------------
    # UI 구성
    # ------------------------------------------------------------------
    def _setup_ui(self) -> None:
        # 중앙 스크롤 영역 + PDF 캔버스 (한쪽 / 두쪽 / 맞쪽 스프레드 지원)
        self.canvas = PdfCanvas()
        self.canvas_right = PdfCanvas()
        self.canvas_right.hide()

        for cvs in (self.canvas, self.canvas_right):
            cvs.regionCaptured.connect(self._on_region_captured)
            cvs.textBlockClicked.connect(self._on_edit_text_block)
            cvs.addTextRequested.connect(self._on_add_text)
            cvs.placeImageRequested.connect(self._on_place_image)
            cvs.markupRequested.connect(self._on_add_markup)
            cvs.noteRequested.connect(self._on_add_note)
            cvs.shapeRequested.connect(self._on_add_shape)
            cvs.inkRequested.connect(self._on_add_ink)
            cvs.eraseRequested.connect(self._on_erase_annot)
            cvs.zoomRequested.connect(self._adjust_zoom)
            cvs.textSelectionChanged.connect(self._on_text_selection_changed)
            cvs.copyTextRequested.connect(self._on_text_copied)
            cvs.highlightSelectionRequested.connect(self._on_highlight_selection)
            cvs.pageActivated.connect(self._on_canvas_page_activated)

        self.spread_host = QWidget()
        self.spread_host.setStyleSheet("background: transparent;")
        self.spread_layout = QHBoxLayout(self.spread_host)
        self.spread_layout.setContentsMargins(12, 12, 12, 12)
        self.spread_layout.setSpacing(14)
        self.spread_layout.addWidget(self.canvas)
        self.spread_layout.addWidget(self.canvas_right)

        self.scroll_area = _PdfScrollArea()
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setWidgetResizable(False)
        self.scroll_area.setWidget(self.spread_host)
        self.scroll_area.nextPageRequested.connect(self._scroll_next_page)
        self.scroll_area.prevPageRequested.connect(self._scroll_prev_page)
        self.scroll_area.zoomRequested.connect(self._adjust_zoom)

        # 스캔 PDF 감지 시 OCR 변환 안내 배너
        self.ocr_banner = QFrame()
        self.ocr_banner.setStyleSheet(
            "QFrame { background: #fef3c7; border-bottom: 1px solid #f59e0b; padding: 4px 10px; }"
            "QLabel { color: #78350f; font-size: 12px; border: none; }"
            "QPushButton { background: #d97706; color: #ffffff; border: none; border-radius: 4px; padding: 4px 10px; font-weight: bold; }"
            "QPushButton:hover { background: #b45309; }"
        )
        banner_layout = QHBoxLayout(self.ocr_banner)
        banner_layout.setContentsMargins(6, 4, 6, 4)
        banner_lbl = QLabel(
            "텍스트를 읽을 수 없는 스캔 페이지입니다. OCR로 변환하면 텍스트를 마우스로 드래그해 복사·검색할 수 있습니다."
        )
        btn_ocr_page = QPushButton("현재 페이지 OCR 변환")
        btn_ocr_page.clicked.connect(lambda: self._run_ocr_in_place(current_only=True))
        btn_ocr_all = QPushButton("전체 문서 OCR 변환")
        btn_ocr_all.clicked.connect(lambda: self._run_ocr_in_place(current_only=False))
        btn_dismiss = QPushButton("닫기")
        btn_dismiss.setStyleSheet(
            "background: transparent; color: #78350f; border: 1px solid #d97706; border-radius: 4px; padding: 3px 8px;"
        )
        btn_dismiss.clicked.connect(self._dismiss_ocr_banner)
        banner_layout.addWidget(banner_lbl, 1)
        banner_layout.addWidget(btn_ocr_page)
        banner_layout.addWidget(btn_ocr_all)
        banner_layout.addWidget(btn_dismiss)
        self.ocr_banner.hide()

        central = QWidget()
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(self.ocr_banner)
        central_layout.addWidget(self.scroll_area, 1)
        self.setCentralWidget(central)

        # 좌측 썸네일 패널
        self.thumb_list = _ThumbnailList()
        self.thumb_list.currentRowChanged.connect(self._on_thumb_selected)
        self.thumb_list.itemSelectionChanged.connect(self._on_thumb_selection_changed)
        self.thumb_list.pageReordered.connect(self._on_page_reordered)
        self.thumb_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.thumb_list.customContextMenuRequested.connect(self._show_thumb_menu)

        dock = QDockWidget("페이지 썸네일 (Shift/Ctrl 다중 선택)", self)
        dock.setWidget(self.thumb_list)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        dock.setMinimumWidth(175)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)

        self.status_label = QLabel("준비됨 — PDF 파일을 열어 시작하세요.")
        self.statusBar().addWidget(self.status_label, 1)

    def _setup_menus(self) -> None:
        mb = self.menuBar()

        # 파일 메뉴
        m_file = mb.addMenu("파일(&F)")
        self.act_open = m_file.addAction("열기...", self._open_dialog, QKeySequence.StandardKey.Open)
        self.act_new = m_file.addAction("새 빈 PDF", self._new_blank_pdf, QKeySequence.StandardKey.New)
        self.recent_menu = m_file.addMenu("최근 연 파일")
        self._refresh_recent_menu()
        m_file.addSeparator()
        self.act_save = m_file.addAction("저장", self._save_pdf, QKeySequence.StandardKey.Save)
        self.act_save_as = m_file.addAction(
            "다른 이름으로 저장...", self._save_pdf_as, QKeySequence("Ctrl+Shift+S")
        )
        self.act_compress = m_file.addAction("용량 압축하여 저장...", self._save_compressed)
        m_file.addSeparator()
        self.act_print = m_file.addAction(
            "인쇄...", self._print_pdf, QKeySequence.StandardKey.Print
        )
        m_file.addSeparator()
        m_file.addAction("종료", self.close, QKeySequence.StandardKey.Quit)

        # 편집 메뉴
        m_edit = mb.addMenu("편집(&E)")
        self.act_undo = m_edit.addAction("실행 취소", self._undo, QKeySequence.StandardKey.Undo)
        self.act_redo = m_edit.addAction("다시 실행", self._redo, QKeySequence.StandardKey.Redo)
        m_edit.addSeparator()
        self.act_copy_text = m_edit.addAction(
            "선택한 텍스트 복사", self.canvas.copy_selected_text, QKeySequence.StandardKey.Copy
        )
        m_edit.addAction("텍스트 검색", self._focus_search, QKeySequence.StandardKey.Find)

        # 보기 메뉴
        m_view = mb.addMenu("보기(&V)")
        m_view.addAction("폭 맞춤", self._fit_width, QKeySequence("Ctrl+1"))
        m_view.addAction("쪽 맞춤 (한 화면 전체)", self._fit_page, QKeySequence("Ctrl+0"))
        m_view.addSeparator()
        self.act_view_single = m_view.addAction("한쪽 보기", lambda: self._set_view_layout("single"))
        self.act_view_two_up = m_view.addAction("두쪽 보기 (1쪽 | 2쪽)", lambda: self._set_view_layout("two_up"))
        self.act_view_facing = m_view.addAction("맞쪽 보기 (책 제본 · 2쪽 | 3쪽)", lambda: self._set_view_layout("facing"))
        for act in (self.act_view_single, self.act_view_two_up, self.act_view_facing):
            act.setCheckable(True)
        self.act_view_single.setChecked(True)

        # 페이지 메뉴
        m_page = mb.addMenu("페이지(&P)")
        m_page.addAction("왼쪽 90° 회전", lambda: self._rotate_current(-90))
        m_page.addAction("오른쪽 90° 회전", lambda: self._rotate_current(90))
        m_page.addAction("현재 페이지 복제", self._duplicate_current)
        m_page.addAction("빈 페이지 삽입 (뒤에)", self._insert_blank_after)
        m_page.addAction("현재 페이지 삭제", self._delete_current)
        m_page.addSeparator()
        m_page.addAction("여러 PDF 합치기(병합)...", self._merge_pdfs_dialog)
        m_page.addAction("PDF 분할 / 페이지 추출...", self._split_extract_dialog)

        # 변환 및 도구 메뉴
        m_tools = mb.addMenu("변환 및 도구(&T)")
        m_tools.addAction("PDF → 이미지(PNG/JPG) 내보내기...", self._export_images)
        m_tools.addAction("이미지 여러 장 → PDF 만들기...", self._images_to_pdf_dialog)
        m_tools.addAction("PDF → Word(.docx) 변환...", self._export_word)
        m_tools.addSeparator()
        m_tools.addAction("스캔본 OCR → 현재 문서에 텍스트 입히기 (바로 선택/복사)...", self._run_ocr_in_place_prompt)
        m_tools.addAction("스캔본 OCR (텍스트 추출 보기)...", self._run_ocr_text)
        m_tools.addAction("스캔본 OCR → 검색 가능한 PDF 파일로 저장...", self._run_ocr_searchable_pdf)
        m_tools.addSeparator()
        m_tools.addAction("내장 글꼴 변환 (옛한글 · 중세국어 복구)...", self._font_convert_dialog)
        m_tools.addSeparator()
        m_tools.addAction("워터마크 추가...", self._watermark_dialog)
        m_tools.addAction("비밀번호 설정 / 해제...", self._security_dialog)

    def _setup_toolbars(self) -> None:
        # 1행 툴바: 파일, 실행취소, 페이지 이동, 줌, 검색, 스냅샷 DPI
        tb1 = QToolBar("기본 도구")
        tb1.setMovable(False)
        self.addToolBar(tb1)

        tb1.addAction(self.act_open)
        tb1.addAction(self.act_save)
        tb1.addAction(self.act_print)
        tb1.addSeparator()
        tb1.addAction(self.act_undo)
        tb1.addAction(self.act_redo)
        tb1.addSeparator()

        prev_btn = QPushButton("◀")
        prev_btn.setFixedWidth(30)
        prev_btn.clicked.connect(lambda: self._step_page(-1))
        tb1.addWidget(prev_btn)

        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setFixedWidth(64)
        self.page_spin.valueChanged.connect(lambda v: self._go_to_page(v - 1))
        tb1.addWidget(self.page_spin)

        self.page_total_lbl = QLabel(" / 0 ")
        tb1.addWidget(self.page_total_lbl)

        next_btn = QPushButton("▶")
        next_btn.setFixedWidth(30)
        next_btn.clicked.connect(lambda: self._step_page(1))
        tb1.addWidget(next_btn)
        tb1.addSeparator()

        zoom_out = QPushButton("−")
        zoom_out.setFixedWidth(28)
        zoom_out.clicked.connect(lambda: self._adjust_zoom(-0.2))
        tb1.addWidget(zoom_out)

        self.zoom_lbl = QLabel(" 135% ")
        self.zoom_lbl.setFixedWidth(52)
        self.zoom_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tb1.addWidget(self.zoom_lbl)

        zoom_in = QPushButton("+")
        zoom_in.setFixedWidth(28)
        zoom_in.clicked.connect(lambda: self._adjust_zoom(0.2))
        tb1.addWidget(zoom_in)

        fit_btn = QPushButton("폭 맞춤")
        fit_btn.setToolTip("현재 보기 화면의 가로 폭에 딱 맞게 배율 조정 (Ctrl+1)")
        fit_btn.clicked.connect(self._fit_width)
        tb1.addWidget(fit_btn)

        fit_page_btn = QPushButton("쪽 맞춤")
        fit_page_btn.setToolTip("페이지(또는 펼친 양면) 전체가 스크롤 없이 한 화면에 들어오게 배율 조정 (Ctrl+0)")
        fit_page_btn.clicked.connect(self._fit_page)
        tb1.addWidget(fit_page_btn)
        tb1.addSeparator()

        self.layout_btn_group = QButtonGroup(self)
        self.layout_btn_group.setExclusive(True)
        self.layout_buttons: dict[str, QPushButton] = {}
        for mode_key, lbl, tip in (
            ("single", "한쪽", "한쪽씩 보기"),
            ("two_up", "두쪽", "두쪽 보기: 홀수 왼쪽 | 짝수 오른쪽 (1쪽 | 2쪽)"),
            ("facing", "맞쪽", "맞쪽 보기 (책 제본): 표지 1쪽은 오른쪽, 2쪽|3쪽 짝수 왼쪽 · 홀수 오른쪽"),
        ):
            b = QPushButton(lbl)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setChecked(mode_key == "single")
            b.clicked.connect(lambda _c=False, mk=mode_key: self._set_view_layout(mk))
            self.layout_btn_group.addButton(b)
            self.layout_buttons[mode_key] = b
            tb1.addWidget(b)
        tb1.addSeparator()

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("문서 내 텍스트 검색...")
        self.search_input.setFixedWidth(180)
        self.search_input.returnPressed.connect(self._search_next)
        tb1.addWidget(self.search_input)

        find_btn = QPushButton("검색")
        find_btn.clicked.connect(self._search_next)
        tb1.addWidget(find_btn)
        tb1.addSeparator()

        tb1.addWidget(QLabel(" 캡처 DPI: "))
        self.dpi_combo = QComboBox()
        self.dpi_combo.addItems(["150", "200", "300"])
        self.dpi_combo.setCurrentText("200")
        tb1.addWidget(self.dpi_combo)
        tb1.addSeparator()

        self.act_ocr_quick = QAction("OCR 변환", self)
        self.act_ocr_quick.setToolTip("스캔된 PDF에 OCR 텍스트를 입혀 마우스로 선택·복사·검색 가능하게 만듭니다")
        self.act_ocr_quick.triggered.connect(self._run_ocr_in_place_prompt)
        tb1.addAction(self.act_ocr_quick)

        self.act_font_convert = QAction("글꼴 변환(옛한글)", self)
        self.act_font_convert.setToolTip("PC 내장 글꼴(함초롬/바탕/신명조 등)로 일괄 또는 부분 변환해 깨진 중세국어를 복구합니다")
        self.act_font_convert.triggered.connect(self._font_convert_dialog)
        tb1.addAction(self.act_font_convert)

        # 2행 툴바: 편집 및 주석 도구
        self.addToolBarBreak()
        tb2 = QToolBar("편집 도구")
        tb2.setMovable(False)
        self.addToolBar(tb2)

        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_actions: dict[ToolMode, QAction] = {}

        tool_specs: list[tuple[ToolMode, str, str] | None] = [
            (ToolMode.SELECT, "보기", "기본 보기 모드"),
            (ToolMode.SNAPSHOT, "영역 캡처", "드래그한 영역을 고해상도 스크린샷으로 클립보드 복사 및 저장"),
            None,
            (ToolMode.EDIT_TEXT, "텍스트 수정", "기존 텍스트 블록을 클릭하여 내용 수정"),
            (ToolMode.ADD_TEXT, "텍스트 추가", "클릭한 위치에 새 텍스트 삽입"),
            (ToolMode.ADD_IMAGE, "이미지", "드래그한 영역에 이미지 삽입"),
            (ToolMode.SIGNATURE, "서명", "전자 서명을 만들거나 불러와 드래그 영역에 배치"),
            None,
            (ToolMode.HIGHLIGHT, "형광펜", "드래그 영역 형광펜 표시"),
            (ToolMode.UNDERLINE, "밑줄", "드래그 영역 밑줄 표시"),
            (ToolMode.STRIKEOUT, "취소선", "드래그 영역 취소선 표시"),
            (ToolMode.NOTE, "메모", "클릭한 위치에 스티키 메모 추가"),
            None,
            (ToolMode.RECT, "사각형", "사각형 도형 그리기"),
            (ToolMode.OVAL, "타원", "타원 도형 그리기"),
            (ToolMode.LINE, "직선", "직선 그리기"),
            (ToolMode.ARROW, "화살표", "화살표 그리기"),
            (ToolMode.PEN, "펜", "자유 그리기"),
            (ToolMode.ERASER, "주석 지우개", "클릭한 위치의 주석 삭제"),
        ]

        for spec in tool_specs:
            if spec is None:
                tb2.addSeparator()
                continue
            mode, label, tip = spec
            act = QAction(label, self)
            act.setCheckable(True)
            act.setToolTip(tip)
            act.triggered.connect(lambda checked, m=mode: self._select_tool(m))
            self.tool_group.addAction(act)
            tb2.addAction(act)
            self._tool_actions[mode] = act

        self._tool_actions[ToolMode.SELECT].setChecked(True)

        tb2.addSeparator()
        self.color_btn = QPushButton("색상")
        self.color_btn.clicked.connect(self._pick_stroke_color)
        self._refresh_color_btn()
        tb2.addWidget(self.color_btn)

        tb2.addWidget(QLabel(" 굵기:"))
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 12.0)
        self.width_spin.setValue(2.0)
        self.width_spin.setSingleStep(0.5)
        self.width_spin.setFixedWidth(56)
        self.width_spin.valueChanged.connect(self._on_stroke_width_changed)
        tb2.addWidget(self.width_spin)

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow { background: #eef1f5; }
            QToolBar { background: #ffffff; border-bottom: 1px solid #d5dbe3; spacing: 4px; padding: 3px; }
            QToolButton { padding: 4px 8px; border-radius: 4px; }
            QToolButton:checked { background: #2563eb; color: #ffffff; font-weight: bold; }
            QToolButton:hover:!checked { background: #e2e8f0; }
            QScrollArea { background: #cbd5e1; border: none; }
            QListWidget { background: #f8fafc; border-right: 1px solid #d5dbe3; }
            QListWidget::item:selected { background: #dbeafe; color: #1e3a8a; border-radius: 4px; }
            """
        )

    def _refresh_color_btn(self) -> None:
        fg = "#ffffff" if self.stroke_color.lightness() < 128 else "#111111"
        self.color_btn.setStyleSheet(
            f"background-color: {self.stroke_color.name()}; color: {fg}; padding: 3px 10px; border-radius: 4px;"
        )

    # ------------------------------------------------------------------
    # 문서 열기 / 저장 / 렌더링
    # ------------------------------------------------------------------
    def _open_dialog(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "PDF 파일 열기", "", "PDF 파일 (*.pdf)"
        )
        if file_path:
            self.open_pdf(Path(file_path))

    def open_pdf(self, path: Path) -> None:
        password: str | None = None
        while True:
            try:
                new_doc = PdfDocument.open(path, password=password)
                break
            except PermissionError:
                pw, ok = QInputDialog.getText(
                    self,
                    "비밀번호 필요",
                    f"'{path.name}'은(는) 암호화되어 있습니다.\n비밀번호를 입력하세요:",
                    QLineEdit.EchoMode.Password,
                )
                if not ok:
                    return
                password = pw
            except Exception as exc:
                QMessageBox.critical(self, "열기 실패", f"PDF를 열 수 없습니다:\n{exc}")
                return

        if self.doc is not None:
            self.doc.close()
        self.doc = new_doc
        self.current_page = 0
        self._ocr_banner_dismissed = False
        self._search_results.clear()
        self._search_pages.clear()
        self._search_cursor = -1
        self._rebuild_thumbnails()
        self._render_current_page()
        self._update_ui_state()
        record_recent_file(path)
        self._refresh_recent_menu()
        self.status_label.setText(f"열림: {path.name} ({self.doc.page_count}페이지)")

    def _refresh_recent_menu(self) -> None:
        self.recent_menu.clear()
        recent = load_recent_files()
        if not recent:
            empty_act = self.recent_menu.addAction("(최근 연 파일 없음)")
            empty_act.setEnabled(False)
            return
        for i, path_str in enumerate(recent, start=1):
            p = Path(path_str)
            act = self.recent_menu.addAction(f"{i}. {p.name}")
            act.setToolTip(path_str)
            act.setStatusTip(path_str)
            act.triggered.connect(lambda checked=False, target=p: self._open_recent_file(target))
        self.recent_menu.addSeparator()
        self.recent_menu.addAction("최근 목록 비우기", self._clear_recent_files)

    def _open_recent_file(self, path: Path) -> None:
        if not path.exists():
            QMessageBox.warning(
                self,
                "파일을 찾을 수 없음",
                f"파일이 이동되었거나 삭제되었습니다:\n{path}",
            )
            remove_recent_file(path)
            self._refresh_recent_menu()
            return
        self.open_pdf(path)

    def _clear_recent_files(self) -> None:
        clear_recent_files()
        self._refresh_recent_menu()
        self.status_label.setText("최근 연 파일 목록을 비웠습니다.")

    def _new_blank_pdf(self) -> None:
        if self.doc is not None:
            self.doc.close()
        self.doc = PdfDocument.new_blank()
        self.current_page = 0
        self._search_results.clear()
        self._rebuild_thumbnails()
        self._render_current_page()
        self._update_ui_state()
        self.status_label.setText("새 빈 PDF 문서를 생성했습니다.")

    def _save_pdf(self) -> None:
        if self.doc is None:
            return
        if self.doc.file_path is None:
            self._save_pdf_as()
            return
        try:
            saved = self.doc.save()
            self._update_ui_state()
            self.status_label.setText(f"저장 완료: {saved.name}")
        except Exception as exc:
            QMessageBox.critical(self, "저장 실패", str(exc))

    def _save_pdf_as(self) -> None:
        if self.doc is None:
            return
        default_name = self.doc.file_path.name if self.doc.file_path else "document.pdf"
        file_path, _ = QFileDialog.getSaveFileName(
            self, "다른 이름으로 저장", default_name, "PDF 파일 (*.pdf)"
        )
        if not file_path:
            return
        try:
            saved = self.doc.save(file_path)
            record_recent_file(saved)
            self._refresh_recent_menu()
            self._update_ui_state()
            self.status_label.setText(f"저장 완료: {saved}")
        except Exception as exc:
            QMessageBox.critical(self, "저장 실패", str(exc))

    def _save_compressed(self) -> None:
        if self.doc is None:
            return
        stem = self.doc.file_path.stem if self.doc.file_path else "document"
        file_path, _ = QFileDialog.getSaveFileName(
            self, "압축 PDF 저장", f"{stem}_compressed.pdf", "PDF 파일 (*.pdf)"
        )
        if not file_path:
            return
        try:
            saved = self.doc.save(file_path, compress=True)
            size_kb = saved.stat().st_size / 1024.0
            QMessageBox.information(
                self, "압축 저장 완료", f"저장했습니다 ({size_kb:.1f} KB):\n{saved}"
            )
            self._update_ui_state()
        except Exception as exc:
            QMessageBox.critical(self, "압축 저장 실패", str(exc))

    def _print_pdf(self) -> None:
        if self.doc is None or self.doc.page_count == 0:
            return
        selected = self._selected_page_indices()
        dlg = AcrobatPrintDialog(
            self.doc,
            current_page=self.current_page,
            parent=self,
            selected_pages=selected,
        )
        if dlg.exec() == AcrobatPrintDialog.DialogCode.Accepted:
            self.status_label.setText(f"인쇄 전송 완료: {dlg.printed_pages}페이지")

    def _rebuild_thumbnails(self) -> None:
        self.thumb_list.blockSignals(True)
        self.thumb_list.clear()
        if self.doc is not None:
            for idx in range(self.doc.page_count):
                png = self.doc.render_thumbnail_png(idx, max_width=120)
                pix = QPixmap.fromImage(QImage.fromData(png, "PNG"))
                item = QListWidgetItem(QIcon(pix), f"{idx + 1} 페이지")
                item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
                self.thumb_list.addItem(item)
            if 0 <= self.current_page < self.doc.page_count:
                self.thumb_list.setCurrentRow(self.current_page)
        self.thumb_list.blockSignals(False)

    def _refresh_single_thumbnail(self, idx: int) -> None:
        if self.doc is None or not (0 <= idx < self.thumb_list.count()):
            return
        png = self.doc.render_thumbnail_png(idx, max_width=120)
        pix = QPixmap.fromImage(QImage.fromData(png, "PNG"))
        self.thumb_list.item(idx).setIcon(QIcon(pix))

    def _render_current_page(self) -> None:
        if self.doc is None or self.doc.page_count == 0:
            self.canvas.clear_page()
            self.canvas_right.hide()
            self.spread_host.adjustSize()
            self.ocr_banner.hide()
            return
        self.current_page = max(0, min(self.current_page, self.doc.page_count - 1))
        spread = compute_spread_pages(self.current_page, self.doc.page_count, self.view_layout_mode)

        def _render_into(cvs: PdfCanvas, page_idx: int | None, fallback_ref: int) -> bool:
            if page_idx is None:
                pw, ph = self.doc.page_size(fallback_ref)
                cvs.set_blank_spacer(int(round(pw * self.zoom)), int(round(ph * self.zoom)))
                return False
            png = self.doc.render_page_png(page_idx, zoom=self.zoom)
            blocks = self.doc.get_text_blocks(page_idx)
            chars = self.doc.get_text_chars(page_idx)
            rects = self._search_results.get(page_idx, [])
            cvs.set_page_image(
                png,
                self.zoom,
                search_rects=rects,
                text_blocks=blocks,
                text_chars=chars,
                page_index=page_idx,
            )
            return bool(chars)

        if len(spread) == 1:
            has_text = _render_into(self.canvas, spread[0], self.current_page)
            self.canvas_right.hide()
        else:
            left_idx, right_idx = spread[0], spread[1]
            ref_idx = left_idx if left_idx is not None else (right_idx if right_idx is not None else self.current_page)
            has_left_txt = _render_into(self.canvas, left_idx, ref_idx)
            has_right_txt = _render_into(self.canvas_right, right_idx, ref_idx)
            self.canvas_right.show()
            has_text = has_left_txt or has_right_txt

        self.spread_host.adjustSize()
        self.ocr_banner.setVisible((not has_text) and (not self._ocr_banner_dismissed))

        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(self.doc.page_count)
        self.page_spin.setValue(self.current_page + 1)
        self.page_spin.blockSignals(False)
        self.page_total_lbl.setText(f" / {self.doc.page_count} ")
        self.zoom_lbl.setText(f" {int(round(self.zoom * 100))}% ")

        # 다중 선택 중이 아닐 때만 현재 페이지 썸네일 단독 동기화
        if len(self.thumb_list.selectedIndexes()) <= 1:
            self.thumb_list.blockSignals(True)
            self.thumb_list.setCurrentRow(self.current_page)
            self.thumb_list.blockSignals(False)

    def _update_ui_state(self) -> None:
        has_doc = self.doc is not None
        self.act_save.setEnabled(has_doc)
        self.act_save_as.setEnabled(has_doc)
        self.act_compress.setEnabled(has_doc)
        self.act_print.setEnabled(has_doc)
        self.act_ocr_quick.setEnabled(has_doc)
        self.act_undo.setEnabled(has_doc and self.doc.can_undo)
        self.act_redo.setEnabled(has_doc and self.doc.can_redo)
        if has_doc:
            name = self.doc.file_path.name if self.doc.file_path else "제목 없음.pdf"
            star = " *" if self.doc.modified else ""
            self.setWindowTitle(f"{name}{star} - PDF Studio")
        else:
            self.setWindowTitle("PDF Studio - PDF 뷰어 & 편집기")

    # ------------------------------------------------------------------
    # 네비게이션, 줌, 검색, Undo/Redo
    # ------------------------------------------------------------------
    def _go_to_page(self, idx: int, *, scroll_to_bottom: bool = False) -> None:
        if self.doc is None:
            return
        clamped = max(0, min(idx, self.doc.page_count - 1))
        if clamped != self.current_page:
            self.current_page = clamped
            self._render_current_page()
            vbar = self.scroll_area.verticalScrollBar()
            vbar.setValue(vbar.maximum() if scroll_to_bottom else vbar.minimum())

    def _scroll_next_page(self) -> None:
        if self.doc is not None and self.current_page < self.doc.page_count - 1:
            nxt = step_spread_page(self.current_page, self.doc.page_count, self.view_layout_mode, 1)
            if nxt != self.current_page:
                self._go_to_page(nxt, scroll_to_bottom=False)

    def _scroll_prev_page(self) -> None:
        if self.doc is not None and self.current_page > 0:
            prv = step_spread_page(self.current_page, self.doc.page_count, self.view_layout_mode, -1)
            if prv != self.current_page:
                self._go_to_page(prv, scroll_to_bottom=True)

    def _selected_page_indices(self) -> list[int]:
        """좌측 썸네일에서 선택된 페이지 인덱스 목록(정렬됨)을 반환합니다."""
        if self.doc is None:
            return []
        rows = sorted(
            {idx.row() for idx in self.thumb_list.selectedIndexes() if 0 <= idx.row() < self.doc.page_count}
        )
        return rows if rows else [self.current_page]

    def _on_thumb_selected(self, row: int) -> None:
        if row >= 0:
            self._go_to_page(row)

    def _on_thumb_selection_changed(self) -> None:
        if self.doc is None:
            return
        rows = sorted({idx.row() for idx in self.thumb_list.selectedIndexes()})
        if len(rows) > 1:
            self.status_label.setText(
                f"{len(rows)}개 페이지 선택됨 (회전·삭제·추출·인쇄를 한 번에 적용할 수 있습니다)"
            )

    def _on_text_selection_changed(self, text: str) -> None:
        if text:
            self.status_label.setText(
                f"텍스트 {len(text)}자 선택됨 — Ctrl+C 또는 우클릭으로 복사할 수 있습니다."
            )

    def _on_text_copied(self, text: str) -> None:
        self.status_label.setText(f"선택한 텍스트({len(text)}자)를 클립보드에 복사했습니다.")

    def _on_highlight_selection(self, rects: list) -> None:
        if self.doc is None or not rects:
            return
        for r in rects:
            self.doc.add_markup(self.current_page, r, kind="highlight")
        self.canvas.clear_text_selection()
        self._render_current_page()
        self._refresh_single_thumbnail(self.current_page)
        self._update_ui_state()
        self.status_label.setText("선택한 텍스트에 형광펜을 적용했습니다.")

    def _dismiss_ocr_banner(self) -> None:
        self._ocr_banner_dismissed = True
        self.ocr_banner.hide()

    def _adjust_zoom(self, delta: float) -> None:
        if self.doc is None:
            return
        self.zoom = max(0.4, min(4.0, round(self.zoom + delta, 2)))
        self._render_current_page()

    def _on_canvas_page_activated(self, page_idx: int) -> None:
        if self.doc is None or not (0 <= page_idx < self.doc.page_count):
            return
        if self.current_page != page_idx:
            self.current_page = page_idx
            self.page_spin.blockSignals(True)
            self.page_spin.setValue(self.current_page + 1)
            self.page_spin.blockSignals(False)
            if len(self.thumb_list.selectedIndexes()) <= 1:
                self.thumb_list.blockSignals(True)
                self.thumb_list.setCurrentRow(self.current_page)
                self.thumb_list.blockSignals(False)

    def _step_page(self, direction: int) -> None:
        if self.doc is None:
            return
        nxt = step_spread_page(self.current_page, self.doc.page_count, self.view_layout_mode, direction)
        self._go_to_page(nxt)

    def _set_view_layout(self, mode: str) -> None:
        if mode not in ("single", "two_up", "facing"):
            mode = "single"
        self.view_layout_mode = mode
        if mode in self.layout_buttons:
            self.layout_buttons[mode].setChecked(True)
        self.act_view_single.setChecked(mode == "single")
        self.act_view_two_up.setChecked(mode == "two_up")
        self.act_view_facing.setChecked(mode == "facing")
        names = {"single": "한쪽 보기", "two_up": "두쪽 보기 (1|2)", "facing": "맞쪽 보기 (책 제본 2|3)"}
        self.status_label.setText(f"보기 모드: {names.get(mode, mode)}")
        if self.doc is not None:
            self._render_current_page()

    def _spread_base_dimensions(self) -> tuple[float, float]:
        """현재 보기 모드에서 100% 배율 기준 전체 (폭, 높이)를 반환합니다."""
        if self.doc is None or self.doc.page_count == 0:
            return (595.0, 842.0)
        spread = compute_spread_pages(self.current_page, self.doc.page_count, self.view_layout_mode)
        ref = next((p for p in spread if p is not None), self.current_page)
        if len(spread) == 1:
            return self.doc.page_size(ref)
        w1, h1 = self.doc.page_size(spread[0] if spread[0] is not None else ref)
        w2, h2 = self.doc.page_size(spread[1] if spread[1] is not None else ref)
        return (w1 + w2 + 14.0, max(h1, h2))

    def _fit_width(self) -> None:
        if self.doc is None:
            return
        total_w, _total_h = self._spread_base_dimensions()
        avail_w = max(300, self.scroll_area.viewport().width() - 40)
        self.zoom = max(0.3, min(3.5, round(avail_w / max(total_w, 1.0), 3)))
        self._render_current_page()

    def _fit_page(self) -> None:
        if self.doc is None:
            return
        total_w, total_h = self._spread_base_dimensions()
        avail_w = max(240, self.scroll_area.viewport().width() - 40)
        avail_h = max(240, self.scroll_area.viewport().height() - 40)
        scale = min(avail_w / max(total_w, 1.0), avail_h / max(total_h, 1.0))
        self.zoom = max(0.25, min(3.5, round(scale, 3)))
        self._render_current_page()

    def _focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _search_next(self) -> None:
        if self.doc is None:
            return
        query = self.search_input.text().strip()
        if not query:
            self._search_results.clear()
            self._render_current_page()
            return
        self._search_results = self.doc.search_text(query)
        self._search_pages = sorted(self._search_results.keys())
        if not self._search_pages:
            self._render_current_page()
            self.status_label.setText(f"검색 결과 없음: '{query}'")
            return
        self._search_cursor = (self._search_cursor + 1) % len(self._search_pages)
        target_page = self._search_pages[self._search_cursor]
        self.current_page = target_page
        self._render_current_page()
        total_hits = sum(len(v) for v in self._search_results.values())
        self.status_label.setText(
            f"검색 '{query}': {len(self._search_pages)}개 페이지에서 {total_hits}건 발견 "
            f"(현재 {target_page + 1}페이지)"
        )

    def _undo(self) -> None:
        if self.doc and self.doc.undo():
            self._rebuild_thumbnails()
            self._render_current_page()
            self._update_ui_state()

    def _font_convert_dialog(self) -> None:
        if self.doc is None:
            QMessageBox.information(self, "문서 필요", "먼저 PDF 문서를 열어 주세요.")
            return
        fonts = list_system_fonts()
        if not fonts:
            QMessageBox.warning(self, "글꼴 없음", "PC에서 사용 가능한 한글 내장 글꼴을 찾지 못했습니다.")
            return
        dlg = FontConvertDialog(fonts, self.doc.page_count, self.current_page, parent=self)
        if dlg.exec() != FontConvertDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        font_path = str(vals.get("font_path") or "")
        if not font_path:
            return
        scope = str(vals.get("scope") or "current")
        only_old = bool(vals.get("only_old_hangul", False))

        if scope == "region":
            self._pending_font_convert = {"font_path": font_path, "only_old_hangul": only_old}
            self._select_tool(ToolMode.CAPTURE)
            self.status_label.setText("글꼴을 바꿀 영역을 마우스로 드래그해 선택하세요.")
            return

        indices = [self.current_page] if scope == "current" else list(range(self.doc.page_count))
        try:
            count = self.doc.convert_font_in_pages(
                font_path,
                page_indices=indices,
                only_old_hangul=only_old,
            )
            self._rebuild_thumbnails()
            self._render_current_page()
            self._update_ui_state()
            scope_lbl = f"{self.current_page + 1}페이지" if scope == "current" else f"전체 {self.doc.page_count}페이지"
            self.status_label.setText(f"{scope_lbl} 글꼴 변환 완료 ({count}개 텍스트 구간)")
            QMessageBox.information(
                self,
                "글꼴 변환 완료",
                f"{scope_lbl}에서 {count}개 텍스트 구간의 글꼴을 변환했습니다.\n"
                "(결과가 어색하면 Ctrl+Z로 바로 되돌릴 수 있습니다.)",
            )
        except Exception as exc:
            QMessageBox.warning(self, "글꼴 변환 오류", str(exc))
            self.status_label.setText("실행 취소했습니다.")

    def _redo(self) -> None:
        if self.doc and self.doc.redo():
            self._rebuild_thumbnails()
            self._render_current_page()
            self._update_ui_state()

    def _font_convert_dialog(self) -> None:
        if self.doc is None:
            QMessageBox.information(self, "문서 필요", "먼저 PDF 문서를 열어 주세요.")
            return
        fonts = list_system_fonts()
        if not fonts:
            QMessageBox.warning(self, "글꼴 없음", "PC에서 사용 가능한 한글 내장 글꼴을 찾지 못했습니다.")
            return
        dlg = FontConvertDialog(fonts, self.doc.page_count, self.current_page, parent=self)
        if dlg.exec() != FontConvertDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        font_path = str(vals.get("font_path") or "")
        if not font_path:
            return
        scope = str(vals.get("scope") or "current")
        only_old = bool(vals.get("only_old_hangul", False))

        if scope == "region":
            self._pending_font_convert = {"font_path": font_path, "only_old_hangul": only_old}
            self._select_tool(ToolMode.CAPTURE)
            self.status_label.setText("글꼴을 바꿀 영역을 마우스로 드래그해 선택하세요.")
            return

        indices = [self.current_page] if scope == "current" else list(range(self.doc.page_count))
        try:
            count = self.doc.convert_font_in_pages(
                font_path,
                page_indices=indices,
                only_old_hangul=only_old,
            )
            self._rebuild_thumbnails()
            self._render_current_page()
            self._update_ui_state()
            scope_lbl = f"{self.current_page + 1}페이지" if scope == "current" else f"전체 {self.doc.page_count}페이지"
            self.status_label.setText(f"{scope_lbl} 글꼴 변환 완료 ({count}개 텍스트 구간)")
            QMessageBox.information(
                self,
                "글꼴 변환 완료",
                f"{scope_lbl}에서 {count}개 텍스트 구간의 글꼴을 변환했습니다.\n"
                "(결과가 어색하면 Ctrl+Z로 바로 되돌릴 수 있습니다.)",
            )
        except Exception as exc:
            QMessageBox.warning(self, "글꼴 변환 오류", str(exc))
            self.status_label.setText("다시 실행했습니다.")

    # ------------------------------------------------------------------
    # 도구 선택 및 캔버스 액션 처리
    # ------------------------------------------------------------------
    def _select_tool(self, mode: ToolMode) -> None:
        if mode == ToolMode.SIGNATURE:
            dlg = SignaturePadDialog(self)
            if dlg.exec() != SignaturePadDialog.DialogCode.Accepted:
                self._tool_actions[ToolMode.SELECT].setChecked(True)
                self.canvas.set_tool(ToolMode.SELECT)
                self.canvas_right.set_tool(ToolMode.SELECT)
                return
            self._pending_signature = dlg.signature_png_bytes()
            self.status_label.setText("서명이 준비되었습니다. 페이지 위에서 드래그하여 배치하세요.")
        else:
            tips = {
                ToolMode.SELECT: "보기 모드",
                ToolMode.SNAPSHOT: "영역 캡처 모드: 캡처할 영역을 드래그하세요.",
                ToolMode.EDIT_TEXT: "텍스트 수정 모드: 파란 점선 박스 안의 기존 텍스트를 클릭하세요.",
                ToolMode.ADD_TEXT: "텍스트 추가 모드: 글자를 넣을 위치를 클릭하세요.",
                ToolMode.ADD_IMAGE: "이미지 삽입 모드: 이미지를 넣을 영역을 드래그하세요.",
                ToolMode.HIGHLIGHT: "형광펜 모드: 표시할 영역을 드래그하세요.",
                ToolMode.UNDERLINE: "밑줄 모드: 밑줄을 그을 영역을 드래그하세요.",
                ToolMode.STRIKEOUT: "취소선 모드: 취소선을 그을 영역을 드래그하세요.",
                ToolMode.NOTE: "메모 모드: 메모를 추가할 위치를 클릭하세요.",
                ToolMode.RECT: "사각형 모드: 드래그하여 사각형을 그리세요.",
                ToolMode.OVAL: "타원 모드: 드래그하여 타원을 그리세요.",
                ToolMode.LINE: "직선 모드: 드래그하여 직선을 그리세요.",
                ToolMode.ARROW: "화살표 모드: 드래그하여 화살표를 그리세요.",
                ToolMode.PEN: "펜 모드: 자유롭게 그리세요.",
                ToolMode.ERASER: "주석 지우개 모드: 삭제할 주석을 클릭하세요.",
            }
            self.status_label.setText(tips.get(mode, ""))
        self.canvas.set_tool(mode)
        self.canvas_right.set_tool(mode)

    def _pick_stroke_color(self) -> None:
        c = QColorDialog.getColor(self.stroke_color, self, "도형/펜 색상")
        if c.isValid():
            self.stroke_color = c
            self._refresh_color_btn()
            self.canvas.set_stroke_style(self.stroke_color, self.stroke_width)
            self.canvas_right.set_stroke_style(self.stroke_color, self.stroke_width)

    def _on_stroke_width_changed(self, value: float) -> None:
        self.stroke_width = float(value)
        self.canvas.set_stroke_style(self.stroke_color, self.stroke_width)
        self.canvas_right.set_stroke_style(self.stroke_color, self.stroke_width)

    def _on_region_captured(self, rect_pts: tuple) -> None:
        if self.doc is None:
            return
        if self._pending_font_convert is not None:
            cfg = self._pending_font_convert
            self._pending_font_convert = None
            self._select_tool(ToolMode.SELECT)
            try:
                count = self.doc.convert_font_in_pages(
                    str(cfg["font_path"]),
                    page_indices=[self.current_page],
                    rect=rect_pts,
                    only_old_hangul=bool(cfg.get("only_old_hangul", False)),
                )
                self._rebuild_thumbnails()
                self._render_current_page()
                self._update_ui_state()
                self.status_label.setText(f"선택 영역 글꼴 변환 완료 ({count}개 텍스트 구간)")
                QMessageBox.information(
                    self,
                    "부분 글꼴 변환 완료",
                    f"선택한 영역의 텍스트 {count}개 구간을 지정한 내장 글꼴로 변환했습니다.",
                )
            except Exception as exc:
                QMessageBox.warning(self, "글꼴 변환 오류", str(exc))
            return
        dpi = int(self.dpi_combo.currentText())
        try:
            png = self.doc.capture_region_png(self.current_page, rect_pts, dpi=dpi)
            img = QImage.fromData(png, "PNG")
            QApplication.clipboard().setImage(img)
            self.status_label.setText(
                f"영역 스크린샷 복사 완료 ({img.width()}×{img.height()} px, {dpi} DPI)"
            )
            dlg = SnapshotPreviewDialog(png, dpi, self)
            dlg.exec()
        except Exception as exc:
            QMessageBox.warning(self, "캡처 오류", str(exc))

    def _on_edit_text_block(self, blk: TextBlockInfo) -> None:
        if self.doc is None:
            return
        dlg = TextEditDialog(
            title="기존 텍스트 수정",
            initial_text=blk.text,
            initial_size=blk.fontsize,
            show_bg_color=True,
            parent=self,
        )
        if dlg.exec() != TextEditDialog.DialogCode.Accepted:
            return
        new_text, size, fg, bg = dlg.values()
        try:
            self.doc.replace_text_in_rect(
                self.current_page, blk.bbox, new_text, fontsize=size, color=fg, bg_color=bg
            )
            self._render_current_page()
            self._refresh_single_thumbnail(self.current_page)
            self._update_ui_state()
            self.status_label.setText("기존 텍스트를 수정했습니다.")
        except Exception as exc:
            QMessageBox.critical(self, "텍스트 수정 실패", str(exc))

    def _on_add_text(self, pt: tuple) -> None:
        if self.doc is None:
            return
        dlg = TextEditDialog(title="새 텍스트 추가", parent=self)
        if dlg.exec() != TextEditDialog.DialogCode.Accepted:
            return
        text, size, fg, _ = dlg.values()
        if not text.strip():
            return
        self.doc.insert_text(self.current_page, pt, text, fontsize=size, color=fg)
        self._render_current_page()
        self._refresh_single_thumbnail(self.current_page)
        self._update_ui_state()
        self.status_label.setText("텍스트를 추가했습니다.")

    def _on_place_image(self, rect_pts: tuple, kind: str) -> None:
        if self.doc is None:
            return
        if kind == "signature":
            if self._pending_signature is None:
                return
            self.doc.insert_image(self.current_page, rect_pts, self._pending_signature)
            self.status_label.setText("서명을 삽입했습니다.")
        else:
            file_path, _ = QFileDialog.getOpenFileName(
                self, "삽입할 이미지 선택", "", "이미지 파일 (*.png *.jpg *.jpeg *.bmp)"
            )
            if not file_path:
                return
            self.doc.insert_image(self.current_page, rect_pts, file_path)
            self.status_label.setText(f"이미지 삽입: {Path(file_path).name}")

        self._render_current_page()
        self._refresh_single_thumbnail(self.current_page)
        self._update_ui_state()

    def _on_add_markup(self, rect_pts: tuple, kind: str) -> None:
        if self.doc is None:
            return
        self.doc.add_markup(self.current_page, rect_pts, kind=kind)
        self._render_current_page()
        self._refresh_single_thumbnail(self.current_page)
        self._update_ui_state()

    def _on_add_note(self, pt: tuple) -> None:
        if self.doc is None:
            return
        text, ok = QInputDialog.getMultiLineText(self, "메모 추가", "메모 내용을 입력하세요:")
        if not ok or not text.strip():
            return
        self.doc.add_sticky_note(self.current_page, pt, text)
        self._render_current_page()
        self._refresh_single_thumbnail(self.current_page)
        self._update_ui_state()
        self.status_label.setText("메모 주석을 추가했습니다.")

    def _on_add_shape(self, shape_type: str, p1: tuple, p2: tuple) -> None:
        if self.doc is None:
            return
        self.doc.add_shape(
            self.current_page,
            shape_type,
            p1,
            p2,
            color=qcolor_to_rgb_float(self.stroke_color),
            width=self.stroke_width,
        )
        self._render_current_page()
        self._refresh_single_thumbnail(self.current_page)
        self._update_ui_state()

    def _on_add_ink(self, strokes: list) -> None:
        if self.doc is None:
            return
        self.doc.add_ink(
            self.current_page,
            strokes,
            color=qcolor_to_rgb_float(self.stroke_color),
            width=self.stroke_width,
        )
        self._render_current_page()
        self._refresh_single_thumbnail(self.current_page)
        self._update_ui_state()

    def _on_erase_annot(self, pt: tuple) -> None:
        if self.doc is None:
            return
        if self.doc.delete_annot_at(self.current_page, pt):
            self._render_current_page()
            self._refresh_single_thumbnail(self.current_page)
            self._update_ui_state()
            self.status_label.setText("주석을 삭제했습니다.")
        else:
            self.status_label.setText("해당 위치에 삭제할 주석이 없습니다.")

    # ------------------------------------------------------------------
    # 페이지 관리 (회전, 삭제, 복제, 순서변경, 병합, 분할)
    # ------------------------------------------------------------------
    def _rotate_current(self, deg: int) -> None:
        if self.doc is None:
            return
        indices = self._selected_page_indices()
        self.doc.rotate_pages(indices, deg)
        self._render_current_page()
        for idx in indices:
            self._refresh_single_thumbnail(idx)
        self._update_ui_state()
        if len(indices) > 1:
            self.status_label.setText(f"선택한 {len(indices)}개 페이지를 회전했습니다.")

    def _duplicate_current(self) -> None:
        if self.doc is None:
            return
        new_idx = self.doc.duplicate_page(self.current_page)
        self.current_page = new_idx
        self._rebuild_thumbnails()
        self._render_current_page()
        self._update_ui_state()

    def _insert_blank_after(self) -> None:
        if self.doc is None:
            return
        w, h = self.doc.page_size(self.current_page)
        new_idx = self.doc.insert_blank_page(self.current_page + 1, width=w, height=h)
        self.current_page = new_idx
        self._rebuild_thumbnails()
        self._render_current_page()
        self._update_ui_state()

    def _delete_current(self) -> None:
        if self.doc is None:
            return
        indices = self._selected_page_indices()
        try:
            self.doc.delete_pages(indices)
            self.current_page = min(indices[0], self.doc.page_count - 1)
            self._rebuild_thumbnails()
            self._render_current_page()
            self._update_ui_state()
            if len(indices) > 1:
                self.status_label.setText(f"선택한 {len(indices)}개 페이지를 삭제했습니다.")
        except ValueError as exc:
            QMessageBox.warning(self, "삭제 불가", str(exc))

    def _font_convert_dialog(self) -> None:
        if self.doc is None:
            QMessageBox.information(self, "문서 필요", "먼저 PDF 문서를 열어 주세요.")
            return
        fonts = list_system_fonts()
        if not fonts:
            QMessageBox.warning(self, "글꼴 없음", "PC에서 사용 가능한 한글 내장 글꼴을 찾지 못했습니다.")
            return
        dlg = FontConvertDialog(fonts, self.doc.page_count, self.current_page, parent=self)
        if dlg.exec() != FontConvertDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        font_path = str(vals.get("font_path") or "")
        if not font_path:
            return
        scope = str(vals.get("scope") or "current")
        only_old = bool(vals.get("only_old_hangul", False))

        if scope == "region":
            self._pending_font_convert = {"font_path": font_path, "only_old_hangul": only_old}
            self._select_tool(ToolMode.CAPTURE)
            self.status_label.setText("글꼴을 바꿀 영역을 마우스로 드래그해 선택하세요.")
            return

        indices = [self.current_page] if scope == "current" else list(range(self.doc.page_count))
        try:
            count = self.doc.convert_font_in_pages(
                font_path,
                page_indices=indices,
                only_old_hangul=only_old,
            )
            self._rebuild_thumbnails()
            self._render_current_page()
            self._update_ui_state()
            scope_lbl = f"{self.current_page + 1}페이지" if scope == "current" else f"전체 {self.doc.page_count}페이지"
            self.status_label.setText(f"{scope_lbl} 글꼴 변환 완료 ({count}개 텍스트 구간)")
            QMessageBox.information(
                self,
                "글꼴 변환 완료",
                f"{scope_lbl}에서 {count}개 텍스트 구간의 글꼴을 변환했습니다.\n"
                "(결과가 어색하면 Ctrl+Z로 바로 되돌릴 수 있습니다.)",
            )
        except Exception as exc:
            QMessageBox.warning(self, "글꼴 변환 오류", str(exc))

    def _on_page_reordered(self, from_idx: int, to_idx: int) -> None:
        if self.doc is None:
            return
        self.doc.move_page(from_idx, to_idx)
        self.current_page = to_idx
        self._rebuild_thumbnails()
        self._render_current_page()
        self._update_ui_state()
        self.status_label.setText(f"{from_idx + 1}페이지를 {to_idx + 1}번 위치로 이동했습니다.")

    def _show_thumb_menu(self, pos) -> None:
        if self.doc is None:
            return
        item = self.thumb_list.itemAt(pos)
        if item is None:
            return
        idx = self.thumb_list.row(item)
        # 우클릭한 항목이 이미 다중 선택 안에 있으면 선택 유지, 아니면 단독 선택
        if not item.isSelected():
            self.thumb_list.clearSelection()
            item.setSelected(True)
            self._go_to_page(idx)

        selected = self._selected_page_indices()
        count = len(selected)
        prefix = f"선택한 {count}페이지 " if count > 1 else ""

        menu = QMenu(self)
        menu.addAction(f"{prefix}오른쪽 90° 회전", lambda: self._rotate_current(90))
        menu.addAction(f"{prefix}왼쪽 90° 회전", lambda: self._rotate_current(-90))
        menu.addAction(f"{prefix}인쇄...", self._print_pdf)
        if count == 1:
            menu.addSeparator()
            menu.addAction("페이지 복제", self._duplicate_current)
            menu.addAction("뒤에 빈 페이지 삽입", self._insert_blank_after)
        menu.addSeparator()
        menu.addAction(
            f"{prefix}그림으로 저장 (PNG/JPG)...",
            lambda: self._save_selected_pages_as_images(selected),
        )
        menu.addAction(
            f"{prefix}추출 저장..." if count > 1 else "이 페이지만 추출 저장...",
            lambda: self._extract_selected_pages(selected),
        )
        menu.addAction(f"{prefix}삭제", self._delete_current)
        menu.exec(self.thumb_list.mapToGlobal(pos))

    def _save_selected_pages_as_images(self, indices: list[int]) -> None:
        if self.doc is None or not indices:
            return
        dpi = int(self.dpi_combo.currentText())
        stem = self.doc.file_path.stem if self.doc.file_path else "page"

        try:
            if len(indices) == 1:
                idx = indices[0]
                default_name = f"{stem}_p{idx + 1}.png"
                file_path, selected_filter = QFileDialog.getSaveFileName(
                    self,
                    "페이지를 그림으로 저장",
                    default_name,
                    "PNG 이미지 (*.png);;JPG 이미지 (*.jpg *.jpeg)",
                )
                if not file_path:
                    return
                fmt = (
                    "jpg"
                    if ("JPG" in selected_filter or file_path.lower().endswith((".jpg", ".jpeg")))
                    else "png"
                )
                saved = self.doc.save_page_as_image(idx, file_path, fmt=fmt, dpi=dpi)
                self.status_label.setText(f"그림 저장 완료: {saved.name} ({dpi} DPI)")
                QMessageBox.information(self, "그림 저장 완료", f"저장했습니다:\n{saved}")
            else:
                fmt_choice, ok = QInputDialog.getItem(
                    self,
                    "이미지 형식 선택",
                    f"선택한 {len(indices)}개 페이지를 저장할 그림 형식:",
                    ["PNG", "JPG"],
                    0,
                    False,
                )
                if not ok:
                    return
                folder = QFileDialog.getExistingDirectory(self, "그림을 저장할 폴더 선택")
                if not folder:
                    return
                ext = fmt_choice.lower()
                pad = max(2, len(str(self.doc.page_count)))
                out_dir = Path(folder)
                for idx in indices:
                    out_file = out_dir / f"{stem}_p{idx + 1:0{pad}d}.{ext}"
                    self.doc.save_page_as_image(idx, out_file, fmt=ext, dpi=dpi)
                self.status_label.setText(
                    f"선택한 {len(indices)}개 페이지를 {fmt_choice} 그림으로 저장했습니다."
                )
                QMessageBox.information(
                    self,
                    "그림 저장 완료",
                    f"{len(indices)}개 페이지를 {fmt_choice}로 저장했습니다:\n{out_dir}",
                )
        except Exception as exc:
            QMessageBox.critical(self, "그림 저장 실패", str(exc))

    def _extract_selected_pages(self, indices: list[int]) -> None:
        if self.doc is None or not indices:
            return
        default_name = (
            f"page_{indices[0] + 1}.pdf" if len(indices) == 1 else f"selected_{len(indices)}pages.pdf"
        )
        file_path, _ = QFileDialog.getSaveFileName(
            self, "페이지 추출 저장", default_name, "PDF 파일 (*.pdf)"
        )
        if file_path:
            self.doc.extract_pages(indices, file_path)
            QMessageBox.information(
                self, "추출 완료", f"{len(indices)}개 페이지를 저장했습니다:\n{file_path}"
            )

    def _merge_pdfs_dialog(self) -> None:
        dlg = MergeDialog(self)
        if self.doc is None:
            dlg.append_current_cb.setEnabled(False)
        if dlg.exec() != MergeDialog.DialogCode.Accepted:
            return
        files = dlg.selected_files()
        if not files:
            QMessageBox.warning(self, "알림", "합칠 PDF 파일을 1개 이상 추가해 주세요.")
            return
        try:
            if dlg.append_current_cb.isChecked() and self.doc is not None:
                total_added = 0
                for f in files:
                    total_added += self.doc.append_pdf(f)
                self._rebuild_thumbnails()
                self._render_current_page()
                self._update_ui_state()
                QMessageBox.information(
                    self, "병합 완료", f"현재 문서 끝에 총 {total_added}페이지를 합쳤습니다."
                )
            else:
                out_path, _ = QFileDialog.getSaveFileName(
                    self, "병합된 PDF 저장", "merged.pdf", "PDF 파일 (*.pdf)"
                )
                if not out_path:
                    return
                saved = PdfDocument.merge_files(files, out_path)
                QMessageBox.information(self, "병합 완료", f"저장했습니다:\n{saved}")
                self.open_pdf(saved)
        except Exception as exc:
            QMessageBox.critical(self, "병합 실패", str(exc))

    def _split_extract_dialog(self) -> None:
        if self.doc is None:
            return
        dlg = SplitExtractDialog(self.doc.page_count, self.current_page, self)
        if dlg.exec() != SplitExtractDialog.DialogCode.Accepted:
            return
        split_all, range_expr = dlg.values()
        try:
            if split_all:
                folder = QFileDialog.getExistingDirectory(self, "분할 파일을 저장할 폴더 선택")
                if not folder:
                    return
                prefix = self.doc.file_path.stem if self.doc.file_path else "page"
                created = self.doc.split_all_pages(folder, prefix=prefix)
                QMessageBox.information(
                    self, "분할 완료", f"{len(created)}개 PDF 파일을 저장했습니다:\n{folder}"
                )
            else:
                indices = parse_page_ranges(range_expr, self.doc.page_count)
                out_path, _ = QFileDialog.getSaveFileName(
                    self, "추출 PDF 저장", "extracted.pdf", "PDF 파일 (*.pdf)"
                )
                if not out_path:
                    return
                saved = self.doc.extract_pages(indices, out_path)
                QMessageBox.information(
                    self, "추출 완료", f"{len(indices)}페이지를 추출했습니다:\n{saved}"
                )
        except Exception as exc:
            QMessageBox.critical(self, "분할/추출 실패", str(exc))

    # ------------------------------------------------------------------
    # 변환 (PDF↔이미지, PDF→Word) · OCR · 워터마크 · 암호화
    # ------------------------------------------------------------------
    def _run_background(self, title: str, fn: Callable, on_done: Callable) -> None:
        progress = QProgressDialog(title, "", 0, 0, self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.show()

        worker = _WorkerThread(fn, self)
        self._worker = worker

        def _on_progress(cur: int, tot: int) -> None:
            if tot > 0:
                progress.setMaximum(tot)
                progress.setValue(cur)

        def _on_ok(result) -> None:
            progress.close()
            self._worker = None
            on_done(result)

        def _on_fail(msg: str) -> None:
            progress.close()
            self._worker = None
            QMessageBox.critical(self, "작업 실패", msg)

        worker.progress.connect(_on_progress)
        worker.finished_ok.connect(_on_ok)
        worker.failed.connect(_on_fail)
        worker.start()

    def _export_temp_pdf(self) -> Path:
        assert self.doc is not None
        tmp = Path(tempfile.gettempdir()) / "pdf_studio_work.pdf"
        self.doc.raw.save(tmp, deflate=True)
        return tmp

    def _export_images(self) -> None:
        if self.doc is None:
            return
        fmt, ok = QInputDialog.getItem(
            self, "이미지 형식 선택", "내보낼 형식:", ["png", "jpg"], 0, False
        )
        if not ok:
            return
        folder = QFileDialog.getExistingDirectory(self, "이미지를 저장할 폴더 선택")
        if not folder:
            return
        tmp_pdf = self._export_temp_pdf()
        prefix = self.doc.file_path.stem if self.doc.file_path else "page"
        dpi = int(self.dpi_combo.currentText())

        def task(_cb):
            return pdf_to_images(tmp_pdf, folder, fmt=fmt, dpi=dpi, prefix=prefix)

        self._run_background(
            "PDF를 이미지로 변환하는 중...",
            task,
            lambda files: QMessageBox.information(
                self, "변환 완료", f"{len(files)}개 이미지를 저장했습니다:\n{folder}"
            ),
        )

    def _images_to_pdf_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "PDF로 합칠 이미지 선택", "", "이미지 파일 (*.png *.jpg *.jpeg *.bmp)"
        )
        if not files:
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self, "생성할 PDF 저장", "images.pdf", "PDF 파일 (*.pdf)"
        )
        if not out_path:
            return
        try:
            saved = images_to_pdf(files, out_path)
            QMessageBox.information(self, "생성 완료", f"PDF를 생성했습니다:\n{saved}")
            self.open_pdf(saved)
        except Exception as exc:
            QMessageBox.critical(self, "변환 실패", str(exc))

    def _export_word(self) -> None:
        if self.doc is None:
            return
        stem = self.doc.file_path.stem if self.doc.file_path else "document"
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Word 문서로 저장", f"{stem}.docx", "Word 문서 (*.docx)"
        )
        if not out_path:
            return
        tmp_pdf = self._export_temp_pdf()

        def task(_cb):
            return pdf_to_word(tmp_pdf, out_path)

        self._run_background(
            "PDF를 Word(.docx)로 변환하는 중...",
            task,
            lambda saved: QMessageBox.information(
                self, "변환 완료", f"Word 문서로 변환했습니다:\n{saved}"
            ),
        )

    def _run_ocr_in_place_prompt(self) -> None:
        if self.doc is None:
            return
        selected = self._selected_page_indices()
        options = [
            f"현재 페이지 ({self.current_page + 1}p)",
            f"전체 페이지 (1-{self.doc.page_count}p)",
        ]
        if len(selected) > 1:
            options.insert(1, f"선택한 {len(selected)}개 페이지")
        scope, ok = QInputDialog.getItem(
            self,
            "OCR 텍스트 변환 (바로 선택/복사)",
            "OCR 텍스트 레이어를 입힐 페이지 범위:",
            options,
            0,
            False,
        )
        if not ok:
            return
        if scope.startswith("현재"):
            indices: list[int] | None = [self.current_page]
        elif scope.startswith("선택한"):
            indices = selected
        else:
            indices = None
        self._run_ocr_in_place(page_indices=indices)

    def _run_ocr_in_place(
        self,
        *,
        current_only: bool = False,
        page_indices: list[int] | None = None,
    ) -> None:
        if self.doc is None:
            return
        targets = [self.current_page] if current_only else page_indices
        tmp_pdf = self._export_temp_pdf()

        def task(cb):
            return ocr_pdf_pages(tmp_pdf, page_indices=targets, dpi=200, progress_cb=cb)

        def done(recognized: dict) -> None:
            if self.doc is None:
                return
            lines_added = self.doc.embed_ocr_results(recognized, dpi=200)
            self._render_current_page()
            self._update_ui_state()
            self.status_label.setText(
                f"OCR 변환 완료: {lines_added}개 텍스트 줄 인식 — 이제 마우스로 드래그해 복사·검색할 수 있습니다."
            )
            if lines_added == 0:
                QMessageBox.information(
                    self, "OCR 완료", "인식된 텍스트가 없습니다. 이미지 해상도나 내용을 확인해 주세요."
                )

        self._run_background(
            "OCR 텍스트 인식 중... (최초 실행 시 모델 로드에 수 초 소요)",
            task,
            done,
        )

    def _run_ocr_text(self) -> None:
        if self.doc is None:
            return
        scope, ok = QInputDialog.getItem(
            self,
            "OCR 범위 선택",
            "텍스트를 인식할 페이지 범위:",
            [f"현재 페이지 ({self.current_page + 1}p)", f"전체 페이지 (1-{self.doc.page_count}p)"],
            0,
            False,
        )
        if not ok:
            return
        indices = [self.current_page] if scope.startswith("현재") else None
        tmp_pdf = self._export_temp_pdf()

        def task(cb):
            res = ocr_pdf_pages(tmp_pdf, page_indices=indices, dpi=200, progress_cb=cb)
            return format_ocr_text(res)

        self._run_background(
            "OCR 텍스트 인식 중... (최초 실행 시 모델 로드에 수 초 소요)",
            task,
            lambda text: OcrResultDialog(text, self).exec(),
        )

    def _run_ocr_searchable_pdf(self) -> None:
        if self.doc is None:
            return
        stem = self.doc.file_path.stem if self.doc.file_path else "document"
        out_path, _ = QFileDialog.getSaveFileName(
            self, "검색 가능한 PDF 저장", f"{stem}_ocr.pdf", "PDF 파일 (*.pdf)"
        )
        if not out_path:
            return
        tmp_pdf = self._export_temp_pdf()

        def task(cb):
            return make_searchable_pdf(tmp_pdf, out_path, dpi=200, progress_cb=cb)

        def done(saved: Path) -> None:
            QMessageBox.information(
                self, "OCR PDF 저장 완료", f"검색 가능한 PDF를 생성했습니다:\n{saved}"
            )
            self.open_pdf(saved)

        self._run_background("OCR 수행 및 검색 가능한 PDF 생성 중...", task, done)

    def _watermark_dialog(self) -> None:
        if self.doc is None:
            return
        dlg = WatermarkDialog(self.doc.page_count, self)
        if dlg.exec() != WatermarkDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        try:
            indices = parse_page_ranges(str(vals["range_expr"]), self.doc.page_count)
            self.doc.add_watermark(
                str(vals["text"]),
                fontsize=float(vals["fontsize"]),
                angle=float(vals["angle"]),
                opacity=float(vals["opacity"]),
                color=vals["color"],  # type: ignore[arg-type]
                page_indices=indices,
            )
            self._rebuild_thumbnails()
            self._render_current_page()
            self._update_ui_state()
            self.status_label.setText(f"{len(indices)}개 페이지에 워터마크를 추가했습니다.")
        except Exception as exc:
            QMessageBox.warning(self, "워터마크 오류", str(exc))

    def _security_dialog(self) -> None:
        if self.doc is None:
            return
        dlg = SecurityDialog(self.doc.is_encrypted, self)
        if dlg.exec() != SecurityDialog.DialogCode.Accepted:
            return
        remove_enc, user_pw, owner_pw = dlg.values()
        if not remove_enc and not user_pw and not owner_pw:
            QMessageBox.warning(self, "알림", "비밀번호를 입력해 주세요.")
            return
        default_name = self.doc.file_path.name if self.doc.file_path else "secured.pdf"
        out_path, _ = QFileDialog.getSaveFileName(
            self, "보안 설정 적용하여 저장", default_name, "PDF 파일 (*.pdf)"
        )
        if not out_path:
            return
        try:
            saved = self.doc.save(
                out_path,
                user_password=user_pw or None,
                owner_password=owner_pw or None,
                remove_encryption=remove_enc,
            )
            msg = "암호화를 해제하여 저장했습니다." if remove_enc else "AES-256 비밀번호를 설정하여 저장했습니다."
            QMessageBox.information(self, "보안 저장 완료", f"{msg}\n{saved}")
            self._update_ui_state()
        except Exception as exc:
            QMessageBox.critical(self, "보안 저장 실패", str(exc))

    # ------------------------------------------------------------------
    # 드래그 앤 드롭 PDF 열기 / 종료 확인
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".pdf"):
                    event.acceptProposedAction()
                    return

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            local = Path(url.toLocalFile())
            if local.suffix.lower() == ".pdf" and local.exists():
                self.open_pdf(local)
                return

    def closeEvent(self, event) -> None:
        if self.doc is not None and self.doc.modified:
            reply = QMessageBox.question(
                self,
                "저장되지 않은 변경사항",
                "변경사항이 저장되지 않았습니다. 저장 후 종료할까요?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
            )
            if reply == QMessageBox.StandardButton.Save:
                self._save_pdf()
                event.accept()
            elif reply == QMessageBox.StandardButton.Discard:
                event.accept()
            else:
                event.ignore()
                return
        if self.doc is not None:
            self.doc.close()
        event.accept()


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    args = argv if argv is not None else sys.argv[1:]
    app = QApplication(sys.argv)
    app.setApplicationName("PDF Studio")
    initial = Path(args[0]) if args else None
    window = PdfEditorWindow(initial_file=initial)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
