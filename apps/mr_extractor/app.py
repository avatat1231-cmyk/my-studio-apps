"""PySide6 기반 MR Studio — MP3/MP4 가수 목소리 제거 · 노래방 자막 · 반주 녹음 & 에코 믹싱."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QIcon
from PySide6.QtMultimedia import (
    QAudioInput,
    QAudioOutput,
    QMediaCaptureSession,
    QMediaDevices,
    QMediaFormat,
    QMediaPlayer,
    QMediaRecorder,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apps.mr_extractor.icon import ensure_icon
from apps.mr_extractor.loopback import WasapiLoopbackRecorder, list_wasapi_loopback_devices
from apps.mr_extractor.mixer import ECHO_PRESETS, mix_mr_and_vocal, parse_srt_entries
from apps.mr_extractor.separator import (
    EXPORTS_DIR,
    EXTRACT_MODES,
    MODEL_PRESETS,
    OUTPUT_FORMATS,
    SUPPORTED_MEDIA_EXTENSIONS,
    ExtractionResult,
    check_demucs_gpu_status,
    extract_mr_from_media,
    sanitize_stem,
)

RECORDINGS_DIR = Path(__file__).resolve().parent / "recordings"


def _fmt_ms(ms: int) -> str:
    sec = max(0, int(ms // 1000))
    return f"{sec // 60:02d}:{sec % 60:02d}"


class _BatchExtractWorker(QThread):
    status = Signal(str)
    progress = Signal(int, int)
    file_done = Signal(object)  # ExtractionResult
    finished_all = Signal(list)
    failed = Signal(str)

    def __init__(
        self,
        files: list[Path],
        output_dir: Path,
        *,
        mode: str,
        model_name: str,
        output_format: str,
        semitones: int,
        add_lyrics_subtitles: bool = True,
        custom_lyrics_path: str = "",
        lyrics_language: str = "ko",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._files = files
        self._output_dir = output_dir
        self._mode = mode
        self._model_name = model_name
        self._output_format = output_format
        self._semitones = semitones
        self._add_lyrics = add_lyrics_subtitles
        self._custom_lyrics = custom_lyrics_path
        self._lyrics_lang = lyrics_language

    def run(self) -> None:
        results: list[ExtractionResult] = []
        total = max(1, len(self._files))
        try:
            for idx, fp in enumerate(self._files, start=1):
                prefix = f"[{idx}/{total}곡 · {fp.name}] "

                def _st(msg: str) -> None:
                    self.status.emit(prefix + msg)

                def _pr(cur: int, tot: int) -> None:
                    overall = int(((idx - 1) + (cur / max(1, tot))) / total * 100)
                    self.progress.emit(overall, 100)

                res = extract_mr_from_media(
                    fp,
                    self._output_dir,
                    mode=self._mode,
                    model_name=self._model_name,
                    output_format=self._output_format,
                    semitones=self._semitones,
                    add_lyrics_subtitles=self._add_lyrics,
                    custom_lyrics_path=self._custom_lyrics or None,
                    lyrics_language=self._lyrics_lang,
                    status_cb=_st,
                    progress_cb=_pr,
                )
                results.append(res)
                self.file_done.emit(res)
            self.progress.emit(100, 100)
            self.finished_all.emit(results)
        except Exception as exc:
            self.failed.emit(str(exc))


class _MixWorker(QThread):
    finished_mix = Signal(object)  # Path
    failed = Signal(str)

    def __init__(
        self,
        mr_path: Path,
        vocal_path: Path,
        output_path: Path,
        *,
        mr_volume: float,
        vocal_volume: float,
        echo_preset: str,
        vocal_offset_ms: int,
        output_format: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._mr = mr_path
        self._voc = vocal_path
        self._out = output_path
        self._mr_vol = mr_volume
        self._voc_vol = vocal_volume
        self._echo = echo_preset
        self._offset = vocal_offset_ms
        self._fmt = output_format

    def run(self) -> None:
        try:
            saved = mix_mr_and_vocal(
                self._mr,
                self._voc,
                self._out,
                mr_volume=self._mr_vol,
                vocal_volume=self._voc_vol,
                echo_preset=self._echo,
                vocal_offset_ms=self._offset,
                output_format=self._fmt,
            )
            self.finished_mix.emit(saved)
        except Exception as exc:
            self.failed.emit(str(exc))


class MrExtractorWindow(QMainWindow):
    _loopback_level_sig = Signal(int, float)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MR Studio — AI MR(반주) 추출 · 노래방 자막 · PC 소리 녹음 & 에코 믹싱")
        self.resize(920, 810)
        self.setAcceptDrops(True)

        icon_path = ensure_icon()
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
        self._queue: list[Path] = []
        self._results: list[ExtractionResult] = []
        self._worker: _BatchExtractWorker | None = None
        self._mix_worker: _MixWorker | None = None
        self._loopback = WasapiLoopbackRecorder()
        self._loopback_level_sig.connect(self._on_loopback_level)

        # 녹음 탭 상태
        self._srt_entries: list[tuple[float, float, str]] = []
        self._recorded_vocal_path: Path | None = None
        self._last_mixed_path: Path | None = None
        self._is_recording = False
        self._audio_devices = []

        # QtMultimedia 플레이어 & 녹음기
        self._player = QMediaPlayer(self)
        self._audio_out = QAudioOutput(self)
        self._player.setAudioOutput(self._audio_out)
        self._audio_out.setVolume(0.85)
        self._player.positionChanged.connect(self._on_player_position)
        self._player.durationChanged.connect(self._on_player_duration)
        self._player.playbackStateChanged.connect(self._on_playback_state_changed)

        self._capture_session = QMediaCaptureSession(self)
        self._audio_input: QAudioInput | None = None
        self._recorder = QMediaRecorder(self)
        self._capture_session.setRecorder(self._recorder)

        self._setup_ui()
        self._apply_style()
        self._check_env_banner()
        self._reload_loopback_devices()
        self._reload_microphones()

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(8)
        root.setContentsMargins(12, 10, 12, 10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_extract_tab(), "🎹 1. MR 추출 & 노래방 영상")
        self.tabs.addTab(self._build_record_tab(), "🎙 2. 반주 들으며 노래 녹음 & 에코 믹싱")
        root.addWidget(self.tabs, 1)

    # ------------------------------------------------------------------
    # 탭 1: MR 추출 & 노래방 영상(하단 가사 자막)
    # ------------------------------------------------------------------
    def _build_extract_tab(self) -> QWidget:
        tab = QWidget()
        root = QVBoxLayout(tab)
        root.setSpacing(10)

        header = QLabel(
            "🎹  MP3 · MP4 파일을 끌어다 놓으면 AI가 가수 목소리만 제거해 고음질 MR(반주)과 하단 가사 노래방 영상을 만들어 줍니다."
        )
        header.setStyleSheet(
            "background: #eef2ff; border: 1px solid #c7d2fe; border-radius: 8px; "
            "padding: 9px 14px; color: #312e81; font-weight: bold; font-size: 13px;"
        )
        root.addWidget(header)

        self.env_lbl = QLabel("GPU AI 환경 확인 중...")
        self.env_lbl.setStyleSheet("color: #475569; font-size: 12px;")
        root.addWidget(self.env_lbl)

        # 0. PC 재생 소리 직접 녹음 (유튜브·멜론·스포티파이 등 파일 없이 바로 녹음 → MR)
        grp_lb = QGroupBox("🔊 PC 재생 소리 직접 녹음 (유튜브 · 스트리밍 재생 음원을 파일 없이 바로 녹음 → MR 추출)")
        lb_v = QVBoxLayout(grp_lb)

        lb_row1 = QHBoxLayout()
        self.lb_dev_combo = QComboBox()
        self.lb_title_edit = QLineEdit()
        self.lb_title_edit.setPlaceholderText("곡 제목 입력 (선택 · 예: 사랑했나봐)")
        btn_lb_ref = QPushButton("🔄")
        btn_lb_ref.setToolTip("스피커 장치 목록 새로고침")
        btn_lb_ref.clicked.connect(self._reload_loopback_devices)
        lb_row1.addWidget(QLabel("스피커:"))
        lb_row1.addWidget(self.lb_dev_combo, 2)
        lb_row1.addWidget(btn_lb_ref)
        lb_row1.addWidget(QLabel("곡명:"))
        lb_row1.addWidget(self.lb_title_edit, 1)
        lb_v.addLayout(lb_row1)

        lb_row2 = QHBoxLayout()
        self.btn_lb_start = QPushButton("🔴 PC 소리 녹음 시작")
        self.btn_lb_start.setStyleSheet("background: #dc2626; color: #ffffff; font-weight: bold;")
        self.btn_lb_start.clicked.connect(self._start_loopback_record)

        self.btn_lb_stop = QPushButton("⏹ 녹음 끝 → MR 목록에 추가")
        self.btn_lb_stop.setStyleSheet("background: #0f766e; color: #ffffff; font-weight: bold;")
        self.btn_lb_stop.setEnabled(False)
        self.btn_lb_stop.clicked.connect(self._stop_loopback_record)

        self.lb_level_bar = QProgressBar()
        self.lb_level_bar.setRange(0, 100)
        self.lb_level_bar.setValue(0)
        self.lb_level_bar.setTextVisible(False)
        self.lb_level_bar.setMaximumHeight(14)
        self.lb_level_bar.setMaximumWidth(140)
        self.lb_time_lbl = QLabel("대기 중 (00:00)")
        self.lb_time_lbl.setStyleSheet("color: #475569; font-weight: bold;")

        lb_row2.addWidget(self.btn_lb_start)
        lb_row2.addWidget(self.btn_lb_stop)
        lb_row2.addWidget(QLabel("음량:"))
        lb_row2.addWidget(self.lb_level_bar)
        lb_row2.addWidget(self.lb_time_lbl)
        lb_row2.addStretch()
        lb_v.addLayout(lb_row2)
        root.addWidget(grp_lb)

        grp_in = QGroupBox("1. 변환할 음원 · 영상 파일 (MP3, MP4, WAV, M4A 등 — 여러 곡 일괄 지원 · 드래그 가능)")
        iv = QVBoxLayout(grp_in)
        self.file_list = QListWidget()
        self.file_list.setMinimumHeight(110)
        iv.addWidget(self.file_list, 1)

        in_btns = QHBoxLayout()
        self.btn_add = QPushButton("➕ 파일 추가 (MP3 / MP4)...")
        self.btn_add.setStyleSheet("background: #4f46e5; color: #ffffff; font-weight: bold;")
        self.btn_add.clicked.connect(self._pick_files)

        self.btn_remove = QPushButton("🗑 선택 제거")
        self.btn_remove.clicked.connect(self._remove_selected)

        self.btn_clear = QPushButton("🧹 목록 비우기")
        self.btn_clear.clicked.connect(self._clear_queue)

        in_btns.addWidget(self.btn_add)
        in_btns.addWidget(self.btn_remove)
        in_btns.addWidget(self.btn_clear)
        in_btns.addStretch()
        iv.addLayout(in_btns)
        root.addWidget(grp_in, 1)

        grp_opt = QGroupBox("2. MR 추출 · 노래방 자막 옵션")
        form = QFormLayout(grp_opt)

        self.mode_combo = QComboBox()
        for k, lbl in EXTRACT_MODES:
            self.mode_combo.addItem(lbl, k)
        form.addRow("추출 방식:", self.mode_combo)

        self.model_combo = QComboBox()
        for k, lbl in MODEL_PRESETS:
            self.model_combo.addItem(lbl, k)
        form.addRow("AI 음질 모델:", self.model_combo)

        fmt_key_row = QHBoxLayout()
        self.format_combo = QComboBox()
        for k, lbl in OUTPUT_FORMATS:
            self.format_combo.addItem(lbl, k)
        self.key_spin = QSpinBox()
        self.key_spin.setRange(-6, 6)
        self.key_spin.setValue(0)
        self.key_spin.setPrefix("키 조절: ")
        self.key_spin.setSuffix(" 반키 (0=원키)")
        self.key_spin.setToolTip("노래방처럼 원곡 속도는 유지하면서 음정(키)만 -6 ~ +6 반키 조절합니다.")
        fmt_key_row.addWidget(self.format_combo, 1)
        fmt_key_row.addWidget(self.key_spin)
        form.addRow("출력 형식 · 키:", fmt_key_row)

        lyr_row = QHBoxLayout()
        self.cb_lyrics = QCheckBox("📝 노래방 하단 가사 자막 입히기 (AI 자동 인식)")
        self.cb_lyrics.setChecked(True)
        self.cb_lyrics.setToolTip("노래방 영상 모드에서 분리된 보컬로 가사를 자동 인식해 화면 하단에 자막으로 입힙니다.")
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("한국어 (ko)", "ko")
        self.lang_combo.addItem("영어 (en)", "en")
        self.lang_combo.addItem("일본어 (ja)", "ja")
        self.lang_combo.addItem("언어 자동 감지", "auto")
        lyr_row.addWidget(self.cb_lyrics, 1)
        lyr_row.addWidget(self.lang_combo)
        form.addRow("노래방 가사:", lyr_row)

        lyr_file_row = QHBoxLayout()
        self.lyrics_file_edit = QLineEdit()
        self.lyrics_file_edit.setPlaceholderText("(선택) 직접 준비한 가사 파일(.srt / .lrc) — 비워두면 AI가 자동 생성")
        btn_pick_lyr = QPushButton("가사 파일...")
        btn_pick_lyr.clicked.connect(self._pick_lyrics_file)
        lyr_file_row.addWidget(self.lyrics_file_edit, 1)
        lyr_file_row.addWidget(btn_pick_lyr)
        form.addRow("직접 가사 파일:", lyr_file_row)

        out_row = QHBoxLayout()
        self.out_dir_edit = QLineEdit(str(EXPORTS_DIR))
        btn_pick_out = QPushButton("폴더 변경...")
        btn_pick_out.clicked.connect(self._pick_output_dir)
        out_row.addWidget(self.out_dir_edit, 1)
        out_row.addWidget(btn_pick_out)
        form.addRow("저장 폴더:", out_row)

        root.addWidget(grp_opt)

        self.btn_start = QPushButton("🎹 MR 추출 시작 (가수 목소리 제거)")
        self.btn_start.setStyleSheet(
            "background: #0f766e; color: #ffffff; font-weight: bold; font-size: 14px; "
            "padding: 11px 20px; border-radius: 8px;"
        )
        self.btn_start.clicked.connect(self._start_extraction)
        root.addWidget(self.btn_start)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        root.addWidget(self.progress_bar)

        self.status_lbl = QLabel("준비됨 — MP3 또는 MP4 파일을 추가하거나 창으로 끌어다 놓으세요.")
        self.status_lbl.setStyleSheet("color: #334155; font-size: 12px;")
        root.addWidget(self.status_lbl)

        grp_res = QGroupBox("3. 완성된 MR 결과물 (더블클릭으로 바로 재생)")
        rv = QVBoxLayout(grp_res)
        self.result_list = QListWidget()
        self.result_list.setMaximumHeight(110)
        self.result_list.itemDoubleClicked.connect(lambda _item: self._play_selected_result())
        rv.addWidget(self.result_list)

        res_btns = QHBoxLayout()
        self.btn_play = QPushButton("▶ 선택 파일 재생")
        self.btn_play.clicked.connect(self._play_selected_result)
        self.btn_send_to_rec = QPushButton("🎙 이 반주로 노래 녹음하기 →")
        self.btn_send_to_rec.setStyleSheet("background: #e11d48; color: #ffffff; font-weight: bold;")
        self.btn_send_to_rec.clicked.connect(self._send_selected_to_record_tab)
        self.btn_open_out = QPushButton("📂 출력 폴더 열기")
        self.btn_open_out.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold;")
        self.btn_open_out.clicked.connect(self._open_output_dir)
        res_btns.addWidget(self.btn_play)
        res_btns.addWidget(self.btn_send_to_rec)
        res_btns.addStretch()
        res_btns.addWidget(self.btn_open_out)
        rv.addLayout(res_btns)
        root.addWidget(grp_res)
        return tab

    # ------------------------------------------------------------------
    # 탭 2: 반주 들으며 노래 녹음 & 노래방 에코 믹싱
    # ------------------------------------------------------------------
    def _build_record_tab(self) -> QWidget:
        tab = QWidget()
        root = QVBoxLayout(tab)
        root.setSpacing(10)

        tip = QLabel(
            "🎧  팁: 이어폰/헤드폰을 착용하고 녹음하면 반주 소리가 마이크에 섞이지 않아 훨씬 깨끗한 스튜디오 음질로 합성됩니다!"
        )
        tip.setStyleSheet(
            "background: #fff1f2; border: 1px solid #fecdd3; border-radius: 8px; "
            "padding: 9px 14px; color: #9f1239; font-weight: bold; font-size: 12px;"
        )
        root.addWidget(tip)

        # 1. 반주 · 가사 · 마이크 선택
        grp_src = QGroupBox("1. MR 반주 · 가사 자막 · 마이크 선택")
        form = QFormLayout(grp_src)

        mr_row = QHBoxLayout()
        self.rec_mr_edit = QLineEdit()
        self.rec_mr_edit.setPlaceholderText("반주 파일 선택 (.mp3 / .wav) — 1번 탭에서 추출한 MR이 자동 연결됩니다")
        btn_pick_mr = QPushButton("MR 선택...")
        btn_pick_mr.clicked.connect(self._pick_rec_mr)
        mr_row.addWidget(self.rec_mr_edit, 1)
        mr_row.addWidget(btn_pick_mr)
        form.addRow("MR 반주:", mr_row)

        srt_row = QHBoxLayout()
        self.rec_srt_edit = QLineEdit()
        self.rec_srt_edit.setPlaceholderText("(선택) 가사 자막 파일(.srt) — 넣으면 아래 화면에 실시간 가사가 표시됩니다")
        btn_pick_srt = QPushButton("가사(.srt) 선택...")
        btn_pick_srt.clicked.connect(self._pick_rec_srt)
        srt_row.addWidget(self.rec_srt_edit, 1)
        srt_row.addWidget(btn_pick_srt)
        form.addRow("가사 자막:", srt_row)

        mic_row = QHBoxLayout()
        self.mic_combo = QComboBox()
        btn_ref_mic = QPushButton("🔄 새로고침")
        btn_ref_mic.clicked.connect(self._reload_microphones)
        mic_row.addWidget(self.mic_combo, 1)
        mic_row.addWidget(btn_ref_mic)
        form.addRow("녹음 마이크:", mic_row)
        root.addWidget(grp_src)

        # 2. 실시간 노래방 가사 전광판 & 녹음 컨트롤
        grp_stage = QGroupBox("2. 실시간 노래방 가사 화면 & 녹음")
        sv = QVBoxLayout(grp_stage)

        self.lyric_board = QLabel("♪ 반주를 선택하고 [반주 재생 + 녹음 시작]을 누르면 이곳에 가사가 표시됩니다 ♪")
        self.lyric_board.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lyric_board.setWordWrap(True)
        self.lyric_board.setMinimumHeight(125)
        self.lyric_board.setStyleSheet(
            "background: #0f172a; color: #fde047; font-size: 20px; font-weight: bold; "
            "border-radius: 10px; padding: 16px;"
        )
        sv.addWidget(self.lyric_board)

        self.lyric_next_lbl = QLabel("")
        self.lyric_next_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lyric_next_lbl.setStyleSheet("color: #64748b; font-size: 13px;")
        sv.addWidget(self.lyric_next_lbl)

        time_row = QHBoxLayout()
        self.rec_time_lbl = QLabel("00:00 / 00:00")
        self.rec_time_lbl.setStyleSheet("font-weight: bold; color: #1e293b;")
        self.rec_slider = QSlider(Qt.Orientation.Horizontal)
        self.rec_slider.setRange(0, 1000)
        self.rec_slider.sliderMoved.connect(self._seek_player)
        time_row.addWidget(self.rec_time_lbl)
        time_row.addWidget(self.rec_slider, 1)
        sv.addLayout(time_row)

        rec_btns = QHBoxLayout()
        self.btn_rec_start = QPushButton("🔴 반주 재생 + 녹음 시작")
        self.btn_rec_start.setStyleSheet(
            "background: #dc2626; color: #ffffff; font-weight: bold; font-size: 13px; padding: 10px 18px; border-radius: 6px;"
        )
        self.btn_rec_start.clicked.connect(self._start_recording)

        self.btn_rec_stop = QPushButton("⏹ 정지")
        self.btn_rec_stop.setStyleSheet("background: #334155; color: #ffffff; font-weight: bold; padding: 10px 16px;")
        self.btn_rec_stop.setEnabled(False)
        self.btn_rec_stop.clicked.connect(self._stop_recording_or_playback)

        self.btn_preview_mr = QPushButton("🎧 반주만 미리 듣기 (연습)")
        self.btn_preview_mr.clicked.connect(self._preview_mr_only)

        rec_btns.addWidget(self.btn_rec_start, 2)
        rec_btns.addWidget(self.btn_rec_stop, 1)
        rec_btns.addWidget(self.btn_preview_mr, 1)
        sv.addLayout(rec_btns)

        self.rec_status_lbl = QLabel("녹음 대기 중 — MR 반주를 선택한 뒤 녹음을 시작하세요.")
        self.rec_status_lbl.setStyleSheet("color: #334155; font-size: 12px;")
        sv.addWidget(self.rec_status_lbl)
        root.addWidget(grp_stage, 1)

        # 3. 볼륨 밸런스 & 노래방 에코 믹싱
        grp_mix = QGroupBox("3. 노래방 에코(리버브) · 볼륨 밸런스 & 합본 저장")
        mform = QFormLayout(grp_mix)

        mr_vol_row = QHBoxLayout()
        self.mr_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.mr_vol_slider.setRange(30, 140)
        self.mr_vol_slider.setValue(85)
        self.mr_vol_lbl = QLabel("85%")
        self.mr_vol_slider.valueChanged.connect(lambda v: (self.mr_vol_lbl.setText(f"{v}%"), self._audio_out.setVolume(v / 100.0)))
        mr_vol_row.addWidget(self.mr_vol_slider, 1)
        mr_vol_row.addWidget(self.mr_vol_lbl)
        mform.addRow("MR 반주 볼륨:", mr_vol_row)

        voc_vol_row = QHBoxLayout()
        self.voc_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.voc_vol_slider.setRange(50, 200)
        self.voc_vol_slider.setValue(120)
        self.voc_vol_lbl = QLabel("120%")
        self.voc_vol_slider.valueChanged.connect(lambda v: self.voc_vol_lbl.setText(f"{v}%"))
        voc_vol_row.addWidget(self.voc_vol_slider, 1)
        voc_vol_row.addWidget(self.voc_vol_lbl)
        mform.addRow("내 목소리 볼륨:", voc_vol_row)

        fx_row = QHBoxLayout()
        self.echo_combo = QComboBox()
        for k, lbl in ECHO_PRESETS:
            self.echo_combo.addItem(lbl, k)
        self.echo_combo.setCurrentIndex(1)  # 부드러운 스튜디오 리버브 기본
        self.sync_spin = QSpinBox()
        self.sync_spin.setRange(-300, 500)
        self.sync_spin.setSingleStep(20)
        self.sync_spin.setValue(0)
        self.sync_spin.setPrefix("싱크 보정: ")
        self.sync_spin.setSuffix(" ms")
        self.sync_spin.setToolTip("목소리가 반주보다 약간 밀릴 때 음수(-40ms 등), 빠를 때 양수(+40ms)로 미세 조정합니다.")
        fx_row.addWidget(self.echo_combo, 1)
        fx_row.addWidget(self.sync_spin)
        mform.addRow("에코 · 싱크:", fx_row)

        mix_btns = QHBoxLayout()
        self.btn_mix_save = QPushButton("💾 반주 + 내 목소리 합본 저장 (MP3)")
        self.btn_mix_save.setStyleSheet(
            "background: #4f46e5; color: #ffffff; font-weight: bold; font-size: 13px; padding: 10px 18px; border-radius: 6px;"
        )
        self.btn_mix_save.clicked.connect(self._mix_and_save_song)

        self.btn_play_mixed = QPushButton("▶ 완성곡 바로 듣기")
        self.btn_play_mixed.setEnabled(False)
        self.btn_play_mixed.clicked.connect(self._play_last_mixed)

        btn_open_mix_dir = QPushButton("📂 출력 폴더 열기")
        btn_open_mix_dir.clicked.connect(self._open_output_dir)

        mix_btns.addWidget(self.btn_mix_save, 2)
        mix_btns.addWidget(self.btn_play_mixed, 1)
        mix_btns.addWidget(btn_open_mix_dir)
        mform.addRow(mix_btns)
        root.addWidget(grp_mix)
        return tab

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #f8fafc; color: #0f172a; font-family: 'Malgun Gothic', sans-serif; font-size: 12px; }
            QGroupBox { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; margin-top: 10px; padding-top: 12px; font-weight: bold; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; color: #1e293b; }
            QPushButton { background: #e2e8f0; border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px 12px; }
            QPushButton:hover { background: #cbd5e1; }
            QPushButton:disabled { opacity: 0.55; }
            QListWidget, QLineEdit, QComboBox, QSpinBox { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 6px; padding: 4px 8px; }
            QTabWidget::pane { border: 1px solid #cbd5e1; border-radius: 6px; background: #f8fafc; }
            QTabBar::tab { padding: 8px 16px; font-weight: bold; }
            """
        )

    # ------------------------------------------------------------------
    # 탭 1 동작 (PC 재생 소리 WASAPI 루프백 녹음 + 파일 MR 추출)
    # ------------------------------------------------------------------
    def _reload_loopback_devices(self) -> None:
        self.lb_dev_combo.clear()
        try:
            devs = list_wasapi_loopback_devices()
        except Exception as exc:
            self.lb_dev_combo.addItem(f"(루프백 장치 확인 실패: {exc})", -1)
            return
        if not devs:
            self.lb_dev_combo.addItem("(감지된 PC 스피커 출력 장치 없음)", -1)
            return
        for d in devs:
            prefix = "⭐ " if d.is_default else ""
            self.lb_dev_combo.addItem(f"{prefix}{d.name} ({d.sample_rate // 1000}kHz)", d.index)

    def _start_loopback_record(self) -> None:
        dev_idx = self.lb_dev_combo.currentData()
        if dev_idx is None or int(dev_idx) < 0:
            QMessageBox.warning(self, "스피커 장치 없음", "PC 소리 녹음용 스피커 출력 장치를 찾을 수 없습니다.")
            return
        title = sanitize_stem(self.lb_title_edit.text().strip()) if self.lb_title_edit.text().strip() else ""
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"{title}_{stamp}.wav" if title else f"PC녹음_{stamp}.wav"
        out_wav = RECORDINGS_DIR / fname
        try:
            self._loopback.start(
                out_wav,
                device_index=int(dev_idx),
                on_level=lambda lvl, sec: self._loopback_level_sig.emit(lvl, sec),
            )
        except Exception as exc:
            QMessageBox.critical(self, "녹음 시작 오류", str(exc))
            return
        self.btn_lb_start.setEnabled(False)
        self.btn_lb_stop.setEnabled(True)
        self.lb_time_lbl.setText("🔴 녹음 중 00:00")
        self.lb_time_lbl.setStyleSheet("color: #dc2626; font-weight: bold;")
        self.status_lbl.setText(f"🔴 PC 스피커 소리 녹음 중... 유튜브/음악을 재생하세요! ({fname})")

    def _on_loopback_level(self, level: int, elapsed_sec: float) -> None:
        self.lb_level_bar.setValue(level)
        self.lb_time_lbl.setText(f"🔴 녹음 중 {_fmt_ms(int(elapsed_sec * 1000))}")

    def _stop_loopback_record(self) -> None:
        try:
            saved = self._loopback.stop()
        except Exception as exc:
            QMessageBox.critical(self, "녹음 오류", str(exc))
            saved = None
        self.btn_lb_start.setEnabled(True)
        self.btn_lb_stop.setEnabled(False)
        self.lb_level_bar.setValue(0)
        self.lb_time_lbl.setText("대기 중 (00:00)")
        self.lb_time_lbl.setStyleSheet("color: #475569; font-weight: bold;")
        if saved and saved.exists() and saved.stat().st_size > 100:
            self._add_paths([saved])
            self.lb_title_edit.clear()
            self.status_lbl.setText(f"✅ PC 소리 녹음 완료! '{saved.name}'이(가) 아래 MR 대기 목록에 자동 추가되었습니다.")

    def closeEvent(self, event) -> None:
        if self._loopback.is_recording:
            try:
                self._loopback.stop()
            except Exception:
                pass
        super().closeEvent(event)

    def _check_env_banner(self) -> None:
        info = check_demucs_gpu_status()
        if info.get("ready"):
            self.env_lbl.setText(f"✅ {info['detail']}  (최초 1회 실행 시 모델 파일이 자동 다운로드됩니다)")
            self.env_lbl.setStyleSheet("color: #15803d; font-size: 12px; font-weight: bold;")
        else:
            self.env_lbl.setText(f"⚠️ {info.get('detail', 'AI 환경 점검 필요')}")
            self.env_lbl.setStyleSheet("color: #b91c1c; font-size: 12px; font-weight: bold;")

    def _add_paths(self, paths: list[Path]) -> None:
        added = 0
        for p in paths:
            if not p.exists():
                continue
            if p.suffix.lower() not in SUPPORTED_MEDIA_EXTENSIONS:
                continue
            if p not in self._queue:
                self._queue.append(p)
                tag = "🎬 영상" if p.suffix.lower() in {".mp4", ".mkv", ".avi", ".mov", ".webm"} else "🎵 음원"
                self.file_list.addItem(f"{tag}  {p.name}   ({p.parent})")
                added += 1
        if added:
            self.status_lbl.setText(f"{added}개 파일 추가됨 (총 {len(self._queue)}곡 대기 중)")

    def _pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "MR 추출할 음원/영상 파일 선택",
            "",
            "미디어 파일 (*.mp3 *.mp4 *.wav *.m4a *.flac *.ogg *.mkv *.mov *.avi *.webm);;MP3/MP4 (*.mp3 *.mp4);;모든 파일 (*.*)",
        )
        if paths:
            self._add_paths([Path(x) for x in paths])

    def _remove_selected(self) -> None:
        row = self.file_list.currentRow()
        if 0 <= row < len(self._queue):
            self._queue.pop(row)
            self.file_list.takeItem(row)

    def _clear_queue(self) -> None:
        self._queue.clear()
        self.file_list.clear()
        self.status_lbl.setText("대기 목록을 비웠습니다.")

    def _pick_lyrics_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "가사 자막 파일 선택", "", "자막/가사 파일 (*.srt *.lrc);;모든 파일 (*.*)"
        )
        if path:
            self.lyrics_file_edit.setText(path)

    def _pick_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "MR 저장 폴더 선택", self.out_dir_edit.text().strip() or str(EXPORTS_DIR))
        if folder:
            self.out_dir_edit.setText(folder)

    def _set_busy(self, busy: bool) -> None:
        self.btn_start.setEnabled(not busy)
        self.btn_add.setEnabled(not busy)
        self.btn_remove.setEnabled(not busy)
        self.btn_clear.setEnabled(not busy)

    def _start_extraction(self) -> None:
        if not self._queue:
            QMessageBox.information(self, "파일 필요", "먼저 MR을 추출할 MP3 또는 MP4 파일을 추가해 주세요.")
            return
        out_dir = Path(self.out_dir_edit.text().strip() or str(EXPORTS_DIR))
        out_dir.mkdir(parents=True, exist_ok=True)
        self._set_busy(True)
        self.progress_bar.setValue(0)
        self.status_lbl.setText("MR 추출 작업을 시작합니다...")

        self._worker = _BatchExtractWorker(
            list(self._queue),
            out_dir,
            mode=str(self.mode_combo.currentData() or "mr_only"),
            model_name=str(self.model_combo.currentData() or "htdemucs"),
            output_format=str(self.format_combo.currentData() or "mp3"),
            semitones=int(self.key_spin.value()),
            add_lyrics_subtitles=self.cb_lyrics.isChecked(),
            custom_lyrics_path=self.lyrics_file_edit.text().strip(),
            lyrics_language=str(self.lang_combo.currentData() or "ko"),
            parent=self,
        )
        self._worker.status.connect(self.status_lbl.setText)
        self._worker.progress.connect(lambda c, t: self.progress_bar.setValue(int(100 * c / max(1, t))))
        self._worker.file_done.connect(self._on_file_done)
        self._worker.finished_all.connect(self._on_all_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_file_done(self, res: ExtractionResult) -> None:
        self._results.append(res)
        self.result_list.addItem(f"🎹 {res.mr_path.name}")
        if res.vocals_path and res.vocals_path.exists():
            self.result_list.addItem(f"🎤 {res.vocals_path.name}")
        if res.karaoke_video_path and res.karaoke_video_path.exists():
            self.result_list.addItem(f"🎬 {res.karaoke_video_path.name}")
        if res.lyrics_srt_path and res.lyrics_srt_path.exists():
            self.result_list.addItem(f"📝 {res.lyrics_srt_path.name}")
        # 2번 녹음 탭에 최신 MR과 가사 자막을 자동 연결
        self._load_into_record_tab(res.mr_path, res.lyrics_srt_path)

    def _on_all_done(self, results: list) -> None:
        self._set_busy(False)
        self.status_lbl.setText(f"✅ 총 {len(results)}곡 MR 추출 완료! 저장 폴더: {self.out_dir_edit.text().strip()}")
        QMessageBox.information(
            self,
            "MR 추출 완료",
            f"총 {len(results)}곡의 MR(반주) 추출을 완료했습니다!\n\n"
            f"저장 위치: {self.out_dir_edit.text().strip()}\n"
            "2번 [🎙 반주 들으며 노래 녹음] 탭에서 바로 노래를 녹음해 보세요!",
        )

    def _on_failed(self, err: str) -> None:
        self._set_busy(False)
        self.status_lbl.setText(f"오류: {err.splitlines()[-1] if err else '알 수 없는 오류'}")
        QMessageBox.critical(self, "MR 추출 오류", err)

    def _selected_result_path(self) -> Path | None:
        item = self.result_list.currentItem()
        if item is None:
            return None
        name = item.text().split(" ", 1)[-1].strip()
        cand = Path(self.out_dir_edit.text().strip() or str(EXPORTS_DIR)) / name
        return cand if cand.exists() else None

    def _play_selected_result(self) -> None:
        p = self._selected_result_path()
        if p is None:
            QMessageBox.information(self, "파일 선택", "재생할 완성 결과물을 먼저 선택해 주세요.")
            return
        os.startfile(str(p))

    def _send_selected_to_record_tab(self) -> None:
        p = self._selected_result_path()
        if p and p.suffix.lower() in {".mp3", ".wav", ".m4a"}:
            srt_cand = p.parent / f"{p.stem.replace('_MR', '')}_가사.srt"
            self._load_into_record_tab(p, srt_cand if srt_cand.exists() else None)
        elif self._results:
            last = self._results[-1]
            self._load_into_record_tab(last.mr_path, last.lyrics_srt_path)
        self.tabs.setCurrentIndex(1)

    def _open_output_dir(self) -> None:
        out_dir = Path(self.out_dir_edit.text().strip() or str(EXPORTS_DIR))
        out_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(out_dir))

    # ------------------------------------------------------------------
    # 탭 2 동작 (반주 재생 + 마이크 동시 녹음 + 실시간 가사 + 에코 믹싱)
    # ------------------------------------------------------------------
    def _load_into_record_tab(self, mr_path: Path | None, srt_path: Path | None = None) -> None:
        if mr_path and mr_path.exists():
            self.rec_mr_edit.setText(str(mr_path))
        if srt_path and srt_path.exists():
            self.rec_srt_edit.setText(str(srt_path))
            self._srt_entries = parse_srt_entries(srt_path)
            if self._srt_entries:
                self.lyric_board.setText(f"♪ 가사 준비 완료 ({len(self._srt_entries)}줄) — 녹음을 시작하세요 ♪")
                self.lyric_next_lbl.setText(f"첫 가사: {self._srt_entries[0][2]}")

    def _reload_microphones(self) -> None:
        self.mic_combo.clear()
        self._audio_devices = list(QMediaDevices.audioInputs())
        if not self._audio_devices:
            self.mic_combo.addItem("(감지된 마이크 없음 — 마이크를 연결해 주세요)", -1)
            return
        for idx, dev in enumerate(self._audio_devices):
            self.mic_combo.addItem(f"🎙 {dev.description()}", idx)

    def _pick_rec_mr(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "MR 반주 파일 선택", str(EXPORTS_DIR), "오디오 파일 (*.mp3 *.wav *.m4a *.flac);;모든 파일 (*.*)"
        )
        if path:
            p = Path(path)
            srt_cand = p.parent / f"{p.stem.replace('_MR', '')}_가사.srt"
            self._load_into_record_tab(p, srt_cand if srt_cand.exists() else None)

    def _pick_rec_srt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "가사 자막 파일 선택", str(EXPORTS_DIR), "SRT 자막 (*.srt);;모든 파일 (*.*)"
        )
        if path:
            self._load_into_record_tab(None, Path(path))

    def _prepare_mr_player(self) -> Path | None:
        mr_str = self.rec_mr_edit.text().strip()
        if not mr_str or not Path(mr_str).exists():
            QMessageBox.information(self, "MR 반주 필요", "먼저 재생할 MR 반주 파일(.mp3/.wav)을 선택해 주세요.")
            return None
        mr_p = Path(mr_str)
        srt_str = self.rec_srt_edit.text().strip()
        self._srt_entries = parse_srt_entries(srt_str) if (srt_str and Path(srt_str).exists()) else []
        self._player.setSource(QUrl.fromLocalFile(str(mr_p.resolve())))
        self._audio_out.setVolume(self.mr_vol_slider.value() / 100.0)
        return mr_p

    def _preview_mr_only(self) -> None:
        if self._prepare_mr_player() is None:
            return
        self._is_recording = False
        self._player.play()
        self.btn_rec_stop.setEnabled(True)
        self.rec_status_lbl.setText("🎧 반주 미리 듣기 중... (녹음은 되지 않습니다)")

    def _start_recording(self) -> None:
        mr_p = self._prepare_mr_player()
        if mr_p is None:
            return
        mic_idx = int(self.mic_combo.currentData() if self.mic_combo.currentData() is not None else -1)
        if mic_idx < 0 or mic_idx >= len(self._audio_devices):
            QMessageBox.warning(self, "마이크 필요", "녹음할 마이크 장치가 감지되지 않았습니다. 마이크를 연결한 뒤 [새로고침]을 눌러주세요.")
            return

        dev = self._audio_devices[mic_idx]
        self._audio_input = QAudioInput(dev, self)
        self._capture_session.setAudioInput(self._audio_input)

        fmt = QMediaFormat()
        fmt.setFileFormat(QMediaFormat.FileFormat.Wave)
        fmt.setAudioCodec(QMediaFormat.AudioCodec.Wave)
        self._recorder.setMediaFormat(fmt)
        self._recorder.setQuality(QMediaRecorder.Quality.HighQuality)

        RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        rec_file = RECORDINGS_DIR / f"vocal_{sanitize_stem(mr_p.stem)}_{stamp}.wav"
        self._recorded_vocal_path = rec_file
        self._recorder.setOutputLocation(QUrl.fromLocalFile(str(rec_file.resolve())))

        self._is_recording = True
        self.btn_rec_start.setEnabled(False)
        self.btn_preview_mr.setEnabled(False)
        self.btn_rec_stop.setEnabled(True)
        self.rec_status_lbl.setText(f"🔴 녹음 중... 반주에 맞춰 노래해 주세요! ({rec_file.name})")

        self._recorder.record()
        self._player.play()

    def _stop_recording_or_playback(self) -> None:
        self._player.stop()
        if self._is_recording:
            self._recorder.stop()
            self._is_recording = False
            self.rec_status_lbl.setText(
                f"✅ 녹음 완료! 이제 아래에서 에코와 볼륨을 조절하고 [💾 반주 + 내 목소리 합본 저장]을 누르세요."
            )
        else:
            self.rec_status_lbl.setText("재생 정지됨.")
        self.btn_rec_start.setEnabled(True)
        self.btn_preview_mr.setEnabled(True)
        self.btn_rec_stop.setEnabled(False)

    def _on_playback_state_changed(self, state) -> None:
        if state == QMediaPlayer.PlaybackState.StoppedState and self._is_recording:
            self._stop_recording_or_playback()

    def _on_player_duration(self, duration_ms: int) -> None:
        self.rec_slider.setRange(0, max(1, duration_ms))
        self.rec_time_lbl.setText(f"{_fmt_ms(self._player.position())} / {_fmt_ms(duration_ms)}")

    def _on_player_position(self, pos_ms: int) -> None:
        if not self.rec_slider.isSliderDown():
            self.rec_slider.setValue(pos_ms)
        self.rec_time_lbl.setText(f"{_fmt_ms(pos_ms)} / {_fmt_ms(self._player.duration())}")
        if not self._srt_entries:
            return
        sec = pos_ms / 1000.0
        cur_txt = ""
        next_txt = ""
        for idx, (st, en, txt) in enumerate(self._srt_entries):
            if st <= sec <= en:
                cur_txt = txt
                if idx + 1 < len(self._srt_entries):
                    next_txt = self._srt_entries[idx + 1][2].replace("\n", " ")
                break
            if sec < st:
                next_txt = txt.replace("\n", " ")
                break
        if cur_txt:
            self.lyric_board.setText(cur_txt)
        self.lyric_next_lbl.setText(f"다음 가사: {next_txt}" if next_txt else "")

    def _seek_player(self, pos_ms: int) -> None:
        if not self._is_recording:
            self._player.setPosition(pos_ms)

    def _mix_and_save_song(self) -> None:
        mr_str = self.rec_mr_edit.text().strip()
        if not mr_str or not Path(mr_str).exists():
            QMessageBox.information(self, "MR 필요", "MR 반주 파일을 먼저 선택해 주세요.")
            return
        voc_p = self._recorded_vocal_path
        if voc_p is None or not voc_p.exists():
            # 녹음된 파일이 없으면 기존 녹음 파일을 직접 선택할 수 있게 허용
            picked, _ = QFileDialog.getOpenFileName(
                self, "녹음된 목소리 파일 선택", str(RECORDINGS_DIR), "오디오 파일 (*.wav *.mp3 *.m4a);;모든 파일 (*.*)"
            )
            if not picked:
                return
            voc_p = Path(picked)
            self._recorded_vocal_path = voc_p

        mr_p = Path(mr_str)
        base_name = sanitize_stem(mr_p.stem.replace("_MR", ""))
        default_out = EXPORTS_DIR / f"{base_name}_내노래.mp3"
        save_path, _ = QFileDialog.getSaveFileName(
            self, "완성곡 저장", str(default_out), "MP3 고음질 (*.mp3);;WAV 무손실 (*.wav)"
        )
        if not save_path:
            return

        out_p = Path(save_path)
        fmt = "wav" if out_p.suffix.lower() == ".wav" else "mp3"
        self.btn_mix_save.setEnabled(False)
        self.rec_status_lbl.setText("🎛 반주 + 내 목소리 + 에코 효과를 믹싱하는 중...")

        self._mix_worker = _MixWorker(
            mr_p,
            voc_p,
            out_p,
            mr_volume=self.mr_vol_slider.value() / 100.0,
            vocal_volume=self.voc_vol_slider.value() / 100.0,
            echo_preset=str(self.echo_combo.currentData() or "soft_room"),
            vocal_offset_ms=int(self.sync_spin.value()),
            output_format=fmt,
            parent=self,
        )
        self._mix_worker.finished_mix.connect(self._on_mix_done)
        self._mix_worker.failed.connect(self._on_mix_failed)
        self._mix_worker.start()

    def _on_mix_done(self, saved: Path) -> None:
        self.btn_mix_save.setEnabled(True)
        self._last_mixed_path = saved
        self.btn_play_mixed.setEnabled(True)
        self.rec_status_lbl.setText(f"✅ 완성곡 저장 완료: {saved.name}")
        QMessageBox.information(self, "믹싱 완료", f"반주와 내 목소리를 합쳐 저장했습니다!\n\n{saved}")

    def _on_mix_failed(self, err: str) -> None:
        self.btn_mix_save.setEnabled(True)
        self.rec_status_lbl.setText(f"믹싱 오류: {err}")
        QMessageBox.critical(self, "믹싱 오류", err)

    def _play_last_mixed(self) -> None:
        if self._last_mixed_path and self._last_mixed_path.exists():
            os.startfile(str(self._last_mixed_path))

    # ------------------------------------------------------------------
    # 드래그 앤 드롭
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls()]
        if self.tabs.currentIndex() == 1 and paths:
            for p in paths:
                if p.suffix.lower() == ".srt":
                    self._load_into_record_tab(None, p)
                elif p.suffix.lower() in {".mp3", ".wav", ".m4a", ".flac"}:
                    self._load_into_record_tab(p, None)
            return
        self._add_paths(paths)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("MR Studio")
    win = MrExtractorWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
