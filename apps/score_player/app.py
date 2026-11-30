"""PySide6 기반 악보(PDF/이미지/MIDI/MusicXML) 인식 및 멀티 악기 연주 애플리케이션."""

from __future__ import annotations

import sys
import webbrowser
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QRectF, Qt, QThread, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apps.score_player.icon import ensure_icon
from apps.score_player.instruments import GM_INSTRUMENTS, get_instrument_info
from apps.score_player.omr import DIGITAL_SCORE_EXTENSIONS, IMAGE_EXTENSIONS, recognize_sheet_music
from apps.score_player.online_search import (
    OnlineScoreResult,
    build_external_search_urls,
    load_online_score_result,
    search_online_scores,
)
from apps.score_player.score_model import ScoreData, ScoreTrack, create_sample_score
from apps.score_player.sheet_renderer import render_score_to_sheet_pngs, save_sheet_pngs_to_pdf
from apps.score_player.synth import ScorePlayerEngine, render_score_to_wav
from apps.score_player.transcribe import (
    AUDIO_EXTENSIONS,
    DIFFICULTY_LABELS,
    transcribe_audio_to_score,
)
from shared.runtime import ensure_utf8_console

_TRACK_COLORS = (
    QColor(37, 99, 235),
    QColor(16, 185, 129),
    QColor(217, 119, 6),
    QColor(147, 51, 234),
    QColor(225, 29, 72),
    QColor(14, 165, 233),
)


class _WorkerThread(QThread):
    finished_ok = Signal(object)
    failed = Signal(str)
    status = Signal(str)
    progress = Signal(int, int)

    def __init__(self, fn: Callable, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn(
                lambda msg: self.status.emit(msg),
                lambda cur, tot: self.progress.emit(cur, tot),
            )
            self.finished_ok.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class PianoRollWidget(QWidget):
    """인식된 음표들을 트랙별 색상으로 시각화하고 클릭으로 재생 위치를 이동하는 피아노 롤."""

    seekRequested = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(180)
        self._score: ScoreData | None = None
        self._position_sec: float = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_score(self, score: ScoreData | None) -> None:
        self._score = score
        self._position_sec = 0.0
        self.update()

    def set_position(self, sec: float) -> None:
        self._position_sec = sec
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        painter.fillRect(0, 0, w, h, QColor(15, 23, 42))

        if self._score is None or self._score.total_notes == 0:
            painter.setPen(QColor(148, 163, 184))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "악보(PDF/이미지/MIDI/MusicXML)를 열거나 [샘플 악보]를 불러오세요.",
            )
            return

        total_dur = max(0.5, self._score.total_duration_sec)
        pitches = [n.pitch for tr in self._score.tracks for n in tr.notes]
        min_p = max(0, min(pitches) - 3)
        max_p = min(127, max(pitches) + 3)
        p_span = max(12, max_p - min_p)

        # 가로 음높이 가이드선
        painter.setPen(QPen(QColor(30, 41, 59), 1))
        for p in range(min_p, max_p + 1):
            if p % 12 == 0:
                y = h - ((p - min_p) / p_span) * (h - 20) - 10
                painter.drawLine(0, int(y), w, int(y))

        # 음표 막대 그리기
        has_solo = any(tr.solo for tr in self._score.tracks)
        note_h = max(3.5, min(10.0, (h - 20) / p_span))
        for idx, tr in enumerate(self._score.tracks):
            base_color = QColor(_TRACK_COLORS[idx % len(_TRACK_COLORS)])
            audible = (tr.solo and not tr.muted) if has_solo else (not tr.muted)
            if not audible:
                base_color.setAlpha(60)
            painter.setBrush(base_color)
            painter.setPen(Qt.PenStyle.NoPen)
            for n in tr.notes:
                x = (n.start_sec / total_dur) * (w - 16) + 8
                nw = max(3.0, (n.duration_sec / total_dur) * (w - 16))
                y = h - ((n.pitch - min_p) / p_span) * (h - 20) - 10 - note_h / 2
                painter.drawRoundedRect(QRectF(x, y, nw, note_h), 2, 2)

        # 재생 커서
        cx = (min(self._position_sec, total_dur) / total_dur) * (w - 16) + 8
        painter.setPen(QPen(QColor(248, 113, 113), 2))
        painter.drawLine(int(cx), 0, int(cx), h)

    def mousePressEvent(self, event) -> None:
        if self._score is None or self._score.total_duration_sec <= 0:
            return
        w = max(1, self.width() - 16)
        ratio = max(0.0, min(1.0, (event.position().x() - 8) / w))
        self.seekRequested.emit(ratio * self._score.total_duration_sec)


class TrackMixerCard(QFrame):
    """단일 파트(트랙)의 악기 선택·미리듣기·볼륨·음소거·솔로를 제어하는 카드."""

    changed = Signal()
    previewRequested = Signal(int)

    def __init__(self, track: ScoreTrack, color: QColor, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.track = track
        self.setStyleSheet(
            f"TrackMixerCard {{ background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; "
            f"border-left: 5px solid {color.name()}; border-radius: 8px; padding: 8px; }}"
            "TrackMixerCard QLabel { color: #0f172a; background: transparent; }"
            "TrackMixerCard QComboBox { background: #ffffff; color: #0f172a; border: 1px solid #94a3b8; "
            "border-radius: 5px; padding: 4px 8px; min-height: 24px; }"
            "TrackMixerCard QComboBox QAbstractItemView { background: #ffffff; color: #0f172a; "
            "selection-background-color: #2563eb; selection-color: #ffffff; }"
            "TrackMixerCard QPushButton { background: #f1f5f9; color: #0f172a; border: 1px solid #cbd5e1; "
            "border-radius: 5px; padding: 4px 8px; }"
            "TrackMixerCard QPushButton:checked { background: #2563eb; color: #ffffff; border-color: #2563eb; }"
        )

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel(f"<b>{track.name}</b>  ({len(track.notes)}음표)")
        head.addWidget(title, 1)

        self.mute_btn = QPushButton("M")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setChecked(track.muted)
        self.mute_btn.setFixedWidth(30)
        self.mute_btn.setToolTip("음소거 (Mute)")
        self.mute_btn.toggled.connect(self._on_mute)

        self.solo_btn = QPushButton("S")
        self.solo_btn.setCheckable(True)
        self.solo_btn.setChecked(track.solo)
        self.solo_btn.setFixedWidth(30)
        self.solo_btn.setToolTip("이 파트만 듣기 (Solo)")
        self.solo_btn.toggled.connect(self._on_solo)

        head.addWidget(self.mute_btn)
        head.addWidget(self.solo_btn)
        layout.addLayout(head)

        inst_row = QHBoxLayout()
        self.inst_combo = QComboBox()
        selected_idx = 0
        for i, inst in enumerate(GM_INSTRUMENTS):
            self.inst_combo.addItem(inst.display_label, inst.program)
            if inst.program == track.program:
                selected_idx = i
        if get_instrument_info(track.program).program != GM_INSTRUMENTS[selected_idx].program:
            info = get_instrument_info(track.program)
            self.inst_combo.addItem(info.display_label, info.program)
            selected_idx = self.inst_combo.count() - 1
        self.inst_combo.setCurrentIndex(selected_idx)
        self.inst_combo.currentIndexChanged.connect(self._on_inst_changed)

        preview_btn = QPushButton("♪ 미리듣기")
        preview_btn.setFixedWidth(82)
        preview_btn.clicked.connect(lambda: self.previewRequested.emit(self.track.program))

        inst_row.addWidget(self.inst_combo, 1)
        inst_row.addWidget(preview_btn)
        layout.addLayout(inst_row)

        vol_row = QHBoxLayout()
        vol_row.addWidget(QLabel("볼륨:"))
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(int(round(track.volume * 100)))
        self.vol_slider.valueChanged.connect(self._on_vol_changed)
        self.vol_lbl = QLabel(f"{int(round(track.volume * 100))}%")
        self.vol_lbl.setFixedWidth(36)
        vol_row.addWidget(self.vol_slider, 1)
        vol_row.addWidget(self.vol_lbl)
        layout.addLayout(vol_row)

    def _on_inst_changed(self) -> None:
        self.track.program = int(self.inst_combo.currentData())
        self.changed.emit()

    def _on_vol_changed(self, value: int) -> None:
        self.track.volume = value / 100.0
        self.vol_lbl.setText(f"{value}%")
        self.changed.emit()

    def _on_mute(self, checked: bool) -> None:
        self.track.muted = checked
        self.changed.emit()

    def _on_solo(self, checked: bool) -> None:
        self.track.solo = checked
        self.changed.emit()


class OnlineScoreDialog(QDialog):
    """제목·작곡가·가수로 인터넷 악보(MIDI/클래식 코퍼스/IMSLP)를 검색하고 바로 불러오는 대화상자."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("온라인 악보 검색 및 불러오기")
        self.resize(680, 520)
        self._results: list[OnlineScoreResult] = []
        self.loaded_score: ScoreData | None = None
        self._worker: _WorkerThread | None = None

        layout = QVBoxLayout(self)

        search_row = QHBoxLayout()
        self.query_input = QLineEdit()
        self.query_input.setPlaceholderText("제목, 작곡가 또는 가수 입력 (예: 바흐, 모차르트, 쇼팽, 캐논, 아이유)")
        self.query_input.returnPressed.connect(self._run_search)
        self.search_btn = QPushButton("검색")
        self.search_btn.clicked.connect(self._run_search)
        search_row.addWidget(self.query_input, 1)
        search_row.addWidget(self.search_btn)
        layout.addLayout(search_row)

        self.info_lbl = QLabel("검색어를 입력하면 무료 MIDI · 클래식 명곡 코퍼스 · IMSLP 악보를 통합 검색합니다.")
        self.info_lbl.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(self.info_lbl)

        self.result_list = QListWidget()
        self.result_list.itemDoubleClicked.connect(self._on_load_selected)
        layout.addWidget(self.result_list, 1)

        # 외부 악보 사이트 바로 검색 버튼 (대중가요·팝송·클래식 PDF 악보용)
        ext_row1 = QHBoxLayout()
        ext_row1.addWidget(QLabel("대중가요/팝송:"))
        for label, key in [
            ("마음만은 피아니스트", "mapia"),
            ("악보바다", "akbobada"),
            ("MuseScore", "musescore"),
            ("유튜브 악보", "youtube_sheet"),
        ]:
            btn = QPushButton(label)
            btn.clicked.connect(lambda checked=False, k=key: self._open_external(k))
            ext_row1.addWidget(btn)
        ext_row1.addStretch()
        layout.addLayout(ext_row1)

        ext_row2 = QHBoxLayout()
        ext_row2.addWidget(QLabel("클래식/PDF:"))
        for label, key in [("IMSLP 클래식", "imslp"), ("구글 PDF 악보", "google_pdf")]:
            btn = QPushButton(label)
            btn.clicked.connect(lambda checked=False, k=key: self._open_external(k))
            ext_row2.addWidget(btn)
        ext_row2.addStretch()
        layout.addLayout(ext_row2)

        btn_row = QHBoxLayout()
        self.load_btn = QPushButton("선택한 악보 바로 불러오기 / 열기")
        self.load_btn.setEnabled(False)
        self.load_btn.setStyleSheet(
            "background: #2563eb; color: #ffffff; font-weight: bold; padding: 7px 14px; border-radius: 5px;"
        )
        self.load_btn.clicked.connect(self._on_load_selected)
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.load_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.result_list.currentRowChanged.connect(lambda r: self.load_btn.setEnabled(r >= 0))

    def _run_search(self) -> None:
        q = self.query_input.text().strip()
        if not q:
            return
        self.search_btn.setEnabled(False)
        self.load_btn.setEnabled(False)
        self.result_list.clear()
        self._results.clear()
        self.info_lbl.setText(f"'{q}' 검색 중...")

        worker = _WorkerThread(lambda _s, _p: search_online_scores(q), self)
        self._worker = worker

        def _on_ok(res) -> None:
            self.search_btn.setEnabled(True)
            self._worker = None
            items, warnings = res
            self._results = items
            if not items:
                self.info_lbl.setText(
                    f"'{q}' 직접 불러오기 결과가 없습니다. 아래 MuseScore / 구글 PDF 버튼으로 악보를 찾아 창에 드래그해 보세요."
                )
                return
            for it in items:
                badge = "[바로 연주]" if it.action_type == "direct_load" else "[웹 악보]"
                row_item = QListWidgetItem(f"{badge} {it.title}\n    {it.subtitle}")
                self.result_list.addItem(row_item)
            warn_note = f" (일부 서버 지연: {len(warnings)}건)" if warnings else ""
            self.info_lbl.setText(f"총 {len(items)}건 검색됨 — 더블클릭하거나 아래 버튼으로 불러오세요.{warn_note}")

        def _on_fail(msg: str) -> None:
            self.search_btn.setEnabled(True)
            self._worker = None
            self.info_lbl.setText(f"검색 오류: {msg}")

        worker.finished_ok.connect(_on_ok)
        worker.failed.connect(_on_fail)
        worker.start()

    def _on_load_selected(self) -> None:
        row = self.result_list.currentRow()
        if not (0 <= row < len(self._results)):
            return
        item = self._results[row]
        if item.action_type == "open_web":
            webbrowser.open(item.locator)
            self.info_lbl.setText(f"브라우저에서 '{item.title}' 페이지를 열었습니다. PDF를 내려받아 창에 드래그하세요.")
            return

        self.load_btn.setEnabled(False)
        self.info_lbl.setText(f"'{item.title}' 악보를 불러오는 중...")
        worker = _WorkerThread(lambda _s, _p: load_online_score_result(item), self)
        self._worker = worker

        def _on_ok(score: ScoreData) -> None:
            self._worker = None
            self.loaded_score = score
            self.accept()

        def _on_fail(msg: str) -> None:
            self._worker = None
            self.load_btn.setEnabled(True)
            QMessageBox.critical(self, "불러오기 실패", f"악보를 불러오지 못했습니다:\n{msg}")

        worker.finished_ok.connect(_on_ok)
        worker.failed.connect(_on_fail)
        worker.start()

    def _open_external(self, key: str) -> None:
        q = self.query_input.text().strip()
        if not q:
            QMessageBox.information(self, "검색어 입력", "먼저 제목, 작곡가 또는 가수를 입력해 주세요.")
            return
        urls = build_external_search_urls(q)
        webbrowser.open(urls[key])


class ScorePlayerWindow(QMainWindow):
    positionSignal = Signal(float, float)
    finishedSignal = Signal()

    def __init__(self, initial_file: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Score Studio - 악보 인식 & 멀티 악기 연주")
        self.resize(1240, 820)
        self.setAcceptDrops(True)

        icon_path = ensure_icon()
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.score: ScoreData | None = None
        self.preview_pages: list[bytes] = []
        self.preview_idx: int = 0
        self.player = ScorePlayerEngine()
        self.player.on_position = lambda cur, tot: self.positionSignal.emit(cur, tot)
        self.player.on_finished = lambda: self.finishedSignal.emit()
        self.positionSignal.connect(self._on_playback_position)
        self.finishedSignal.connect(self._on_playback_finished)
        self._worker: _WorkerThread | None = None

        self._setup_ui()
        self._setup_toolbar()
        self._apply_style()

        if initial_file is not None and initial_file.exists():
            self.load_file(initial_file)
        else:
            self._load_sample_score()

    def _setup_toolbar(self) -> None:
        tb = QToolBar("주 도구")
        tb.setMovable(False)
        self.addToolBar(tb)

        tb.addAction("악보 열기 (PDF/이미지)", self._open_sheet_dialog)
        tb.addAction("🎵 MP3/음원 → 악보", self._open_audio_transcribe_dialog)
        tb.addAction("MIDI/MusicXML 열기", self._open_digital_dialog)
        tb.addAction("🌐 온라인 악보 검색", self._open_online_search_dialog)
        tb.addAction("샘플 악보", self._load_sample_score)
        tb.addSeparator()

        self.act_play = tb.addAction("▶ 재생", self._play)
        self.act_pause = tb.addAction("⏸ 일시정지", self._pause)
        self.act_stop = tb.addAction("■ 정지", self._stop)
        self.act_loop = tb.addAction("🔁 반복")
        self.act_loop.setCheckable(True)
        self.act_loop.toggled.connect(self.player.set_loop)
        tb.addSeparator()

        tb.addAction("악보 PDF 저장...", self._export_sheet_pdf)
        tb.addAction("WAV 오디오 저장...", self._export_wav)
        tb.addAction("MIDI 파일 저장...", self._export_midi)

    def _setup_ui(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(splitter)

        # 좌측: 악보 이미지 뷰어 + 피아노롤 + 재생 바
        left = QWidget()
        left_layout = QVBoxLayout(left)

        nav_row = QHBoxLayout()
        self.doc_title_lbl = QLabel("<b>악보 없음</b>")
        self.prev_page_btn = QPushButton("◀ 이전 페이지")
        self.prev_page_btn.clicked.connect(lambda: self._step_preview(-1))
        self.page_lbl = QLabel("0 / 0")
        self.next_page_btn = QPushButton("다음 페이지 ▶")
        self.next_page_btn.clicked.connect(lambda: self._step_preview(1))
        nav_row.addWidget(self.doc_title_lbl, 1)
        nav_row.addWidget(self.prev_page_btn)
        nav_row.addWidget(self.page_lbl)
        nav_row.addWidget(self.next_page_btn)
        left_layout.addLayout(nav_row)

        self.sheet_label = QLabel("PDF 또는 이미지 악보를 열면 여기에 표시됩니다.\n(창으로 파일을 드래그해도 바로 열립니다)")
        self.sheet_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sheet_label.setStyleSheet("color: #64748b; padding: 16px;")
        self.sheet_scroll = QScrollArea()
        self.sheet_scroll.setWidgetResizable(True)
        self.sheet_scroll.setWidget(self.sheet_label)
        self.sheet_scroll.setStyleSheet("background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px;")
        left_layout.addWidget(self.sheet_scroll, 3)

        self.piano_roll = PianoRollWidget()
        self.piano_roll.seekRequested.connect(self.player.seek)
        left_layout.addWidget(self.piano_roll, 2)

        # 재생 타임라인 슬라이더
        seek_row = QHBoxLayout()
        self.time_lbl = QLabel("00:00 / 00:00")
        self.time_lbl.setFixedWidth(96)
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.sliderReleased.connect(self._on_seek_slider_released)
        seek_row.addWidget(self.time_lbl)
        seek_row.addWidget(self.seek_slider, 1)
        left_layout.addLayout(seek_row)

        splitter.addWidget(left)

        # 우측: 전역 연주 설정(템포/이조) + 파트별 악기 믹서
        right = QWidget()
        right.setMinimumWidth(370)
        right_layout = QVBoxLayout(right)

        ctrl_frame = QFrame()
        ctrl_frame.setStyleSheet("QFrame { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 8px; }")
        ctrl_layout = QVBoxLayout(ctrl_frame)

        tempo_row = QHBoxLayout()
        tempo_row.addWidget(QLabel("연주 속도(템포):"))
        self.tempo_slider = QSlider(Qt.Orientation.Horizontal)
        self.tempo_slider.setRange(50, 200)
        self.tempo_slider.setValue(100)
        self.tempo_slider.valueChanged.connect(self._on_tempo_changed)
        self.tempo_lbl = QLabel("100%")
        self.tempo_lbl.setFixedWidth(80)
        tempo_row.addWidget(self.tempo_slider, 1)
        tempo_row.addWidget(self.tempo_lbl)
        ctrl_layout.addLayout(tempo_row)

        trans_row = QHBoxLayout()
        trans_row.addWidget(QLabel("조 옮김(이조, 반음):"))
        self.transpose_spin = QSpinBox()
        self.transpose_spin.setRange(-12, 12)
        self.transpose_spin.setValue(0)
        self.transpose_spin.setSuffix(" 반음")
        self.transpose_spin.valueChanged.connect(self.player.set_transpose)
        trans_row.addWidget(self.transpose_spin)
        trans_row.addStretch()
        ctrl_layout.addLayout(trans_row)

        right_layout.addWidget(ctrl_frame)

        mixer_title = QLabel("<b>파트별 악기 선택 및 믹서</b>")
        right_layout.addWidget(mixer_title)

        self.mixer_container = QWidget()
        self.mixer_layout = QVBoxLayout(self.mixer_container)
        self.mixer_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.mixer_layout.setSpacing(8)

        mixer_scroll = QScrollArea()
        mixer_scroll.setWidgetResizable(True)
        mixer_scroll.setWidget(self.mixer_container)
        mixer_scroll.setStyleSheet("border: none; background: transparent;")
        right_layout.addWidget(mixer_scroll, 1)

        splitter.addWidget(right)
        splitter.setSizes([820, 400])

        self.status_lbl = QLabel("준비됨")
        self.statusBar().addWidget(self.status_lbl, 1)

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QDialog { background: #eef2f6; color: #0f172a; }
            QLabel { color: #0f172a; }
            QLineEdit, QSpinBox, QListWidget, QComboBox {
                background: #ffffff;
                color: #0f172a;
                border: 1px solid #cbd5e1;
                border-radius: 5px;
                padding: 4px 8px;
            }
            QComboBox QAbstractItemView {
                background: #ffffff;
                color: #0f172a;
                selection-background-color: #2563eb;
                selection-color: #ffffff;
            }
            QPushButton {
                background: #ffffff;
                color: #0f172a;
                border: 1px solid #cbd5e1;
                border-radius: 5px;
                padding: 5px 10px;
            }
            QPushButton:hover { background: #e2e8f0; }
            QToolBar { background: #ffffff; border-bottom: 1px solid #cbd5e1; spacing: 6px; padding: 4px; }
            QToolButton { color: #0f172a; padding: 5px 10px; border-radius: 5px; font-weight: 600; }
            QToolButton:hover { background: #e2e8f0; }
            QToolButton:checked { background: #2563eb; color: #ffffff; }
            """
        )

    # ------------------------------------------------------------------
    # 악보 로드 및 OMR
    # ------------------------------------------------------------------
    def _open_sheet_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "악보 파일 열기 (PDF / 이미지)",
            "",
            "악보 파일 (*.pdf *.png *.jpg *.jpeg *.bmp);;모든 파일 (*.*)",
        )
        if path:
            self.load_file(Path(path))

    def _open_digital_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "디지털 악보 열기 (MIDI / MusicXML)",
            "",
            "디지털 악보 (*.mid *.midi *.musicxml *.xml *.mxl);;모든 파일 (*.*)",
        )
        if path:
            self.load_file(Path(path))

    def _open_audio_transcribe_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "악보로 변환할 음원 파일 선택 (MP3 / WAV / M4A)",
            "",
            "오디오 파일 (*.mp3 *.wav *.m4a *.flac *.ogg *.wma *.aac);;모든 파일 (*.*)",
        )
        if path:
            self._transcribe_audio_file(Path(path))

    def _transcribe_audio_file(self, path: Path) -> None:
        choices = [
            "초급 — 쉬운 단선율 + 단음 반주 (4분음표 중심)",
            "중급 — 8분음표 멜로디 + 코드 반주",
            "고급 — 16분음표 풀 화음 + 아르페지오",
        ]
        picked, ok = QInputDialog.getItem(
            self,
            "악보 난이도 선택",
            f"'{path.name}'을(를) 어떤 난이도의 악보로 그릴까요?",
            choices,
            1,
            False,
        )
        if not ok:
            return
        if picked.startswith("초급"):
            diff = "beginner"
        elif picked.startswith("고급"):
            diff = "advanced"
        else:
            diff = "intermediate"
        diff_label = DIFFICULTY_LABELS[diff]

        progress = QProgressDialog(f"음원 분석 및 {diff_label} 악보 생성 준비 중...", "", 0, 100, self)
        progress.setWindowTitle(f"음원 → {diff_label} 악보 변환")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.show()

        def task(status_cb, progress_cb):
            score = transcribe_audio_to_score(
                path,
                difficulty=diff,  # type: ignore[arg-type]
                status_cb=status_cb,
                progress_cb=progress_cb,
            )
            status_cb(f"{diff_label} 오선보 악보 이미지를 그리는 중...")
            pages = render_score_to_sheet_pngs(score, difficulty_label=diff_label)
            return (score, pages)

        worker = _WorkerThread(task, self)
        self._worker = worker
        worker.status.connect(progress.setLabelText)
        worker.progress.connect(lambda c, t: (progress.setMaximum(t), progress.setValue(c)))

        def _on_ok(result) -> None:
            progress.close()
            self._worker = None
            score, pages = result
            self._apply_loaded_score(score, pages)
            self.status_lbl.setText(
                f"음원 채보 완료 ({diff_label}): {len(pages)}페이지 악보 생성 · {score.total_notes}음표"
            )

        def _on_fail(msg: str) -> None:
            progress.close()
            self._worker = None
            QMessageBox.critical(self, "음원 악보 변환 실패", msg)

        worker.finished_ok.connect(_on_ok)
        worker.failed.connect(_on_fail)
        worker.start()

    def _open_online_search_dialog(self) -> None:
        dlg = OnlineScoreDialog(self)
        if dlg.exec() == OnlineScoreDialog.DialogCode.Accepted and dlg.loaded_score is not None:
            pages = render_score_to_sheet_pngs(dlg.loaded_score)
            self._apply_loaded_score(dlg.loaded_score, pages)
            self.status_lbl.setText(f"온라인 악보 불러오기 완료: {dlg.loaded_score.title}")

    def load_file(self, path: Path) -> None:
        ext = path.suffix.lower()
        if ext in AUDIO_EXTENSIONS:
            self._transcribe_audio_file(path)
            return
        page_indices: list[int] | None = None

        if ext == ".pdf":
            import fitz

            doc = fitz.open(path)
            total_pages = len(doc)
            doc.close()
            if total_pages > 1:
                text, ok = QInputDialog.getText(
                    self,
                    "PDF 악보 인식 페이지 선택",
                    f"총 {total_pages}페이지입니다. 인식할 페이지를 입력하세요 (예: 1 또는 1-2):",
                    text="1",
                )
                if not ok:
                    return
                from apps.pdf_editor.engine import parse_page_ranges

                try:
                    page_indices = parse_page_ranges(text, total_pages)
                except ValueError as exc:
                    QMessageBox.warning(self, "페이지 범위 오류", str(exc))
                    return

        if ext in DIGITAL_SCORE_EXTENSIONS:
            try:
                score, previews = recognize_sheet_music(path)
                self._apply_loaded_score(score, previews)
            except Exception as exc:
                QMessageBox.critical(self, "불러오기 실패", str(exc))
            return

        if ext != ".pdf" and ext not in IMAGE_EXTENSIONS:
            QMessageBox.warning(self, "지원하지 않는 형식", f"지원하지 않는 파일입니다: {path.name}")
            return

        progress = QProgressDialog("AI 악보 인식 준비 중...", "", 0, 0, self)
        progress.setWindowTitle("악보 광학 인식 (OMR)")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.show()

        def task(status_cb, progress_cb):
            return recognize_sheet_music(
                path,
                page_indices=page_indices,
                status_cb=status_cb,
                progress_cb=progress_cb,
            )

        worker = _WorkerThread(task, self)
        self._worker = worker
        worker.status.connect(progress.setLabelText)

        def _on_prog(cur: int, tot: int) -> None:
            if tot > 0:
                progress.setMaximum(tot)
                progress.setValue(cur)

        def _on_ok(result) -> None:
            progress.close()
            self._worker = None
            score, previews = result
            self._apply_loaded_score(score, previews)

        def _on_fail(msg: str) -> None:
            progress.close()
            self._worker = None
            QMessageBox.critical(self, "악보 인식 실패", msg)

        worker.progress.connect(_on_prog)
        worker.finished_ok.connect(_on_ok)
        worker.failed.connect(_on_fail)
        worker.start()

    def _load_sample_score(self) -> None:
        self._apply_loaded_score(create_sample_score(), [])
        self.status_lbl.setText("내장 샘플 악보(작은 별 2파트)를 불러왔습니다. 우측에서 악기를 바꿔 ▶ 재생해 보세요!")

    def _apply_loaded_score(self, score: ScoreData, previews: list[bytes]) -> None:
        self.score = score
        self.preview_pages = previews
        self.preview_idx = 0
        self.player.set_score(score)
        self.piano_roll.set_score(score)
        self.doc_title_lbl.setText(
            f"<b>{score.title}</b>  (템포 {score.bpm:.0f} BPM · {len(score.tracks)}파트 · {score.total_notes}음표)"
        )
        self._update_tempo_label()
        self._render_preview_page()
        self._rebuild_mixer()
        self._on_playback_position(0.0, score.total_duration_sec)
        self.status_lbl.setText(f"불러오기 완료: {score.title} ({score.total_notes}음표)")

    def _render_preview_page(self) -> None:
        if not self.preview_pages:
            self.sheet_label.setPixmap(QPixmap())
            self.sheet_label.setText(
                "디지털 악보(MIDI/MusicXML) 또는 샘플 악보입니다.\n"
                "PDF/이미지 악보를 열면 원본 악보 이미지가 여기에 표시됩니다."
            )
            self.page_lbl.setText("0 / 0")
            self.prev_page_btn.setEnabled(False)
            self.next_page_btn.setEnabled(False)
            return

        self.preview_idx = max(0, min(self.preview_idx, len(self.preview_pages) - 1))
        img = QImage.fromData(self.preview_pages[self.preview_idx], "PNG")
        pix = QPixmap.fromImage(img)
        target_w = max(500, self.sheet_scroll.viewport().width() - 24)
        if pix.width() > target_w:
            pix = pix.scaledToWidth(target_w, Qt.TransformationMode.SmoothTransformation)
        self.sheet_label.setPixmap(pix)
        self.page_lbl.setText(f"{self.preview_idx + 1} / {len(self.preview_pages)}")
        self.prev_page_btn.setEnabled(self.preview_idx > 0)
        self.next_page_btn.setEnabled(self.preview_idx < len(self.preview_pages) - 1)

    def _step_preview(self, delta: int) -> None:
        if not self.preview_pages:
            return
        self.preview_idx = max(0, min(self.preview_idx + delta, len(self.preview_pages) - 1))
        self._render_preview_page()

    def _rebuild_mixer(self) -> None:
        while self.mixer_layout.count():
            item = self.mixer_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if self.score is None:
            return
        for idx, tr in enumerate(self.score.tracks):
            card = TrackMixerCard(tr, _TRACK_COLORS[idx % len(_TRACK_COLORS)])
            card.changed.connect(self._on_mixer_changed)
            card.previewRequested.connect(self.player.preview_instrument)
            self.mixer_layout.addWidget(card)

    def _on_mixer_changed(self) -> None:
        self.player.apply_live_track_settings()
        self.piano_roll.update()

    # ------------------------------------------------------------------
    # 재생 및 내보내기
    # ------------------------------------------------------------------
    def _play(self) -> None:
        if not self.player.play():
            QMessageBox.warning(self, "재생 불가", "재생할 음표가 없거나 MIDI 장치를 열 수 없습니다.")
            return
        self.status_lbl.setText("연주 중...")

    def _pause(self) -> None:
        self.player.pause()
        self.status_lbl.setText("일시정지")

    def _stop(self) -> None:
        self.player.stop()
        self.status_lbl.setText("정지")

    def _on_tempo_changed(self, pct: int) -> None:
        self.player.set_tempo_scale(pct / 100.0)
        self._update_tempo_label()

    def _update_tempo_label(self) -> None:
        pct = self.tempo_slider.value()
        bpm = (self.score.bpm if self.score else 110.0) * (pct / 100.0)
        self.tempo_lbl.setText(f"{pct}% ({bpm:.0f})")

    def _on_seek_slider_released(self) -> None:
        if self.score is None or self.score.total_duration_sec <= 0:
            return
        target = (self.seek_slider.value() / 1000.0) * self.score.total_duration_sec
        self.player.seek(target)

    @staticmethod
    def _fmt_time(sec: float) -> str:
        s = max(0, int(round(sec)))
        return f"{s // 60:02d}:{s % 60:02d}"

    def _on_playback_position(self, cur: float, total: float) -> None:
        self.time_lbl.setText(f"{self._fmt_time(cur)} / {self._fmt_time(total)}")
        self.piano_roll.set_position(cur)
        if not self.seek_slider.isSliderDown() and total > 0:
            self.seek_slider.setValue(int(round((cur / total) * 1000)))

    def _on_playback_finished(self) -> None:
        self.status_lbl.setText("연주 완료")

    def _export_sheet_pdf(self) -> None:
        if self.score is None or self.score.total_notes == 0:
            return
        pages = self.preview_pages if self.preview_pages else render_score_to_sheet_pngs(self.score)
        out, _ = QFileDialog.getSaveFileName(
            self, "악보 PDF 저장", f"{self.score.title}_악보.pdf", "PDF 파일 (*.pdf)"
        )
        if not out:
            return
        try:
            saved = save_sheet_pngs_to_pdf(pages, out)
            QMessageBox.information(
                self, "악보 PDF 저장 완료", f"{len(pages)}페이지 악보 PDF를 저장했습니다:\n{saved}"
            )
        except Exception as exc:
            QMessageBox.critical(self, "악보 PDF 저장 실패", str(exc))

    def _export_midi(self) -> None:
        if self.score is None or self.score.total_notes == 0:
            return
        out, _ = QFileDialog.getSaveFileName(
            self, "MIDI 파일 저장", f"{self.score.title}.mid", "MIDI 파일 (*.mid)"
        )
        if not out:
            return
        try:
            saved = self.score.export_midi(
                out,
                tempo_scale=self.tempo_slider.value() / 100.0,
                transpose=self.transpose_spin.value(),
            )
            QMessageBox.information(self, "저장 완료", f"MIDI 파일을 저장했습니다:\n{saved}")
        except Exception as exc:
            QMessageBox.critical(self, "저장 실패", str(exc))

    def _export_wav(self) -> None:
        if self.score is None or self.score.total_notes == 0:
            return
        out, _ = QFileDialog.getSaveFileName(
            self, "WAV 오디오 저장", f"{self.score.title}.wav", "WAV 오디오 (*.wav)"
        )
        if not out:
            return
        tempo = self.tempo_slider.value() / 100.0
        trans = self.transpose_spin.value()

        progress = QProgressDialog("지정한 악기 음색으로 WAV 오디오 합성 중...", "", 0, 100, self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.show()

        def task(_status_cb, progress_cb):
            return render_score_to_wav(
                self.score,
                out,
                tempo_scale=tempo,
                transpose=trans,
                progress_cb=progress_cb,
            )

        worker = _WorkerThread(task, self)
        self._worker = worker
        worker.progress.connect(lambda c, t: (progress.setMaximum(t), progress.setValue(c)))
        worker.finished_ok.connect(
            lambda saved: (
                progress.close(),
                setattr(self, "_worker", None),
                QMessageBox.information(self, "WAV 저장 완료", f"오디오를 저장했습니다:\n{saved}"),
            )
        )
        worker.failed.connect(
            lambda msg: (
                progress.close(),
                setattr(self, "_worker", None),
                QMessageBox.critical(self, "WAV 합성 실패", msg),
            )
        )
        worker.start()

    # ------------------------------------------------------------------
    # 드래그 앤 드롭 및 종료
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.exists():
                self.load_file(p)
                return

    def closeEvent(self, event) -> None:
        self.player.close()
        event.accept()


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    args = argv if argv is not None else sys.argv[1:]
    app = QApplication(sys.argv)
    app.setApplicationName("Score Studio")
    initial = Path(args[0]) if args else None
    window = ScorePlayerWindow(initial_file=initial)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
