"""PDF 편집기용 대화상자 모음 (서명 패드, 텍스트 편집, 스냅샷 미리보기, 워터마크, 암호화, 병합/분할, OCR)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSlider,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


def qcolor_to_rgb_float(color: QColor) -> tuple[float, float, float]:
    return (color.redF(), color.greenF(), color.blueF())


# ----------------------------------------------------------------------
# 1. 텍스트 추가 / 기존 텍스트 수정 대화상자
# ----------------------------------------------------------------------
class TextEditDialog(QDialog):
    def __init__(
        self,
        title: str = "텍스트 입력",
        initial_text: str = "",
        initial_size: float = 12.0,
        show_bg_color: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(420, 260)

        self._text_color = QColor(0, 0, 0)
        self._bg_color = QColor(255, 255, 255)

        layout = QVBoxLayout(self)

        self.text_edit = QTextEdit()
        self.text_edit.setPlainText(initial_text)
        self.text_edit.setPlaceholderText("여기에 텍스트를 입력하세요...")
        layout.addWidget(self.text_edit)

        opts = QHBoxLayout()
        opts.addWidget(QLabel("글자 크기:"))
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setRange(6.0, 96.0)
        self.size_spin.setValue(max(6.0, min(96.0, initial_size)))
        self.size_spin.setSingleStep(1.0)
        opts.addWidget(self.size_spin)

        self.color_btn = QPushButton("글자 색")
        self.color_btn.clicked.connect(self._pick_text_color)
        self._update_color_btn(self.color_btn, self._text_color)
        opts.addWidget(self.color_btn)

        self.bg_btn: QPushButton | None = None
        if show_bg_color:
            self.bg_btn = QPushButton("배경 가림 색")
            self.bg_btn.clicked.connect(self._pick_bg_color)
            self._update_color_btn(self.bg_btn, self._bg_color)
            opts.addWidget(self.bg_btn)

        opts.addStretch()
        layout.addLayout(opts)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _update_color_btn(btn: QPushButton, color: QColor) -> None:
        fg = "#ffffff" if color.lightness() < 128 else "#111111"
        btn.setStyleSheet(
            f"background-color: {color.name()}; color: {fg}; padding: 4px 10px; border-radius: 4px;"
        )

    def _pick_text_color(self) -> None:
        c = QColorDialog.getColor(self._text_color, self, "글자 색상 선택")
        if c.isValid():
            self._text_color = c
            self._update_color_btn(self.color_btn, c)

    def _pick_bg_color(self) -> None:
        c = QColorDialog.getColor(self._bg_color, self, "기존 텍스트 가림 배경색 선택")
        if c.isValid() and self.bg_btn is not None:
            self._bg_color = c
            self._update_color_btn(self.bg_btn, c)

    def values(self) -> tuple[str, float, tuple[float, float, float], tuple[float, float, float]]:
        return (
            self.text_edit.toPlainText(),
            float(self.size_spin.value()),
            qcolor_to_rgb_float(self._text_color),
            qcolor_to_rgb_float(self._bg_color),
        )


# ----------------------------------------------------------------------
# 2. 전자 서명 패드 (마우스 그리기 + 서명 이미지 불러오기)
# ----------------------------------------------------------------------
class _DrawArea(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(460, 180)
        self.pen_color = QColor(15, 23, 42)
        self.pen_width = 3.0
        self._strokes: list[tuple[QColor, float, list[QPointF]]] = []
        self._current: list[QPointF] = []
        self.setCursor(Qt.CursorShape.CrossCursor)

    def clear(self) -> None:
        self._strokes.clear()
        self._current.clear()
        self.update()

    def is_empty(self) -> bool:
        return not self._strokes

    def to_transparent_png(self) -> bytes:
        img = QImage(self.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for color, width, pts in self._strokes:
            if len(pts) < 2:
                continue
            painter.setPen(
                QPen(
                    color,
                    width,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            path = QPainterPath(pts[0])
            for p in pts[1:]:
                path.lineTo(p)
            painter.drawPath(path)
        painter.end()

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(255, 255, 255))
        painter.setPen(QPen(QColor(203, 213, 225), 1.0, Qt.PenStyle.DashLine))
        painter.drawRect(self.rect().adjusted(1, 1, -2, -2))

        for color, width, pts in self._strokes:
            if len(pts) < 2:
                continue
            painter.setPen(
                QPen(
                    color,
                    width,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            path = QPainterPath(pts[0])
            for p in pts[1:]:
                path.lineTo(p)
            painter.drawPath(path)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._current = [event.position()]
            self._strokes.append((QColor(self.pen_color), self.pen_width, self._current))
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton and self._current:
            self._current.append(event.position())
            self.update()


class SignaturePadDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("전자 서명 만들기")
        self._loaded_bytes: bytes | None = None

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("아래 영역에 마우스로 서명을 그리거나, 서명 이미지를 불러오세요."))

        self.pad = _DrawArea()
        layout.addWidget(self.pad)

        ctrl = QHBoxLayout()
        color_btn = QPushButton("펜 색상")
        color_btn.clicked.connect(self._pick_color)
        ctrl.addWidget(color_btn)

        ctrl.addWidget(QLabel("굵기:"))
        width_spin = QDoubleSpinBox()
        width_spin.setRange(1.0, 10.0)
        width_spin.setValue(3.0)
        width_spin.valueChanged.connect(lambda v: setattr(self.pad, "pen_width", float(v)))
        ctrl.addWidget(width_spin)

        clear_btn = QPushButton("지우기")
        clear_btn.clicked.connect(self.pad.clear)
        ctrl.addWidget(clear_btn)

        load_btn = QPushButton("이미지 파일 불러오기...")
        load_btn.clicked.connect(self._load_image)
        ctrl.addWidget(load_btn)
        ctrl.addStretch()
        layout.addLayout(ctrl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(self.pad.pen_color, self, "서명 색상")
        if c.isValid():
            self.pad.pen_color = c

    def _load_image(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "서명 이미지 선택", "", "이미지 파일 (*.png *.jpg *.jpeg *.bmp)"
        )
        if file_path:
            self._loaded_bytes = Path(file_path).read_bytes()
            self.accept()

    def _on_accept(self) -> None:
        if self._loaded_bytes is None and self.pad.is_empty():
            QMessageBox.warning(self, "알림", "서명을 그리거나 이미지 파일을 불러와 주세요.")
            return
        self.accept()

    def signature_png_bytes(self) -> bytes:
        if self._loaded_bytes is not None:
            return self._loaded_bytes
        return self.pad.to_transparent_png()


# ----------------------------------------------------------------------
# 3. 영역 스크린샷(스냅샷) 결과 미리보기 대화상자
# ----------------------------------------------------------------------
class SnapshotPreviewDialog(QDialog):
    def __init__(self, png_bytes: bytes, dpi: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"영역 스크린샷 완료 ({dpi} DPI)")
        self._png_bytes = png_bytes
        self._image = QImage.fromData(png_bytes, "PNG")

        layout = QVBoxLayout(self)
        info = QLabel(
            f"선택한 영역({self._image.width()} × {self._image.height()} px)이 클립보드에 복사되었습니다."
        )
        info.setStyleSheet("font-weight: bold; color: #0369a1;")
        layout.addWidget(info)

        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix = QPixmap.fromImage(self._image)
        if pix.width() > 640 or pix.height() > 420:
            pix = pix.scaled(
                640,
                420,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        preview.setPixmap(pix)
        preview.setStyleSheet("border: 1px solid #cbd5e1; background: #f8fafc; padding: 6px;")
        layout.addWidget(preview)

        btns = QHBoxLayout()
        copy_btn = QPushButton("클립보드 다시 복사")
        copy_btn.clicked.connect(self._copy_again)
        save_btn = QPushButton("PNG 파일로 저장...")
        save_btn.clicked.connect(self._save_png)
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(copy_btn)
        btns.addWidget(save_btn)
        btns.addStretch()
        btns.addWidget(close_btn)
        layout.addLayout(btns)

    def _copy_again(self) -> None:
        QApplication.clipboard().setImage(self._image)
        QMessageBox.information(self, "복사 완료", "이미지를 클립보드에 복사했습니다.")

    def _save_png(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self, "스크린샷 저장", "snapshot.png", "PNG 이미지 (*.png)"
        )
        if file_path:
            Path(file_path).write_bytes(self._png_bytes)
            QMessageBox.information(self, "저장 완료", f"저장했습니다:\n{file_path}")


# ----------------------------------------------------------------------
# 4. 워터마크 설정 대화상자
# ----------------------------------------------------------------------
class WatermarkDialog(QDialog):
    def __init__(self, total_pages: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("워터마크 추가")
        self._color = QColor(140, 140, 140)

        form = QFormLayout(self)
        self.text_input = QLineEdit("CONFIDENTIAL")
        form.addRow("워터마크 문구:", self.text_input)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(12, 160)
        self.size_spin.setValue(48)
        form.addRow("글자 크기:", self.size_spin)

        self.angle_spin = QSpinBox()
        self.angle_spin.setRange(-180, 180)
        self.angle_spin.setValue(45)
        form.addRow("회전 각도(°):", self.angle_spin)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(5, 100)
        self.opacity_slider.setValue(25)
        form.addRow("투명도(%):", self.opacity_slider)

        self.color_btn = QPushButton("색상 선택")
        self.color_btn.clicked.connect(self._pick_color)
        form.addRow("색상:", self.color_btn)

        self.range_input = QLineEdit(f"1-{total_pages}")
        self.range_input.setPlaceholderText(f"예: 1-{total_pages} 또는 1, 3-5")
        form.addRow("적용 페이지:", self.range_input)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(self._color, self, "워터마크 색상")
        if c.isValid():
            self._color = c

    def values(self) -> dict[str, object]:
        return {
            "text": self.text_input.text().strip(),
            "fontsize": float(self.size_spin.value()),
            "angle": float(self.angle_spin.value()),
            "opacity": self.opacity_slider.value() / 100.0,
            "color": qcolor_to_rgb_float(self._color),
            "range_expr": self.range_input.text().strip(),
        }


# ----------------------------------------------------------------------
# 5. 비밀번호 설정 / 해제 대화상자
# ----------------------------------------------------------------------
class SecurityDialog(QDialog):
    def __init__(self, is_encrypted: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("PDF 보안 (비밀번호 설정/해제)")
        layout = QVBoxLayout(self)

        self.radio_set = QRadioButton("비밀번호 설정 (AES-256 암호화)")
        self.radio_remove = QRadioButton("비밀번호 해제 (암호화 제거)")
        if is_encrypted:
            self.radio_remove.setChecked(True)
        else:
            self.radio_set.setChecked(True)
        layout.addWidget(self.radio_set)
        layout.addWidget(self.radio_remove)

        form = QFormLayout()
        self.user_pw = QLineEdit()
        self.user_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.user_pw.setPlaceholderText("문서 열기 비밀번호")
        self.owner_pw = QLineEdit()
        self.owner_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.owner_pw.setPlaceholderText("권한 비밀번호 (비워두면 열기 비밀번호와 동일)")
        form.addRow("열기 비밀번호:", self.user_pw)
        form.addRow("권한 비밀번호:", self.owner_pw)
        layout.addLayout(form)

        self.radio_remove.toggled.connect(self._toggle_inputs)
        self._toggle_inputs(self.radio_remove.isChecked())

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _toggle_inputs(self, remove: bool) -> None:
        self.user_pw.setEnabled(not remove)
        self.owner_pw.setEnabled(not remove)

    def values(self) -> tuple[bool, str, str]:
        return (self.radio_remove.isChecked(), self.user_pw.text(), self.owner_pw.text())


# ----------------------------------------------------------------------
# 6. PDF 합치기(병합) 대화상자
# ----------------------------------------------------------------------
class MergeDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("여러 PDF 합치기")
        self.resize(500, 340)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("합칠 PDF 파일을 추가하고 순서를 조정하세요."))

        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget)

        row = QHBoxLayout()
        add_btn = QPushButton("파일 추가...")
        add_btn.clicked.connect(self._add_files)
        up_btn = QPushButton("위로")
        up_btn.clicked.connect(lambda: self._move(-1))
        down_btn = QPushButton("아래로")
        down_btn.clicked.connect(lambda: self._move(1))
        del_btn = QPushButton("제거")
        del_btn.clicked.connect(self._remove_selected)
        for b in (add_btn, up_btn, down_btn, del_btn):
            row.addWidget(b)
        row.addStretch()
        layout.addLayout(row)

        self.append_current_cb = QCheckBox("현재 열린 문서 끝에 바로 이어 붙이기 (체크 해제 시 새 파일로 저장)")
        layout.addWidget(self.append_current_cb)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "병합할 PDF 선택", "", "PDF 파일 (*.pdf)"
        )
        for f in files:
            self.list_widget.addItem(f)

    def _move(self, delta: int) -> None:
        row = self.list_widget.currentRow()
        if row < 0:
            return
        new_row = row + delta
        if 0 <= new_row < self.list_widget.count():
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(new_row, item)
            self.list_widget.setCurrentRow(new_row)

    def _remove_selected(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)

    def selected_files(self) -> list[Path]:
        return [Path(self.list_widget.item(i).text()) for i in range(self.list_widget.count())]


# ----------------------------------------------------------------------
# 7. PDF 분할 / 페이지 추출 대화상자
# ----------------------------------------------------------------------
class SplitExtractDialog(QDialog):
    def __init__(self, total_pages: int, current_page: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("PDF 분할 / 페이지 추출")
        layout = QVBoxLayout(self)

        self.radio_extract = QRadioButton("지정한 페이지만 새 PDF로 추출")
        self.radio_split_all = QRadioButton("모든 페이지를 개별 PDF 파일로 분할 저장")
        self.radio_extract.setChecked(True)
        layout.addWidget(self.radio_extract)
        layout.addWidget(self.radio_split_all)

        form = QFormLayout()
        self.range_input = QLineEdit(str(current_page + 1))
        self.range_input.setPlaceholderText(f"예: 1-3, 5 (전체 1-{total_pages})")
        form.addRow("추출 페이지 범위:", self.range_input)
        layout.addLayout(form)

        self.radio_split_all.toggled.connect(lambda checked: self.range_input.setEnabled(not checked))

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[bool, str]:
        return (self.radio_split_all.isChecked(), self.range_input.text().strip())


# ----------------------------------------------------------------------
# 8. OCR 결과 보기 / 저장 대화상자
# ----------------------------------------------------------------------
class OcrResultDialog(QDialog):
    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("OCR 텍스트 추출 결과")
        self.resize(620, 480)

        layout = QVBoxLayout(self)
        self.editor = QTextEdit()
        self.editor.setPlainText(text)
        layout.addWidget(self.editor)

        row = QHBoxLayout()
        copy_btn = QPushButton("전체 복사")
        copy_btn.clicked.connect(self._copy_all)
        save_btn = QPushButton("TXT 파일로 저장...")
        save_btn.clicked.connect(self._save_txt)
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.accept)
        row.addWidget(copy_btn)
        row.addWidget(save_btn)
        row.addStretch()
        row.addWidget(close_btn)
        layout.addLayout(row)

    def _copy_all(self) -> None:
        QApplication.clipboard().setText(self.editor.toPlainText())
        QMessageBox.information(self, "복사 완료", "추출된 텍스트를 클립보드에 복사했습니다.")

    def _save_txt(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self, "텍스트 저장", "ocr_result.txt", "텍스트 파일 (*.txt)"
        )
        if file_path:
            Path(file_path).write_text(self.editor.toPlainText(), encoding="utf-8")
            QMessageBox.information(self, "저장 완료", f"저장했습니다:\n{file_path}")


# ----------------------------------------------------------------------
# 9. 내장 글꼴 일괄 / 부분 변환 대화상자 (옛한글 · 중세국어 복구)
# ----------------------------------------------------------------------
class FontConvertDialog(QDialog):
    def __init__(
        self,
        fonts: list[dict[str, object]],
        total_pages: int,
        current_page: int,
        *,
        has_region: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("내장 글꼴 변환 (옛한글 · 중세국어 복구)")
        self.resize(520, 320)
        self._all_fonts = fonts

        layout = QVBoxLayout(self)
        info = QLabel(
            "웹 문서·Gemini PDF 등에서 중세국어(아래아 ㆍ 등)가 깨질 때,\n"
            "PC에 설치된 옛한글 지원 글꼴로 일괄 또는 부분 변환해 읽을 수 있게 합니다."
        )
        info.setStyleSheet("color: #334155;")
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QFormLayout()
        self.cb_old_only = QCheckBox("옛한글(중세국어) 지원 글꼴만 보기")
        self.cb_old_only.setChecked(any(bool(f.get("old_hangul")) for f in fonts))
        self.cb_old_only.toggled.connect(self._reload_font_combo)
        form.addRow("필터:", self.cb_old_only)

        self.font_combo = QComboBox()
        form.addRow("대상 내장 글꼴:", self.font_combo)

        self.radio_cur = QRadioButton(f"현재 페이지 ({current_page + 1}쪽) 일괄 변환")
        self.radio_all = QRadioButton(f"전체 페이지 (1 ~ {total_pages}쪽) 일괄 변환")
        self.radio_region = QRadioButton("현재 페이지에서 선택한 영역만 부분 변환")
        if has_region:
            self.radio_region.setChecked(True)
        else:
            self.radio_cur.setChecked(True)

        scope_box = QVBoxLayout()
        scope_box.addWidget(self.radio_cur)
        scope_box.addWidget(self.radio_all)
        scope_box.addWidget(self.radio_region)
        form.addRow("변환 범위:", scope_box)

        self.cb_only_old_text = QCheckBox("옛한글·깨진 문자 포함 줄만 선택 변환 (서식 변화 최소화)")
        self.cb_only_old_text.setChecked(False)
        form.addRow("세부 옵션:", self.cb_only_old_text)
        layout.addLayout(form)

        self._reload_font_combo()

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("글꼴 변환 실행")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _reload_font_combo(self) -> None:
        self.font_combo.clear()
        only_old = self.cb_old_only.isChecked()
        for f in self._all_fonts:
            if only_old and not f.get("old_hangul"):
                continue
            tag = "[옛한글 지원] " if f.get("old_hangul") else ""
            self.font_combo.addItem(f"{tag}{f['name']} ({f['filename']})", str(f["path"]))
        if self.font_combo.count() == 0:
            for f in self._all_fonts:
                self.font_combo.addItem(f"{f['name']} ({f['filename']})", str(f["path"]))

    def values(self) -> dict[str, object]:
        if self.radio_all.isChecked():
            scope = "all"
        elif self.radio_region.isChecked():
            scope = "region"
        else:
            scope = "current"
        return {
            "font_path": str(self.font_combo.currentData() or ""),
            "scope": scope,
            "only_old_hangul": self.cb_only_old_text.isChecked(),
        }
