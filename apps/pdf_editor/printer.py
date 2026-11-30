"""PySide6 QPrinter 기반 PDF 인쇄 및 실시간 인쇄 미리보기 대화상자 모듈."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QImage, QPageLayout, QPainter, QPen, QPixmap
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from apps.pdf_editor.engine import PdfDocument, format_page_ranges, parse_page_ranges
from apps.pdf_editor.win_printer import (
    compute_draw_rect,
    is_windows_print_supported,
    open_printer_properties_dialog,
    print_document_via_win32_gdi,
    summarize_devmode,
)

_KEY_PINNED_PRINTER = "print/pinned_printer"


def _default_settings_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home())
    return base / "PDFStudio" / "settings.ini"


def load_pinned_printer(settings_path: Path | None = None) -> str:
    """사용자가 고정해 둔 프린터 이름을 불러옵니다."""
    path = settings_path or _default_settings_path()
    if not path.exists():
        return ""
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    return str(settings.value(_KEY_PINNED_PRINTER, "") or "").strip()


def save_pinned_printer(printer_name: str, settings_path: Path | None = None) -> None:
    """고정할 프린터 이름을 저장하거나(빈 문자열이면 해제) 반영합니다."""
    path = settings_path or _default_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    name = printer_name.strip()
    if name:
        settings.setValue(_KEY_PINNED_PRINTER, name)
    else:
        settings.remove(_KEY_PINNED_PRINTER)
    settings.sync()


def resolve_print_pages(printer: QPrinter, total_pages: int, current_page: int) -> list[int]:
    """QPrinter의 인쇄 범위(전체/현재 페이지/범위)를 0-기반 페이지 목록으로 변환합니다."""
    if total_pages <= 0:
        return []
    print_range = printer.printRange()
    if print_range == QPrinter.PrintRange.CurrentPage:
        return [max(0, min(current_page, total_pages - 1))]
    if print_range == QPrinter.PrintRange.PageRange:
        start = max(1, printer.fromPage())
        end = printer.toPage()
        if end <= 0 or end > total_pages:
            end = total_pages
        if start > end:
            start, end = end, start
        return list(range(start - 1, end))
    return list(range(total_pages))


def _apply_grayscale(image: QImage) -> QImage:
    return image.convertToFormat(QImage.Format.Format_Grayscale8)


def _desired_orientation(
    doc: PdfDocument,
    page_idx: int,
    orientation_mode: str,
) -> QPageLayout.Orientation:
    if orientation_mode == "portrait":
        return QPageLayout.Orientation.Portrait
    if orientation_mode == "landscape":
        return QPageLayout.Orientation.Landscape
    # auto: 페이지 가로가 세로보다 길면 가로 방향
    w, h = doc.page_size(page_idx)
    return (
        QPageLayout.Orientation.Landscape
        if w > h
        else QPageLayout.Orientation.Portrait
    )


def render_print_preview_pixmap(
    doc: PdfDocument,
    page_idx: int,
    *,
    orientation_mode: str = "auto",
    fit_to_page: bool = True,
    scale_mode: str | None = None,
    custom_scale_pct: float = 100.0,
    grayscale: bool = False,
    canvas_size: tuple[int, int] = (460, 560),
) -> QPixmap:
    """현재 인쇄 설정(방향·확대/축소 비율·흑백)을 반영한 용지 미리보기 QPixmap을 생성합니다."""
    mode = scale_mode or ("fit" if fit_to_page else "actual")
    orient = _desired_orientation(doc, page_idx, orientation_mode)
    # A4 비율 (210 x 297)
    paper_ratio = (297.0 / 210.0) if orient == QPageLayout.Orientation.Landscape else (210.0 / 297.0)

    max_w, max_h = canvas_size
    if max_w / max_h > paper_ratio:
        sheet_h = max_h - 24
        sheet_w = int(sheet_h * paper_ratio)
    else:
        sheet_w = max_w - 24
        sheet_h = int(sheet_w / paper_ratio)

    result = QPixmap(max_w, max_h)
    result.fill(QColor(226, 232, 240))

    sheet_x = (max_w - sheet_w) // 2
    sheet_y = (max_h - sheet_h) // 2

    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    # 용지 그림자 및 흰색 용지
    painter.fillRect(sheet_x + 4, sheet_y + 4, sheet_w, sheet_h, QColor(148, 163, 184, 140))
    painter.fillRect(sheet_x, sheet_y, sheet_w, sheet_h, QColor(255, 255, 255))
    painter.setPen(QPen(QColor(148, 163, 184), 1))
    painter.drawRect(sheet_x, sheet_y, sheet_w, sheet_h)

    # 여백(약 4%) 안쪽에 PDF 페이지 렌더링
    margin = max(6, int(min(sheet_w, sheet_h) * 0.035))
    content_rect = QRectF(
        sheet_x + margin,
        sheet_y + margin,
        sheet_w - margin * 2,
        sheet_h - margin * 2,
    )

    page_w_pt, page_h_pt = doc.page_size(page_idx)
    png_bytes = doc.render_page_png(page_idx, zoom=1.2)
    img = QImage.fromData(png_bytes, "PNG")
    if grayscale and not img.isNull():
        img = _apply_grayscale(img)

    if not img.isNull():
        if mode == "fit":
            scale = min(
                content_rect.width() / max(img.width(), 1),
                content_rect.height() / max(img.height(), 1),
            )
            draw_w = img.width() * scale
            draw_h = img.height() * scale
        else:
            # 실제 크기(100%) 또는 사용자 지정 확대/축소 비율(%)
            ratio = 1.0 if mode == "actual" else max(0.1, min(5.0, custom_scale_pct / 100.0))
            paper_w_pt = 842.0 if orient == QPageLayout.Orientation.Landscape else 595.0
            paper_h_pt = 595.0 if orient == QPageLayout.Orientation.Landscape else 842.0
            draw_w = sheet_w * (page_w_pt / paper_w_pt) * ratio
            draw_h = sheet_h * (page_h_pt / paper_h_pt) * ratio

        draw_x = sheet_x + (sheet_w - draw_w) / 2.0
        draw_y = sheet_y + (sheet_h - draw_h) / 2.0
        painter.setClipRect(sheet_x, sheet_y, sheet_w, sheet_h)
        painter.drawImage(QRectF(draw_x, draw_y, draw_w, draw_h), img)

    painter.end()
    return result


def print_document_to_printer(
    doc: PdfDocument,
    printer: QPrinter,
    page_indices: Sequence[int],
    *,
    dpi: int | None = None,
    orientation_mode: str = "auto",
    fit_to_page: bool = True,
    scale_mode: str | None = None,
    custom_scale_pct: float = 100.0,
    grayscale: bool = False,
    progress_cb: Callable[[int, int], None] | None = None,
) -> int:
    """지정한 PDF 페이지들을 QPrinter로 고해상도 렌더링하여 인쇄합니다."""
    indices = list(page_indices)
    if not indices:
        return 0

    mode = scale_mode or ("fit" if fit_to_page else "actual")
    render_dpi = dpi if dpi is not None else max(150, min(printer.resolution(), 300))
    zoom = render_dpi / 72.0

    # 첫 페이지 방향 설정
    first_orient = _desired_orientation(doc, indices[0], orientation_mode)
    printer.setPageOrientation(first_orient)
    if grayscale:
        printer.setColorMode(QPrinter.ColorMode.GrayScale)
    else:
        printer.setColorMode(QPrinter.ColorMode.Color)

    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("프린터 출력 장치를 시작할 수 없습니다.")

    printed = 0
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        total = len(indices)
        for i, page_idx in enumerate(indices):
            if i > 0:
                orient = _desired_orientation(doc, page_idx, orientation_mode)
                printer.setPageOrientation(orient)
                if not printer.newPage():
                    raise RuntimeError("다음 인쇄 페이지를 생성하지 못했습니다.")

            png_bytes = doc.render_page_png(page_idx, zoom=zoom)
            image = QImage.fromData(png_bytes, "PNG")
            if image.isNull():
                raise RuntimeError(f"{page_idx + 1}페이지 이미지를 생성하지 못했습니다.")
            if grayscale:
                image = _apply_grayscale(image)

            target_rect = QRectF(printer.pageRect(QPrinter.Unit.DevicePixel))
            page_w_pt, page_h_pt = doc.page_size(page_idx)
            res = float(printer.resolution())
            rel_x, rel_y, draw_w, draw_h = compute_draw_rect(
                page_w_pt,
                page_h_pt,
                float(image.width()),
                float(image.height()),
                target_rect.width(),
                target_rect.height(),
                res,
                res,
                scale_mode=mode,
                custom_scale_pct=custom_scale_pct,
            )

            painter.drawImage(
                QRectF(target_rect.x() + rel_x, target_rect.y() + rel_y, draw_w, draw_h),
                image,
            )
            printed += 1
            if progress_cb is not None:
                progress_cb(i + 1, total)
    finally:
        painter.end()

    return printed


class AcrobatPrintDialog(QDialog):
    """실시간 용지 미리보기를 포함한 아크로벳 스타일 PDF 인쇄 대화상자."""

    def __init__(
        self,
        doc: PdfDocument,
        current_page: int = 0,
        parent: QWidget | None = None,
        selected_pages: Sequence[int] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("PDF 인쇄 및 미리보기")
        self.resize(900, 650)

        self._doc = doc
        self._current_page = max(0, min(current_page, max(0, doc.page_count - 1)))
        self._initial_selected = sorted(
            {int(i) for i in (selected_pages or []) if 0 <= int(i) < doc.page_count}
        )
        self._preview_pages: list[int] = list(range(doc.page_count))
        self._preview_cursor: int = self._current_page
        self._custom_devmode: bytes | None = None
        self.printed_pages: int = 0

        root = QHBoxLayout(self)
        root.setSpacing(14)

        # ---------------- 좌측 설정 패널 ----------------
        left_widget = QWidget()
        left_widget.setFixedWidth(365)
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        form = QFormLayout()
        form.setSpacing(10)

        # 프린터 선택 + 특정 프린터 고정 옵션
        printer_box = QVBoxLayout()
        printer_box.setSpacing(4)
        self.printer_combo = QComboBox()
        printers = QPrinterInfo.availablePrinterNames()
        default_name = QPrinterInfo.defaultPrinterName()
        pinned_name = load_pinned_printer()

        if printers:
            self.printer_combo.addItems(printers)
            if pinned_name and pinned_name in printers:
                self.printer_combo.setCurrentText(pinned_name)
            elif default_name in printers:
                self.printer_combo.setCurrentText(default_name)
        else:
            self.printer_combo.addItem("(설치된 프린터 없음)")

        self.pin_printer_cb = QCheckBox("선택한 프린터로 고정")
        self.pin_printer_cb.setChecked(bool(pinned_name and pinned_name in printers))
        self.pin_printer_cb.toggled.connect(self._on_pin_printer_changed)
        self.printer_combo.currentTextChanged.connect(self._on_printer_changed)

        props_row = QHBoxLayout()
        self.driver_props_btn = QPushButton("프린터 기본 설정 (스테이플러 등)...")
        self.driver_props_btn.setEnabled(bool(printers) and is_windows_print_supported())
        self.driver_props_btn.clicked.connect(self._open_driver_properties)
        self.driver_reset_btn = QPushButton("초기화")
        self.driver_reset_btn.setFixedWidth(56)
        self.driver_reset_btn.setEnabled(False)
        self.driver_reset_btn.clicked.connect(self._reset_driver_properties)
        props_row.addWidget(self.driver_props_btn, 1)
        props_row.addWidget(self.driver_reset_btn)

        self.driver_status_lbl = QLabel("")
        self.driver_status_lbl.setStyleSheet("color: #0369a1; font-size: 11px;")
        self.driver_status_lbl.setWordWrap(True)
        self.driver_status_lbl.hide()

        printer_box.addWidget(self.printer_combo)
        printer_box.addWidget(self.pin_printer_cb)
        printer_box.addLayout(props_row)
        printer_box.addWidget(self.driver_status_lbl)
        form.addRow("프린터:", printer_box)

        # 인쇄 매수 & 한 부씩 인쇄
        copies_row = QHBoxLayout()
        self.copies_spin = QSpinBox()
        self.copies_spin.setRange(1, 999)
        self.copies_spin.setValue(1)
        self.collate_cb = QCheckBox("한 부씩 인쇄")
        self.collate_cb.setChecked(True)
        copies_row.addWidget(self.copies_spin)
        copies_row.addWidget(self.collate_cb)
        form.addRow("인쇄 매수:", copies_row)

        # 페이지 범위
        range_box = QVBoxLayout()
        self.radio_all = QRadioButton(f"모든 페이지 (1-{doc.page_count})")
        self.radio_current = QRadioButton(f"현재 페이지 ({self._current_page + 1})")
        self.radio_custom = QRadioButton("페이지 지정:")

        default_range = (
            format_page_ranges(self._initial_selected)
            if len(self._initial_selected) > 1
            else f"1-{doc.page_count}"
        )
        self.range_input = QLineEdit(default_range)
        self.range_input.setPlaceholderText(f"예: 1-3, 5 (전체 1-{doc.page_count})")

        if len(self._initial_selected) > 1:
            self.radio_custom.setChecked(True)
            self.range_input.setEnabled(True)
        else:
            self.radio_all.setChecked(True)
            self.range_input.setEnabled(False)

        for rb in (self.radio_all, self.radio_current, self.radio_custom):
            range_box.addWidget(rb)
            rb.toggled.connect(self._on_range_changed)
        range_box.addWidget(self.range_input)
        self.range_input.textChanged.connect(self._on_range_changed)
        form.addRow("인쇄 범위:", range_box)

        # 인쇄 방향
        self.orient_combo = QComboBox()
        self.orient_combo.addItem("자동 (페이지에 맞춤)", "auto")
        self.orient_combo.addItem("세로", "portrait")
        self.orient_combo.addItem("가로", "landscape")
        self.orient_combo.currentIndexChanged.connect(self._update_preview)
        form.addRow("인쇄 방향:", self.orient_combo)

        # 크기 조정 (용지 맞춤 / 실제 크기 / 확대·축소 비율 %)
        scale_box = QVBoxLayout()
        scale_box.setSpacing(4)
        self.scale_combo = QComboBox()
        self.scale_combo.addItem("용지에 맞춤 (Fit)", "fit")
        self.scale_combo.addItem("실제 크기 (100%)", "actual")
        self.scale_combo.addItem("확대/축소 비율 지정 (%)", "custom")
        self.scale_combo.currentIndexChanged.connect(self._on_scale_mode_changed)

        custom_scale_row = QHBoxLayout()
        custom_scale_row.addWidget(QLabel("배율:"))
        self.scale_pct_spin = QSpinBox()
        self.scale_pct_spin.setRange(25, 400)
        self.scale_pct_spin.setSingleStep(5)
        self.scale_pct_spin.setValue(100)
        self.scale_pct_spin.setSuffix("%")
        self.scale_pct_spin.setEnabled(False)
        self.scale_pct_spin.valueChanged.connect(self._update_preview)
        custom_scale_row.addWidget(self.scale_pct_spin)
        for preset in (70, 85, 100, 125, 150):
            pbtn = QPushButton(f"{preset}%")
            pbtn.setFixedWidth(40)
            pbtn.clicked.connect(lambda checked=False, val=preset: self._apply_scale_preset(val))
            custom_scale_row.addWidget(pbtn)

        scale_box.addWidget(self.scale_combo)
        scale_box.addLayout(custom_scale_row)
        form.addRow("크기 조정:", scale_box)

        # 컬러 모드
        self.color_combo = QComboBox()
        self.color_combo.addItem("컬러", False)
        self.color_combo.addItem("흑백 (회색조)", True)
        self.color_combo.currentIndexChanged.connect(self._update_preview)
        form.addRow("컬러 모드:", self.color_combo)

        # 양면 인쇄
        self.duplex_combo = QComboBox()
        self.duplex_combo.addItem("단면 인쇄", QPrinter.DuplexMode.DuplexNone)
        self.duplex_combo.addItem("양면 인쇄 (긴 쪽 넘김)", QPrinter.DuplexMode.DuplexLongSide)
        self.duplex_combo.addItem("양면 인쇄 (짧은 쪽 넘김)", QPrinter.DuplexMode.DuplexShortSide)
        form.addRow("양면 인쇄:", self.duplex_combo)

        left_layout.addLayout(form)
        left_layout.addStretch()

        self.summary_label = QLabel()
        self.summary_label.setStyleSheet("color: #475569; font-size: 12px;")
        left_layout.addWidget(self.summary_label)

        btn_row = QHBoxLayout()
        self.print_btn = QPushButton("인쇄")
        self.print_btn.setDefault(True)
        self.print_btn.setStyleSheet(
            "background: #2563eb; color: #ffffff; font-weight: bold; padding: 8px 22px; border-radius: 5px;"
        )
        self.print_btn.clicked.connect(self._execute_print)

        cancel_btn = QPushButton("취소")
        cancel_btn.setStyleSheet("padding: 8px 18px; border-radius: 5px;")
        cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.print_btn)
        btn_row.addWidget(cancel_btn)
        left_layout.addLayout(btn_row)

        root.addWidget(left_widget)

        # ---------------- 우측 실시간 미리보기 패널 ----------------
        right_frame = QFrame()
        right_frame.setStyleSheet(
            "QFrame { background: #e2e8f0; border: 1px solid #cbd5e1; border-radius: 6px; }"
        )
        right_layout = QVBoxLayout(right_frame)

        nav_row = QHBoxLayout()
        self.prev_btn = QPushButton("◀ 이전")
        self.prev_btn.clicked.connect(lambda: self._step_preview(-1))
        self.preview_info = QLabel("미리보기 1 / 1")
        self.preview_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_info.setStyleSheet("font-weight: bold; border: none;")
        self.next_btn = QPushButton("다음 ▶")
        self.next_btn.clicked.connect(lambda: self._step_preview(1))
        nav_row.addWidget(self.prev_btn)
        nav_row.addWidget(self.preview_info, 1)
        nav_row.addWidget(self.next_btn)
        right_layout.addLayout(nav_row)

        self.preview_label = QLabel()
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setStyleSheet("border: none;")
        right_layout.addWidget(self.preview_label, 1)

        root.addWidget(right_frame, 1)

        self._on_range_changed()

    def _on_pin_printer_changed(self, checked: bool) -> None:
        if checked and QPrinterInfo.availablePrinterNames():
            save_pinned_printer(self.printer_combo.currentText())
        else:
            save_pinned_printer("")

    def _on_printer_changed(self, name: str) -> None:
        self._reset_driver_properties()
        if self.pin_printer_cb.isChecked() and name and name != "(설치된 프린터 없음)":
            save_pinned_printer(name)

    def _on_scale_mode_changed(self) -> None:
        is_custom = self.scale_combo.currentData() == "custom"
        self.scale_pct_spin.setEnabled(is_custom)
        self._update_preview()

    def _apply_scale_preset(self, pct: int) -> None:
        self.scale_combo.setCurrentIndex(2)  # custom
        self.scale_pct_spin.setEnabled(True)
        self.scale_pct_spin.setValue(pct)
        self._update_preview()

    def _open_driver_properties(self) -> None:
        printer_name = self.printer_combo.currentText()
        if not printer_name or printer_name == "(설치된 프린터 없음)":
            return
        try:
            hwnd = int(self.winId())
            updated = open_printer_properties_dialog(
                printer_name, hwnd=hwnd, existing_devmode=self._custom_devmode
            )
            if updated is None:
                return
            self._custom_devmode = updated
            self.driver_reset_btn.setEnabled(True)
            info = summarize_devmode(updated)
            if info.get("valid"):
                # 드라이버 설정 요약 표시 및 미리보기 동기화
                orient = str(info["orientation"])
                self.orient_combo.setCurrentIndex(1 if orient == "portrait" else 2)
                self.color_combo.setCurrentIndex(1 if info["grayscale"] else 0)
                self.copies_spin.setValue(int(info["copies"]))
                extra = int(info["dm_driver_extra"])
                extra_note = " · 스테이플러/상세설정 포함" if extra > 0 else ""
                self.driver_status_lbl.setText(
                    f"✓ 드라이버 기본 설정 적용됨 ({info['duplex']} · {info['copies']}매{extra_note})"
                )
            else:
                self.driver_status_lbl.setText("✓ 드라이버 기본 설정 적용됨")
            self.driver_status_lbl.show()
            self._update_preview()
        except Exception as exc:
            QMessageBox.warning(self, "프린터 기본 설정 오류", str(exc))

    def _reset_driver_properties(self) -> None:
        self._custom_devmode = None
        if hasattr(self, "driver_reset_btn"):
            self.driver_reset_btn.setEnabled(False)
        if hasattr(self, "driver_status_lbl"):
            self.driver_status_lbl.hide()
            self.driver_status_lbl.setText("")

    def _compute_target_pages(self) -> list[int]:
        if self.radio_all.isChecked():
            return list(range(self._doc.page_count))
        if self.radio_current.isChecked():
            return [self._current_page]
        return parse_page_ranges(self.range_input.text(), self._doc.page_count)

    def _on_range_changed(self) -> None:
        self.range_input.setEnabled(self.radio_custom.isChecked())
        try:
            pages = self._compute_target_pages()
            self._preview_pages = pages
            self._preview_cursor = 0
            self.print_btn.setEnabled(bool(pages))
            self.summary_label.setText(f"인쇄 대상: 총 {len(pages)}페이지")
            self._update_preview()
        except ValueError as exc:
            self._preview_pages = []
            self.print_btn.setEnabled(False)
            self.summary_label.setText(f"범위 오류: {exc}")
            self.preview_info.setText("잘못된 페이지 범위")

    def _step_preview(self, delta: int) -> None:
        if not self._preview_pages:
            return
        self._preview_cursor = max(
            0, min(self._preview_cursor + delta, len(self._preview_pages) - 1)
        )
        self._update_preview()

    def _update_preview(self) -> None:
        if not self._preview_pages:
            return
        self._preview_cursor = max(0, min(self._preview_cursor, len(self._preview_pages) - 1))
        page_idx = self._preview_pages[self._preview_cursor]
        scale_mode = str(self.scale_combo.currentData())
        pix = render_print_preview_pixmap(
            self._doc,
            page_idx,
            orientation_mode=str(self.orient_combo.currentData()),
            scale_mode=scale_mode,
            custom_scale_pct=float(self.scale_pct_spin.value()),
            grayscale=bool(self.color_combo.currentData()),
            canvas_size=(480, 560),
        )
        self.preview_label.setPixmap(pix)
        self.preview_info.setText(
            f"미리보기 {self._preview_cursor + 1} / {len(self._preview_pages)}  (문서 {page_idx + 1}페이지)"
        )
        self.prev_btn.setEnabled(self._preview_cursor > 0)
        self.next_btn.setEnabled(self._preview_cursor < len(self._preview_pages) - 1)

    def _execute_print(self) -> None:
        printers = QPrinterInfo.availablePrinterNames()
        if not printers:
            QMessageBox.warning(self, "프린터 없음", "사용 가능한 프린터가 없습니다.")
            return

        try:
            pages = self._compute_target_pages()
        except ValueError as exc:
            QMessageBox.warning(self, "페이지 범위 오류", str(exc))
            return

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPrinterName(self.printer_combo.currentText())
        printer.setCopyCount(int(self.copies_spin.value()))
        printer.setCollateCopies(self.collate_cb.isChecked())
        printer.setDuplex(self.duplex_combo.currentData())
        doc_name = self._doc.file_path.stem if self._doc.file_path else "PDF Studio 문서"
        printer.setDocName(doc_name)

        progress = QProgressDialog("인쇄 데이터를 프린터로 전송하는 중...", "", 0, len(pages), self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.show()
        QApplication.processEvents()

        try:
            def _on_progress(cur: int, tot: int) -> None:
                progress.setMaximum(tot)
                progress.setValue(cur)
                QApplication.processEvents()

            scale_mode = str(self.scale_combo.currentData())
            scale_pct = float(self.scale_pct_spin.value())
            grayscale = bool(self.color_combo.currentData())

            if self._custom_devmode is not None and is_windows_print_supported():
                # 제조사 드라이버 기본 설정(스테이플러·용지함·양면·펀칭 등)을 그대로 유지해 GDI 인쇄
                self.printed_pages = print_document_via_win32_gdi(
                    self._doc,
                    self.printer_combo.currentText(),
                    pages,
                    self._custom_devmode,
                    scale_mode=scale_mode,
                    custom_scale_pct=scale_pct,
                    grayscale=grayscale,
                    doc_name=doc_name,
                    progress_cb=_on_progress,
                )
            else:
                self.printed_pages = print_document_to_printer(
                    self._doc,
                    printer,
                    pages,
                    orientation_mode=str(self.orient_combo.currentData()),
                    scale_mode=scale_mode,
                    custom_scale_pct=scale_pct,
                    grayscale=grayscale,
                    progress_cb=_on_progress,
                )
            progress.close()
            self.accept()
        except Exception as exc:
            progress.close()
            QMessageBox.critical(self, "인쇄 실패", f"인쇄 중 오류가 발생했습니다:\n{exc}")
