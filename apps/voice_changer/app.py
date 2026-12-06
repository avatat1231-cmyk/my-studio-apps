"""PySide6 기반 48kHz RVC 내 목소리 스튜디오 (Voice Studio)."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apps.voice_changer.auto_dub import (
    DUB_STYLE_MODES,
    auto_dub_media_to_my_voice,
    format_segments_for_editor,
    parse_segments_from_editor,
    transcribe_media_segments,
)
from apps.voice_changer.icon import ensure_icon
from apps.voice_changer.media import (
    AUDIO_EXTENSIONS,
    VIDEO_EXTENSIONS,
    download_youtube_voice_sample,
    get_audio_duration_sec,
    parse_timestamp_sec,
)
from apps.voice_changer.rvc_bridge import (
    KOREAN_MALE_VOICES,
    convert_media_with_rvc,
    get_rvc_environment_status,
    list_trained_rvc_models,
    script_to_my_voice_rvc,
    train_rvc_model,
)
from apps.voice_changer.vc_engine import (
    convert_media_voice,
    estimate_median_f0_hz,
    has_valid_voice_cache,
    rebuild_voice_profile_cache,
    select_compute_device,
)
from shared.runtime import ensure_utf8_console

SAMPLES_DIR = Path(__file__).resolve().parent / "voice_samples"
PROFILE_JSON = Path(__file__).resolve().parent / "voice_profile.json"


class _WorkerThread(QThread):
    finished_ok = Signal(object)
    failed = Signal(str)
    status = Signal(str)
    progress = Signal(int, int)
    log_line = Signal(str)

    def __init__(self, fn: Callable, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            res = self._fn(
                lambda msg: self.status.emit(msg),
                lambda cur, tot: self.progress.emit(cur, tot),
                lambda line: self.log_line.emit(line),
            )
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class VoiceChangerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Voice Studio - 48kHz 내 목소리 변환 & 강의 생성기")
        self.resize(920, 820)
        self.setAcceptDrops(True)

        icon_path = ensure_icon()
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._worker: _WorkerThread | None = None
        self._last_output: Path | None = None
        self._ref_files: list[str] = []
        self._rvc_models: list[dict] = []
        self._custom_pth_path: Path | None = None
        self._custom_index_path: Path | None = None

        self._setup_ui()
        self._apply_style()
        self._load_saved_profile()
        self._refresh_rvc_models()
        self._refresh_env_banner()

    # ------------------------------------------------------------------
    # UI 구성
    # ------------------------------------------------------------------
    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(10)
        root.setContentsMargins(14, 12, 14, 12)

        # 상단 환경 배너
        self.env_banner = QLabel("48kHz RVC 환경 확인 중...")
        self.env_banner.setStyleSheet(
            "background: #e0f2fe; color: #0c4a6e; border: 1px solid #bae6fd; "
            "border-radius: 6px; padding: 7px 12px; font-weight: 600; font-size: 12px;"
        )
        root.addWidget(self.env_banner)

        # 메인 탭 위젯
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_rvc_convert_tab(), "🎬 48kHz 내 목소리 변환 (대본 / MP4)")
        self.tabs.addTab(self._build_rvc_train_tab(), "🧠 48kHz 내 목소리 학습 (1회 설정)")
        self.tabs.addTab(self._build_knn_tab(), "⚡ 빠른 제로샷 변환 (kNN-VC)")
        root.addWidget(self.tabs, 1)

        # 하단 공용 결과/진행률 바
        footer_row = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)

        self.btn_open_result = QPushButton("결과 재생")
        self.btn_open_result.setEnabled(False)
        self.btn_open_result.clicked.connect(self._open_last_result)

        self.btn_open_folder = QPushButton("폴더 열기")
        self.btn_open_folder.setEnabled(False)
        self.btn_open_folder.clicked.connect(self._open_last_folder)

        footer_row.addWidget(self.progress_bar, 1)
        footer_row.addWidget(self.btn_open_result)
        footer_row.addWidget(self.btn_open_folder)
        root.addLayout(footer_row)

        self.status_lbl = QLabel("준비됨")
        self.status_lbl.setStyleSheet("color: #334155; font-size: 12px;")
        root.addWidget(self.status_lbl)

    def _build_rvc_convert_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        # 1) 학습된 48kHz RVC 모델 선택
        grp_model = QGroupBox("1단계. 학습된 48kHz 내 목소리 모델 선택")
        model_v = QVBoxLayout(grp_model)
        model_row = QHBoxLayout()

        self.rvc_model_combo = QComboBox()
        self.btn_refresh_models = QPushButton("새로고침")
        self.btn_refresh_models.clicked.connect(self._refresh_rvc_models)
        self.btn_pick_pth = QPushButton(".pth 직접 선택...")
        self.btn_pick_pth.clicked.connect(self._pick_custom_pth)

        model_row.addWidget(QLabel("내 목소리 모델:"))
        model_row.addWidget(self.rvc_model_combo, 1)
        model_row.addWidget(self.btn_refresh_models)
        model_row.addWidget(self.btn_pick_pth)
        model_v.addLayout(model_row)

        self.rvc_model_hint = QLabel("")
        self.rvc_model_hint.setStyleSheet("font-size: 12px; color: #475569;")
        model_v.addWidget(self.rvc_model_hint)
        layout.addWidget(grp_model)

        # 2) 변환 방식 선택 (자동 말투 전환 기본 / 기존 MP4 직접 변환 / 대본 직접 입력)
        mode_row = QHBoxLayout()
        self.rb_mode_autodub = QRadioButton("✨ MP4 자동 말투 전환 (차분한 남성 말투 + 싱크 유지 — 추천)")
        self.rb_mode_media = QRadioButton("🎬 기존 MP4 직접 변환 (원본 말투 유지)")
        self.rb_mode_script = QRadioButton("🎙 대본 직접 입력")
        self.rb_mode_autodub.setChecked(True)
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.rb_mode_autodub, 0)
        self.mode_group.addButton(self.rb_mode_media, 1)
        self.mode_group.addButton(self.rb_mode_script, 2)
        mode_row.addWidget(self.rb_mode_autodub)
        mode_row.addWidget(self.rb_mode_media)
        mode_row.addWidget(self.rb_mode_script)
        mode_row.addStretch()
        layout.addLayout(mode_row)

        self.rvc_mode_stack = QStackedWidget()
        self.rvc_mode_stack.addWidget(self._build_auto_dub_page())
        self.rvc_mode_stack.addWidget(self._build_media_rvc_page())
        self.rvc_mode_stack.addWidget(self._build_script_rvc_page())
        self.mode_group.idClicked.connect(self.rvc_mode_stack.setCurrentIndex)
        layout.addWidget(self.rvc_mode_stack, 1)

        # 공용 RVC 세부 옵션
        grp_rvc_opt = QGroupBox("공용 48kHz RVC 음질 옵션")
        opt_row = QHBoxLayout(grp_rvc_opt)

        self.rvc_index_spin = QDoubleSpinBox()
        self.rvc_index_spin.setRange(0.0, 1.0)
        self.rvc_index_spin.setSingleStep(0.05)
        self.rvc_index_spin.setValue(0.85)
        self.rvc_index_spin.setToolTip("높을수록 내 목소리 음색·말투 유사도 강화 (추천: 0.80~0.90)")

        self.rvc_protect_spin = QDoubleSpinBox()
        self.rvc_protect_spin.setRange(0.0, 0.5)
        self.rvc_protect_spin.setSingleStep(0.05)
        self.rvc_protect_spin.setValue(0.33)
        self.rvc_protect_spin.setToolTip("한국어 자음(ㅅ, ㅊ, ㅋ 등) 보호 강도 (추천: 0.33)")

        self.rvc_formant_spin = QDoubleSpinBox()
        self.rvc_formant_spin.setRange(0.70, 1.30)
        self.rvc_formant_spin.setSingleStep(0.05)
        self.rvc_formant_spin.setValue(1.00)
        self.rvc_formant_spin.setToolTip("1.00=기본, 0.90~0.95=더 굵고 깊은 울림, 1.05~1.10=더 맑고 가벼운 울림")

        self.cb_rvc_studio_eq = QCheckBox("스튜디오 EQ (-14 LUFS)")
        self.cb_rvc_studio_eq.setChecked(True)

        opt_row.addWidget(QLabel("음색 유사도(Index):"))
        opt_row.addWidget(self.rvc_index_spin)
        opt_row.addSpacing(8)
        opt_row.addWidget(QLabel("자음 보호:"))
        opt_row.addWidget(self.rvc_protect_spin)
        opt_row.addSpacing(8)
        opt_row.addWidget(QLabel("포먼트(음색):"))
        opt_row.addWidget(self.rvc_formant_spin)
        opt_row.addSpacing(8)
        opt_row.addWidget(self.cb_rvc_studio_eq)
        opt_row.addStretch()
        layout.addWidget(grp_rvc_opt)

        return tab

    def _build_auto_dub_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(8)

        grp = QGroupBox("2단계. 원본 MP4 → 차분한 남성 말투 자동 전환 + 48kHz 내 목소리 (드래그 가능)")
        g_layout = QVBoxLayout(grp)

        form = QFormLayout()
        src_row = QHBoxLayout()
        self.dub_src_input = QLineEdit()
        self.dub_src_input.setPlaceholderText("원본 MP4 동영상 선택 (여성 AI 음성도 차분한 남성 강의 말투로 자동 전환)")
        btn_src = QPushButton("파일 선택...")
        btn_src.clicked.connect(self._pick_source_media)
        src_row.addWidget(self.dub_src_input, 1)
        src_row.addWidget(btn_src)
        form.addRow("원본 파일:", src_row)

        out_row = QHBoxLayout()
        self.dub_out_input = QLineEdit()
        self.dub_out_input.setPlaceholderText("자동 생성 (<원본파일>_남성말투_내목소리.mp4)")
        btn_out = QPushButton("저장 위치...")
        btn_out.clicked.connect(self._pick_dub_output_media)
        out_row.addWidget(self.dub_out_input, 1)
        out_row.addWidget(btn_out)
        form.addRow("저장 파일:", out_row)

        opt_row = QHBoxLayout()
        self.dub_voice_combo = QComboBox()
        for voice_id, label in KOREAN_MALE_VOICES:
            self.dub_voice_combo.addItem(label, voice_id)

        self.dub_whisper_combo = QComboBox()
        self.dub_whisper_combo.addItem("Whisper-small (빠르고 정확 — 추천)", "small")
        self.dub_whisper_combo.addItem("Whisper-medium (문학 용어 최고 정확도)", "medium")

        self.dub_pitch_combo = QComboBox()
        self.dub_pitch_combo.addItem("자동 (내 실제 톤 맞춤 — 추천)", "auto")
        self.dub_pitch_combo.addItem("0 반음", "0")
        self.dub_pitch_combo.addItem("+2 반음", "2")
        self.dub_pitch_combo.addItem("+3 반음", "3")
        self.dub_pitch_combo.addItem("+4 반음", "4")
        self.dub_pitch_combo.addItem("-2 반음", "-2")

        opt_row.addWidget(QLabel("남성 말투:"))
        opt_row.addWidget(self.dub_voice_combo, 1)
        opt_row.addWidget(QLabel("인식:"))
        opt_row.addWidget(self.dub_whisper_combo)
        opt_row.addWidget(QLabel("피치:"))
        opt_row.addWidget(self.dub_pitch_combo)
        form.addRow("전환 설정:", opt_row)

        # 방법 1 (강약·리듬·속도 습관 이식 + RVC) vs 방법 2 (F5-TTS 제로샷 말투 복제) vs 기존 방식 선택
        style_row = QHBoxLayout()
        self.dub_style_combo = QComboBox()
        for mode_id, mode_lbl in DUB_STYLE_MODES:
            self.dub_style_combo.addItem(mode_lbl, mode_id)
        self.dub_style_combo.setToolTip(
            "• 방법 1: 내 목소리 원본에서 강약·말속도·어미 여운 습관을 추출해 반영 + 48kHz RVC\n"
            "• 방법 2: F5-TTS 제로샷 복제로 내 목소리 원본 파일의 말투·억양을 직접 모사\n"
            "• 기존 방식: 표준 성우(Edge-TTS) + 48kHz RVC"
        )
        style_row.addWidget(self.dub_style_combo, 1)
        self.cb_dub_smooth_flow = QCheckBox("오디오 전용 연속 이어붙이기 (자막 싱크 무시)")
        self.cb_dub_smooth_flow.setChecked(False)
        self.cb_dub_smooth_flow.setToolTip(
            "기본 해제(추천): 화면·자막 싱크를 100% 고정한 상태에서 문장별 말속도를 슬롯에 맞춰 정적을 최소화합니다.\n"
            "체크 시: 자막/화면 싱크를 무시하고 문장 사이를 0.2초 간격으로 붙입니다 (음성 파일 전용)."
        )
        style_row.addWidget(self.cb_dub_smooth_flow)
        form.addRow("말투·리듬 엔진:", style_row)

        ref_row = QHBoxLayout()
        self.dub_ref_voice_input = QLineEdit()
        self.dub_ref_voice_input.setPlaceholderText("(선택) 내 목소리 원본 파일/폴더 — 비워두면 학습된 my_voice 샘플 자동 사용")
        btn_pick_ref = QPushButton("원본 음성...")
        btn_pick_ref.clicked.connect(self._pick_dub_ref_voice)
        ref_row.addWidget(self.dub_ref_voice_input, 1)
        ref_row.addWidget(btn_pick_ref)
        form.addRow("습관 원본 음성:", ref_row)

        g_layout.addLayout(form)

        # 선택적 대본 검수 영역 (문학 용어 오타 수정용)
        edit_hdr = QHBoxLayout()
        self.btn_dub_extract_script = QPushButton("📝 대본 먼저 자동 추출 (오타 확인/수정용)")
        self.btn_dub_extract_script.setToolTip(
            "원본 MP4의 문장과 시간을 먼저 추출합니다. 문학 작품명·고어 오타만 고친 뒤 아래 변환 버튼을 누르면 수정본이 반영됩니다."
        )
        self.btn_dub_extract_script.clicked.connect(self._start_dub_transcribe)
        btn_clear_dub = QPushButton("비우기")
        btn_clear_dub.clicked.connect(lambda: self.dub_script_edit.clear())
        tip_lbl = QLabel("※ 비워두고 바로 변환을 누르면 자동 인식 → 남성 말투 → 48kHz 내 목소리까지 한 번에 실행됩니다.")
        tip_lbl.setStyleSheet("color: #475569; font-size: 11px;")
        edit_hdr.addWidget(self.btn_dub_extract_script)
        edit_hdr.addWidget(btn_clear_dub)
        edit_hdr.addWidget(tip_lbl, 1)
        g_layout.addLayout(edit_hdr)

        self.dub_script_edit = QPlainTextEdit()
        self.dub_script_edit.setPlaceholderText(
            "(선택) [대본 먼저 자동 추출]을 누르면 [00:00.20 - 00:04.80] 형식으로 타임스탬프 대본이 표시됩니다.\n"
            "오타가 있는 단어만 수정한 뒤 변환 버튼을 누르시면 자막 싱크를 유지하며 수정된 대사로 변환됩니다."
        )
        self.dub_script_edit.setMaximumHeight(115)
        g_layout.addWidget(self.dub_script_edit)

        v.addWidget(grp)

        btn_row = QHBoxLayout()
        self.btn_dub_preview = QPushButton("▶ 15초 미리보기 (자동 말투 전환)")
        self.btn_dub_preview.setStyleSheet(
            "background: #0f766e; color: #ffffff; font-weight: bold; padding: 10px 16px; border-radius: 6px;"
        )
        self.btn_dub_preview.clicked.connect(lambda: self._start_auto_dub(preview_sec=15.0))

        self.btn_dub_convert = QPushButton("✨ 전체 MP4 자동 말투 전환 + 48kHz 내 목소리")
        self.btn_dub_convert.setStyleSheet(
            "background: #2563eb; color: #ffffff; font-weight: bold; padding: 10px 22px; border-radius: 6px; font-size: 14px;"
        )
        self.btn_dub_convert.clicked.connect(lambda: self._start_auto_dub(preview_sec=None))

        btn_row.addWidget(self.btn_dub_preview)
        btn_row.addWidget(self.btn_dub_convert, 1)
        v.addLayout(btn_row)
        return page

    def _build_script_rvc_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)

        grp = QGroupBox("2단계. 강의 대본 입력 및 남성 성우 설정")
        g_layout = QVBoxLayout(grp)

        top_row = QHBoxLayout()
        self.tts_voice_combo = QComboBox()
        for voice_id, label in KOREAN_MALE_VOICES:
            self.tts_voice_combo.addItem(label, voice_id)

        self.tts_rate_combo = QComboBox()
        self.tts_rate_combo.addItem("보통 속도 (+0%)", "+0%")
        self.tts_rate_combo.addItem("조금 느리게 (-8%)", "-8%")
        self.tts_rate_combo.addItem("조금 빠르게 (+8%)", "+8%")
        self.tts_rate_combo.addItem("빠르게 · 숏츠 추천 (+14%)", "+14%")

        btn_load_txt = QPushButton("대본 파일(.txt) 열기...")
        btn_load_txt.clicked.connect(self._load_script_txt)

        top_row.addWidget(QLabel("기초 남성 성우:"))
        top_row.addWidget(self.tts_voice_combo, 1)
        top_row.addWidget(QLabel("말하기 속도:"))
        top_row.addWidget(self.tts_rate_combo)
        top_row.addWidget(btn_load_txt)
        g_layout.addLayout(top_row)

        self.script_edit = QPlainTextEdit()
        self.script_edit.setPlaceholderText(
            "여기에 강의 대본을 붙여넣으세요.\n"
            "예) 안녕하세요, 숨마국어입니다. 오늘은 떠나는 님을 붙잡는 애절한 노래, 출인가를 함께 살펴보겠습니다."
        )
        self.script_edit.setMinimumHeight(130)
        g_layout.addWidget(self.script_edit, 1)

        form = QFormLayout()
        bg_row = QHBoxLayout()
        self.script_bg_mp4 = QLineEdit()
        self.script_bg_mp4.setPlaceholderText("(선택) 배경 MP4를 지정하면 오디오만 새 내 목소리로 교체합니다")
        btn_bg = QPushButton("배경 MP4 선택...")
        btn_bg.clicked.connect(self._pick_script_bg_mp4)
        bg_row.addWidget(self.script_bg_mp4, 1)
        bg_row.addWidget(btn_bg)
        form.addRow("배경 MP4 (선택):", bg_row)

        out_row = QHBoxLayout()
        self.script_out_input = QLineEdit()
        self.script_out_input.setPlaceholderText("비워두면 바탕화면/작업폴더에 자동 저장 (.wav 또는 .mp4)")
        btn_out = QPushButton("저장 위치...")
        btn_out.clicked.connect(self._pick_script_output)
        out_row.addWidget(self.script_out_input, 1)
        out_row.addWidget(btn_out)
        form.addRow("저장 파일:", out_row)
        g_layout.addLayout(form)

        self.btn_run_script_rvc = QPushButton("🎙 대본을 48kHz 내 목소리로 생성")
        self.btn_run_script_rvc.setStyleSheet(
            "background: #2563eb; color: #ffffff; font-weight: bold; padding: 11px 22px; border-radius: 6px; font-size: 14px;"
        )
        self.btn_run_script_rvc.clicked.connect(self._start_script_rvc)
        g_layout.addWidget(self.btn_run_script_rvc)

        v.addWidget(grp)
        return page

    def _build_media_rvc_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)

        grp = QGroupBox("2단계. 목소리를 바꿀 기존 MP4 / 오디오 (창으로 드래그 가능)")
        form = QFormLayout(grp)

        src_row = QHBoxLayout()
        self.rvc_src_input = QLineEdit()
        self.rvc_src_input.setPlaceholderText("변환할 MP4 동영상 또는 WAV/MP3 파일 선택")
        btn_src = QPushButton("파일 선택...")
        btn_src.clicked.connect(self._pick_source_media)
        src_row.addWidget(self.rvc_src_input, 1)
        src_row.addWidget(btn_src)
        form.addRow("원본 파일:", src_row)

        out_row = QHBoxLayout()
        self.rvc_out_input = QLineEdit()
        self.rvc_out_input.setPlaceholderText("자동 생성 (<원본파일>_내목소리_48k.mp4)")
        btn_out = QPushButton("저장 위치...")
        btn_out.clicked.connect(self._pick_rvc_output_media)
        out_row.addWidget(self.rvc_out_input, 1)
        out_row.addWidget(btn_out)
        form.addRow("저장 파일:", out_row)

        pitch_row = QHBoxLayout()
        self.rvc_pitch_combo = QComboBox()
        self.rvc_pitch_combo.addItem("자동 (내 실제 목소리 음높이에 자동 맞춤 — 추천)", "auto")
        self.rvc_pitch_combo.addItem("-5 반음 (여성 원본 → 내 목소리 표준 추천)", "-5")
        self.rvc_pitch_combo.addItem("-4 반음 (약간 밝게)", "-4")
        self.rvc_pitch_combo.addItem("-6 반음 (약간 묵직하게)", "-6")
        self.rvc_pitch_combo.addItem("-3 반음", "-3")
        self.rvc_pitch_combo.addItem("-7 반음", "-7")
        self.rvc_pitch_combo.addItem("-8 반음 (저음 강조)", "-8")
        self.rvc_pitch_combo.addItem("-10 반음", "-10")
        self.rvc_pitch_combo.addItem("0 반음 (남성 원본 그대로)", "0")
        self.rvc_pitch_combo.addItem("+2 반음 (남성 저음 원본을 내 톤으로)", "2")
        self.cb_rvc_remove_breath = QCheckBox("들숨(숨소리) 자동 정리 (VAD)")
        self.cb_rvc_remove_breath.setChecked(True)
        pitch_row.addWidget(self.rvc_pitch_combo, 1)
        pitch_row.addWidget(self.cb_rvc_remove_breath)
        form.addRow("피치 보정:", pitch_row)

        v.addWidget(grp)

        btn_row = QHBoxLayout()
        self.btn_rvc_preview = QPushButton("▶ 15초 미리보기 변환 (48kHz)")
        self.btn_rvc_preview.setStyleSheet(
            "background: #0f766e; color: #ffffff; font-weight: bold; padding: 10px 18px; border-radius: 6px;"
        )
        self.btn_rvc_preview.clicked.connect(lambda: self._start_media_rvc(preview_sec=15.0))

        self.btn_rvc_convert = QPushButton("🎬 전체 MP4 48kHz 내 목소리로 변환")
        self.btn_rvc_convert.setStyleSheet(
            "background: #2563eb; color: #ffffff; font-weight: bold; padding: 10px 22px; border-radius: 6px; font-size: 14px;"
        )
        self.btn_rvc_convert.clicked.connect(lambda: self._start_media_rvc(preview_sec=None))

        btn_row.addWidget(self.btn_rvc_preview)
        btn_row.addWidget(self.btn_rvc_convert, 1)
        v.addLayout(btn_row)
        v.addStretch()
        return page

    def _build_rvc_train_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        guide = QLabel(
            "※ 과거 내 유튜브 강의 영상 또는 깨끗한 녹음 파일(총 10~20분 권장, 배경음악 없는 구간)을 추가한 뒤\n"
            "   1회 학습해 두면, 이후부터 48kHz 스튜디오급 내 목소리 모델(.pth)을 계속 사용할 수 있습니다."
        )
        guide.setStyleSheet("color: #334155; font-size: 12px; padding: 2px 4px;")
        layout.addWidget(guide)

        # 학습 데이터 등록
        grp_data = QGroupBox("1단계. 내 목소리 학습용 과거 강의 영상 / 녹음 파일 등록")
        d_layout = QVBoxLayout(grp_data)

        yt_row = QHBoxLayout()
        self.train_yt_url = QLineEdit()
        self.train_yt_url.setPlaceholderText("과거 내 유튜브 강의 URL 붙여넣기")
        self.train_yt_start = QLineEdit("00:10")
        self.train_yt_start.setFixedWidth(60)
        self.train_yt_end = QLineEdit("05:10")
        self.train_yt_end.setFixedWidth(60)
        self.btn_train_yt = QPushButton("유튜브에서 48kHz 추출")
        self.btn_train_yt.clicked.connect(lambda: self._extract_from_youtube(sample_rate=48000, from_train_tab=True))
        yt_row.addWidget(QLabel("유튜브:"))
        yt_row.addWidget(self.train_yt_url, 1)
        yt_row.addWidget(QLabel("구간:"))
        yt_row.addWidget(self.train_yt_start)
        yt_row.addWidget(QLabel("~"))
        yt_row.addWidget(self.train_yt_end)
        yt_row.addWidget(self.btn_train_yt)
        d_layout.addLayout(yt_row)

        self.train_ref_list = QListWidget()
        self.train_ref_list.setMaximumHeight(140)
        d_layout.addWidget(self.train_ref_list)

        btn_row = QHBoxLayout()
        btn_add = QPushButton("로컬 강의 MP4 / WAV 추가...")
        btn_add.clicked.connect(self._add_local_ref_files)
        btn_del = QPushButton("선택 파일 제거")
        btn_del.clicked.connect(self._remove_selected_train_ref)
        btn_row.addWidget(btn_add)
        btn_row.addWidget(btn_del)
        btn_row.addStretch()
        d_layout.addLayout(btn_row)
        layout.addWidget(grp_data)

        # 학습 설정
        grp_cfg = QGroupBox("2단계. 48kHz 모델 학습 설정 (RTX 5060 Ti GPU 가속)")
        cfg_row = QHBoxLayout(grp_cfg)

        self.train_model_name = QLineEdit("my_voice")
        self.train_model_name.setFixedWidth(150)
        self.train_epochs_spin = QSpinBox()
        self.train_epochs_spin.setRange(50, 500)
        self.train_epochs_spin.setSingleStep(25)
        self.train_epochs_spin.setValue(150)
        self.train_epochs_spin.setToolTip("15~20분 데이터 기준 150~200 에포크 추천 (RTX 5060 Ti 약 10~15분)")

        self.train_batch_spin = QSpinBox()
        self.train_batch_spin.setRange(2, 16)
        self.train_batch_spin.setValue(8)

        cfg_row.addWidget(QLabel("모델 이름(영문):"))
        cfg_row.addWidget(self.train_model_name)
        cfg_row.addSpacing(12)
        cfg_row.addWidget(QLabel("학습 에포크:"))
        cfg_row.addWidget(self.train_epochs_spin)
        cfg_row.addSpacing(12)
        cfg_row.addWidget(QLabel("배치 크기:"))
        cfg_row.addWidget(self.train_batch_spin)
        cfg_row.addStretch()
        layout.addWidget(grp_cfg)

        self.btn_start_train = QPushButton("🚀 48kHz 내 목소리 모델 학습 시작 (1회 완료 후 영구 사용)")
        self.btn_start_train.setStyleSheet(
            "background: #7c3aed; color: #ffffff; font-weight: bold; padding: 11px 20px; border-radius: 6px; font-size: 14px;"
        )
        self.btn_start_train.clicked.connect(self._start_rvc_training)
        layout.addWidget(self.btn_start_train)

        self.train_log = QPlainTextEdit()
        self.train_log.setReadOnly(True)
        self.train_log.setPlaceholderText("학습을 시작하면 실시간 진행 로그가 여기에 표시됩니다...")
        self.train_log.setStyleSheet(
            "background: #0f172a; color: #e2e8f0; font-family: Consolas, monospace; font-size: 11px; border-radius: 6px; padding: 6px;"
        )
        layout.addWidget(self.train_log, 1)

        return tab

    def _build_knn_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        grp_ref = QGroupBox("1단계. 내 목소리 샘플 (제로샷 캐시)")
        ref_layout = QVBoxLayout(grp_ref)

        yt_row = QHBoxLayout()
        self.yt_url_input = QLineEdit()
        self.yt_url_input.setPlaceholderText("과거 내 유튜브 영상 URL 붙여넣기")
        self.yt_start_input = QLineEdit("00:10")
        self.yt_start_input.setFixedWidth(60)
        self.yt_end_input = QLineEdit("02:10")
        self.yt_end_input.setFixedWidth(60)
        self.btn_yt_extract = QPushButton("유튜브에서 추출")
        self.btn_yt_extract.clicked.connect(lambda: self._extract_from_youtube(sample_rate=16000, from_train_tab=False))
        yt_row.addWidget(QLabel("유튜브:"))
        yt_row.addWidget(self.yt_url_input, 1)
        yt_row.addWidget(QLabel("구간:"))
        yt_row.addWidget(self.yt_start_input)
        yt_row.addWidget(QLabel("~"))
        yt_row.addWidget(self.yt_end_input)
        yt_row.addWidget(self.btn_yt_extract)
        ref_layout.addLayout(yt_row)

        self.ref_list = QListWidget()
        self.ref_list.setMaximumHeight(110)
        ref_layout.addWidget(self.ref_list)

        ref_btns = QHBoxLayout()
        btn_add_ref = QPushButton("로컬 파일 추가...")
        btn_add_ref.clicked.connect(self._add_local_ref_files)
        btn_del_ref = QPushButton("선택 샘플 제거")
        btn_del_ref.clicked.connect(self._remove_selected_ref)
        self.btn_build_cache = QPushButton("프로필 미리 학습(캐시 생성)")
        self.btn_build_cache.clicked.connect(self._build_profile_cache_now)
        ref_btns.addWidget(btn_add_ref)
        ref_btns.addWidget(btn_del_ref)
        ref_btns.addWidget(self.btn_build_cache)
        ref_btns.addStretch()
        ref_layout.addLayout(ref_btns)

        self.cache_status_lbl = QLabel("")
        self.cache_status_lbl.setStyleSheet("font-size: 12px; color: #475569;")
        ref_layout.addWidget(self.cache_status_lbl)
        layout.addWidget(grp_ref)

        grp_src = QGroupBox("2단계. 원본 MP4 / 오디오 및 옵션")
        src_form = QFormLayout(grp_src)

        src_row = QHBoxLayout()
        self.src_input = QLineEdit()
        self.src_input.setPlaceholderText("원본 MP4 동영상 또는 WAV/MP3 선택")
        btn_src = QPushButton("파일 선택...")
        btn_src.clicked.connect(self._pick_source_media)
        src_row.addWidget(self.src_input, 1)
        src_row.addWidget(btn_src)
        src_form.addRow("원본 파일:", src_row)

        out_row = QHBoxLayout()
        self.out_input = QLineEdit()
        self.out_input.setPlaceholderText("자동 생성 (<원본파일>_내목소리.mp4)")
        btn_out = QPushButton("저장 위치...")
        btn_out.clicked.connect(self._pick_output_media)
        out_row.addWidget(self.out_input, 1)
        out_row.addWidget(btn_out)
        src_form.addRow("저장 파일:", out_row)

        self.engine_combo = QComboBox()
        self.engine_combo.addItem("AI 제로샷 변환 (kNN-VC · 16kHz)", "knn_vc")
        self.engine_combo.addItem("고속 피치 보정 (원본 톤만 빠르게 맞추기)", "fast_pitch")
        src_form.addRow("변환 엔진:", self.engine_combo)

        opt_row = QHBoxLayout()
        self.topk_spin = QSpinBox()
        self.topk_spin.setRange(2, 12)
        self.topk_spin.setValue(6)
        self.pre_pitch_combo = QComboBox()
        self.pre_pitch_combo.addItem("자동", "auto")
        self.pre_pitch_combo.addItem("끄기", "off")
        self.pre_pitch_combo.addItem("-4 반음", "-4")
        self.pre_pitch_combo.addItem("-6 반음", "-6")
        self.cb_remove_breath = QCheckBox("숨소리 제거")
        self.cb_remove_breath.setChecked(True)
        self.cb_studio_eq = QCheckBox("스튜디오 EQ")
        self.cb_studio_eq.setChecked(True)
        opt_row.addWidget(QLabel("강도(k):"))
        opt_row.addWidget(self.topk_spin)
        opt_row.addWidget(QLabel("사전 피치:"))
        opt_row.addWidget(self.pre_pitch_combo)
        opt_row.addWidget(self.cb_remove_breath)
        opt_row.addWidget(self.cb_studio_eq)
        opt_row.addStretch()
        src_form.addRow("세부 옵션:", opt_row)
        layout.addWidget(grp_src)

        action_row = QHBoxLayout()
        self.btn_preview = QPushButton("▶ 15초 미리보기 (kNN-VC)")
        self.btn_preview.setStyleSheet(
            "background: #0f766e; color: #ffffff; font-weight: bold; padding: 9px 16px; border-radius: 6px;"
        )
        self.btn_preview.clicked.connect(lambda: self._start_knn_conversion(preview_sec=15.0))

        self.btn_convert = QPushButton("⚡ 전체 파일 제로샷 변환")
        self.btn_convert.setStyleSheet(
            "background: #475569; color: #ffffff; font-weight: bold; padding: 9px 20px; border-radius: 6px;"
        )
        self.btn_convert.clicked.connect(lambda: self._start_knn_conversion(preview_sec=None))

        action_row.addWidget(self.btn_preview)
        action_row.addWidget(self.btn_convert, 1)
        layout.addLayout(action_row)
        layout.addStretch()
        return tab

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow { background: #eef2f6; color: #0f172a; }
            QTabWidget::pane {
                border: 1px solid #cbd5e1;
                background: #f8fafc;
                border-radius: 6px;
                padding: 8px;
            }
            QTabBar::tab {
                background: #e2e8f0;
                color: #334155;
                padding: 8px 16px;
                margin-right: 4px;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                background: #ffffff;
                color: #1d4ed8;
                border: 1px solid #cbd5e1;
                border-bottom: none;
            }
            QGroupBox {
                background: #ffffff;
                color: #0f172a;
                border: 1px solid #cbd5e1;
                border-radius: 8px;
                margin-top: 10px;
                padding: 12px 10px 10px 10px;
                font-weight: bold;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
            QLabel, QRadioButton, QCheckBox { color: #0f172a; font-weight: normal; }
            QLineEdit, QListWidget, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
                background: #ffffff;
                color: #0f172a;
                border: 1px solid #cbd5e1;
                border-radius: 5px;
                padding: 5px 8px;
                font-weight: normal;
            }
            QComboBox QAbstractItemView {
                background: #ffffff;
                color: #0f172a;
                selection-background-color: #2563eb;
                selection-color: #ffffff;
            }
            QPushButton {
                background: #f1f5f9;
                color: #0f172a;
                border: 1px solid #cbd5e1;
                border-radius: 5px;
                padding: 6px 12px;
                font-weight: 600;
            }
            QPushButton:hover { background: #e2e8f0; }
            QPushButton:disabled { color: #94a3b8; }
            """
        )

    # ------------------------------------------------------------------
    # 환경 & 모델 목록 갱신
    # ------------------------------------------------------------------
    def _refresh_env_banner(self) -> None:
        env = get_rvc_environment_status()
        if env["installed"] and env["cuda_available"]:
            self.env_banner.setStyleSheet(
                "background: #dcfce7; color: #14532d; border: 1px solid #86efac; "
                "border-radius: 6px; padding: 7px 12px; font-weight: 600; font-size: 12px;"
            )
            self.env_banner.setText(f"✓ {env['detail']}")
        elif env["installed"]:
            self.env_banner.setStyleSheet(
                "background: #fef9c3; color: #713f12; border: 1px solid #fde047; "
                "border-radius: 6px; padding: 7px 12px; font-weight: 600; font-size: 12px;"
            )
            self.env_banner.setText(f"⚠ {env['detail']}")
        else:
            self.env_banner.setStyleSheet(
                "background: #fee2e2; color: #7f1d1d; border: 1px solid #fca5a5; "
                "border-radius: 6px; padding: 7px 12px; font-weight: 600; font-size: 12px;"
            )
            self.env_banner.setText(f"✕ {env['detail']}")

        knn_dev = select_compute_device(prefer_gpu=True)
        self.status_lbl.setText(f"준비됨 (48kHz RVC: {'CUDA' if env['cuda_available'] else 'CPU'} / kNN-VC: {knn_dev.upper()})")

    def _refresh_rvc_models(self) -> None:
        self._rvc_models = list_trained_rvc_models()
        self.rvc_model_combo.clear()
        for m in self._rvc_models:
            idx_tag = " + index" if m["index_path"] else ""
            self.rvc_model_combo.addItem(f"{m['name']} ({m['size_mb']}MB{idx_tag})", m)
        if self._custom_pth_path and self._custom_pth_path.exists():
            custom_entry = {
                "name": f"직접 선택: {self._custom_pth_path.name}",
                "pth_path": self._custom_pth_path,
                "index_path": self._custom_index_path,
                "size_mb": round(self._custom_pth_path.stat().st_size / (1024 * 1024), 1),
            }
            self.rvc_model_combo.addItem(custom_entry["name"], custom_entry)
            self.rvc_model_combo.setCurrentIndex(self.rvc_model_combo.count() - 1)

        if self.rvc_model_combo.count() == 0:
            self.rvc_model_hint.setStyleSheet("font-size: 12px; color: #b45309; font-weight: bold;")
            self.rvc_model_hint.setText(
                "⚠ 아직 학습된 48kHz 내 목소리 모델이 없습니다. 상단 [🧠 48kHz 내 목소리 학습] 탭에서 과거 강의 영상으로 1회 학습해 주세요."
            )
        else:
            self.rvc_model_hint.setStyleSheet("font-size: 12px; color: #15803d; font-weight: bold;")
            self.rvc_model_hint.setText(
                f"✓ 학습된 48kHz 내 목소리 모델 {self.rvc_model_combo.count()}개 준비 완료!"
            )

    def _get_selected_rvc_model(self) -> tuple[Path, Path | None] | None:
        data = self.rvc_model_combo.currentData()
        if not isinstance(data, dict):
            QMessageBox.warning(
                self,
                "48kHz 모델 필요",
                "먼저 [🧠 48kHz 내 목소리 학습] 탭에서 내 목소리 모델을 1회 학습하거나,\n"
                "[.pth 직접 선택...] 버튼으로 기존 RVC 모델을 지정해 주세요.",
            )
            return None
        pth = Path(data["pth_path"])
        idx = Path(data["index_path"]) if data.get("index_path") else None
        if not pth.exists():
            QMessageBox.warning(self, "모델 파일 없음", f"선택한 모델 파일을 찾을 수 없습니다:\n{pth}")
            return None
        return pth, idx

    def _pick_custom_pth(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "학습된 RVC 모델(.pth) 선택", "", "RVC 모델 (*.pth);;모든 파일 (*.*)"
        )
        if not path:
            return
        pth = Path(path)
        self._custom_pth_path = pth
        idx_candidates = sorted(pth.parent.glob("*.index"))
        self._custom_index_path = idx_candidates[0] if idx_candidates else None
        self._refresh_rvc_models()

    # ------------------------------------------------------------------
    # 프로필 및 샘플 파일 목록 공유
    # ------------------------------------------------------------------
    def _load_saved_profile(self) -> None:
        if not PROFILE_JSON.exists():
            return
        try:
            data = json.loads(PROFILE_JSON.read_text(encoding="utf-8"))
            self._ref_files = [str(p) for p in data.get("ref_files", []) if Path(str(p)).exists()]
            self._refresh_ref_lists()
        except (OSError, ValueError):
            pass

    def _save_profile(self) -> None:
        try:
            PROFILE_JSON.write_text(
                json.dumps({"ref_files": self._ref_files}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _refresh_ref_lists(self) -> None:
        self.ref_list.clear()
        self.train_ref_list.clear()
        for p_str in self._ref_files:
            p = Path(p_str)
            try:
                dur = f" ({get_audio_duration_sec(p):.1f}초)" if p.suffix.lower() == ".wav" else ""
            except Exception:
                dur = ""
            label = f"{p.name}{dur}  —  {p}"
            self.ref_list.addItem(label)
            self.train_ref_list.addItem(label)
        self._refresh_cache_status()

    def _refresh_cache_status(self) -> None:
        if not self._ref_files:
            self.cache_status_lbl.setStyleSheet("font-size: 12px; color: #64748b;")
            self.cache_status_lbl.setText("※ 내 목소리 샘플을 등록하면 kNN-VC 캐시를 생성할 수 있습니다.")
            self.btn_build_cache.setEnabled(False)
            return
        self.btn_build_cache.setEnabled(True)
        if has_valid_voice_cache(self._ref_files):
            self.cache_status_lbl.setStyleSheet("font-size: 12px; color: #15803d; font-weight: bold;")
            self.cache_status_lbl.setText("✓ kNN-VC 프로필 캐시 준비 완료")
        else:
            self.cache_status_lbl.setStyleSheet("font-size: 12px; color: #b45309; font-weight: bold;")
            self.cache_status_lbl.setText("⚠ 샘플 변경됨 — [프로필 미리 학습]을 누르거나 첫 변환 시 자동 캐시됩니다.")

    def _add_local_ref_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "내 목소리 강의 영상/음성 파일 선택",
            "",
            "미디어 파일 (*.wav *.mp3 *.m4a *.flac *.ogg *.mp4 *.mkv *.mov);;모든 파일 (*.*)",
        )
        for f in files:
            if f not in self._ref_files:
                self._ref_files.append(f)
        self._refresh_ref_lists()
        self._save_profile()

    def _remove_selected_ref(self) -> None:
        row = self.ref_list.currentRow()
        if 0 <= row < len(self._ref_files):
            self._ref_files.pop(row)
            self._refresh_ref_lists()
            self._save_profile()

    def _remove_selected_train_ref(self) -> None:
        row = self.train_ref_list.currentRow()
        if 0 <= row < len(self._ref_files):
            self._ref_files.pop(row)
            self._refresh_ref_lists()
            self._save_profile()

    def _extract_from_youtube(self, *, sample_rate: int, from_train_tab: bool) -> None:
        url_edit = self.train_yt_url if from_train_tab else self.yt_url_input
        st_edit = self.train_yt_start if from_train_tab else self.yt_start_input
        ed_edit = self.train_yt_end if from_train_tab else self.yt_end_input

        url = url_edit.text().strip()
        if not url:
            QMessageBox.warning(self, "URL 필요", "과거 유튜브 영상 URL을 입력해 주세요.")
            return
        try:
            st = parse_timestamp_sec(st_edit.text())
            ed = parse_timestamp_sec(ed_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, "시간 형식 오류", str(exc))
            return

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_wav = SAMPLES_DIR / f"youtube_voice_{sample_rate // 1000}k_{stamp}.wav"
        self._set_busy(True, f"유튜브에서 {sample_rate // 1000}kHz 내 목소리 샘플을 추출하는 중...")

        def task(status_cb, _prog_cb, _log_cb):
            return download_youtube_voice_sample(
                url,
                out_wav,
                start_sec=st,
                end_sec=ed,
                sample_rate=sample_rate,
                status_cb=status_cb,
            )

        def done(saved: Path) -> None:
            self._set_busy(False, f"유튜브 목소리 샘플 추출 완료: {saved.name}")
            if str(saved) not in self._ref_files:
                self._ref_files.append(str(saved))
                self._refresh_ref_lists()
                self._save_profile()
            QMessageBox.information(self, "추출 완료", f"내 목소리 샘플을 등록했습니다:\n{saved}")

        self._run_worker(task, done)

    # ------------------------------------------------------------------
    # 탭 2: 48kHz RVC 모델 학습 실행
    # ------------------------------------------------------------------
    def _start_rvc_training(self) -> None:
        if not self._ref_files:
            QMessageBox.warning(
                self,
                "학습 데이터 필요",
                "1단계에서 과거 내 강의 MP4 또는 녹음 WAV 파일을 1개 이상 추가해 주세요.\n"
                "(총 10~20분 분량의 깨끗한 목소리를 권장합니다.)",
            )
            return

        model_name = self.train_model_name.text().strip() or "my_voice"
        epochs = int(self.train_epochs_spin.value())
        batch_size = int(self.train_batch_spin.value())
        refs = list(self._ref_files)

        self.train_log.clear()
        self.train_log.appendPlainText(
            f"[학습 시작] 모델={model_name}, 파일={len(refs)}개, 에포크={epochs}, 배치={batch_size}"
        )
        self._set_busy(True, f"48kHz RVC 모델({model_name}) 학습을 준비하고 있습니다...")

        def task(status_cb, progress_cb, log_cb):
            return train_rvc_model(
                model_name,
                refs,
                total_epoch=epochs,
                batch_size=batch_size,
                sample_rate=48000,
                status_cb=status_cb,
                progress_cb=progress_cb,
                log_cb=log_cb,
            )

        def done(result: tuple[Path, Path | None]) -> None:
            pth_path, idx_path = result
            self._set_busy(False, f"48kHz 내 목소리 모델 학습 완료: {pth_path.name}")
            self._refresh_rvc_models()
            self.tabs.setCurrentIndex(0)
            QMessageBox.information(
                self,
                "48kHz 모델 학습 완료",
                f"내 목소리 전용 48kHz 모델 학습을 완료했습니다!\n\n"
                f"• 모델: {pth_path}\n"
                f"• 인덱스: {idx_path or '(없음)'}\n\n"
                "이제 [48kHz 내 목소리 변환] 탭에서 대본이나 MP4를 바로 변환할 수 있습니다.",
            )

        self._run_worker(task, done)

    # ------------------------------------------------------------------
    # 탭 1: 대본 → 남성 성우(Edge-TTS) → 48kHz RVC
    # ------------------------------------------------------------------
    def _load_script_txt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "강의 대본 텍스트 파일 열기", "", "텍스트 파일 (*.txt);;모든 파일 (*.*)"
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = Path(path).read_text(encoding="cp949", errors="replace")
        self.script_edit.setPlainText(text)

    def _pick_script_bg_mp4(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "배경 MP4 동영상 선택", "", "동영상 파일 (*.mp4 *.mkv *.mov);;모든 파일 (*.*)"
        )
        if path:
            p = Path(path)
            self.script_bg_mp4.setText(str(p))
            if not self.script_out_input.text().strip():
                self.script_out_input.setText(str(p.with_name(f"{p.stem}_대본내목소리.mp4")))

    def _pick_script_output(self) -> None:
        bg = self.script_bg_mp4.text().strip()
        default_name = "강의_내목소리.mp4" if bg else "강의_내목소리.wav"
        path, _ = QFileDialog.getSaveFileName(
            self, "생성 파일 저장 위치", default_name, "WAV 오디오 (*.wav);;MP4 동영상 (*.mp4)"
        )
        if path:
            self.script_out_input.setText(path)

    def _start_script_rvc(self) -> None:
        model = self._get_selected_rvc_model()
        if model is None:
            return
        pth_path, idx_path = model

        script_text = self.script_edit.toPlainText().strip()
        if not script_text:
            QMessageBox.warning(self, "대본 필요", "변환할 강의 대본을 입력해 주세요.")
            return

        bg_str = self.script_bg_mp4.text().strip()
        bg_path = Path(bg_str) if bg_str and Path(bg_str).exists() else None
        out_str = self.script_out_input.text().strip()
        if out_str:
            out_path = Path(out_str)
        else:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            ext = ".mp4" if bg_path else ".wav"
            out_path = Path(__file__).resolve().parent / "outputs" / f"script_myvoice_{stamp}{ext}"

        voice = str(self.tts_voice_combo.currentData())
        rate = str(self.tts_rate_combo.currentData())
        index_rate = float(self.rvc_index_spin.value())
        protect = float(self.rvc_protect_spin.value())
        formant_timbre = float(self.rvc_formant_spin.value())
        studio_eq = self.cb_rvc_studio_eq.isChecked()

        self._set_busy(True, "대본 → 한국어 남성 성우 → 48kHz 내 목소리 생성 중...")

        def task(status_cb, progress_cb, log_cb):
            return script_to_my_voice_rvc(
                script_text,
                pth_path,
                idx_path,
                out_path,
                narrator_voice=voice,
                rate=rate,
                pitch_shift=0,
                index_rate=index_rate,
                protect=protect,
                formant_timbre=formant_timbre,
                studio_eq=studio_eq,
                background_video=bg_path,
                status_cb=status_cb,
                progress_cb=progress_cb,
                log_cb=log_cb,
            )

        def done(saved: Path) -> None:
            self._last_output = saved
            self.btn_open_result.setEnabled(True)
            self.btn_open_folder.setEnabled(True)
            self._set_busy(False, f"48kHz 대본 내 목소리 생성 완료: {saved.name}")
            os.startfile(str(saved))

        self._run_worker(task, done)

    # ------------------------------------------------------------------
    # 탭 1: 기존 MP4/오디오 → 48kHz RVC
    # ------------------------------------------------------------------
    def _pick_source_media(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "목소리를 바꿀 원본 MP4 또는 오디오 선택",
            "",
            "미디어 파일 (*.mp4 *.mkv *.mov *.webm *.wav *.mp3 *.m4a);;모든 파일 (*.*)",
        )
        if path:
            self._set_source_file(Path(path))

    def _set_source_file(self, path: Path) -> None:
        suffix = ".mp4" if path.suffix.lower() in VIDEO_EXTENSIONS else ".wav"
        self.dub_src_input.setText(str(path))
        self.dub_out_input.setText(str(path.with_name(f"{path.stem}_남성말투_내목소리{suffix}")))
        self.dub_script_edit.clear()
        self.rvc_src_input.setText(str(path))
        self.rvc_out_input.setText(str(path.with_name(f"{path.stem}_내목소리_48k{suffix}")))
        self.src_input.setText(str(path))
        self.out_input.setText(str(path.with_name(f"{path.stem}_내목소리{suffix}")))

    def _pick_dub_ref_voice(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "내 목소리 습관(강약·리듬) 참조용 원본 파일 선택",
            "",
            "오디오/영상 파일 (*.wav *.mp3 *.m4a *.mp4 *.flac);;모든 파일 (*.*)",
        )
        if path:
            self.dub_ref_voice_input.setText(path)

    def _pick_dub_output_media(self) -> None:
        current = self.dub_out_input.text().strip() or "output_남성말투_내목소리.mp4"
        path, _ = QFileDialog.getSaveFileName(
            self, "저장 위치", current, "MP4 동영상 (*.mp4);;WAV 오디오 (*.wav)"
        )
        if path:
            self.dub_out_input.setText(path)

    def _start_dub_transcribe(self) -> None:
        src_str = self.dub_src_input.text().strip()
        if not src_str or not Path(src_str).exists():
            QMessageBox.warning(self, "원본 파일 필요", "먼저 대본을 추출할 원본 MP4 또는 오디오 파일을 선택해 주세요.")
            return
        whisper_model = str(self.dub_whisper_combo.currentData())
        src_path = Path(src_str)
        self._set_busy(True, "원본 영상에서 문장별 대본과 싱크 타임스탬프를 추출하는 중...")

        def task(status_cb, progress_cb, _log_cb):
            return transcribe_media_segments(
                src_path,
                model_size=whisper_model,
                status_cb=status_cb,
                progress_cb=progress_cb,
            )

        def done(segments) -> None:
            self.dub_script_edit.setPlainText(format_segments_for_editor(segments))
            self._set_busy(
                False,
                f"총 {len(segments)}개 문장 추출 완료! 오타만 확인하신 뒤 변환 버튼을 눌러 주세요.",
            )

        self._run_worker(task, done)

    def _start_auto_dub(self, *, preview_sec: float | None) -> None:
        dub_style_mode = str(self.dub_style_combo.currentData() or "prosody_rvc")
        if dub_style_mode == "f5_clone":
            # 방법 2(F5-TTS)는 RVC 모델 없이도 원본 파일만으로 동작 가능 (있으면 함께 전달)
            rvc_sel = self.rvc_model_combo.currentData()
            if isinstance(rvc_sel, dict):
                pth_path, idx_path = Path(rvc_sel["pth_path"]), rvc_sel.get("index_path")
            else:
                pth_path, idx_path = Path(""), None
        else:
            model = self._get_selected_rvc_model()
            if model is None:
                return
            pth_path, idx_path = model

        src_str = self.dub_src_input.text().strip()
        if not src_str or not Path(src_str).exists():
            QMessageBox.warning(self, "원본 파일 필요", "변환할 원본 MP4 또는 오디오 파일을 선택해 주세요.")
            return

        src_path = Path(src_str)
        out_str = self.dub_out_input.text().strip()
        if preview_sec is not None:
            suffix = ".mp4" if src_path.suffix.lower() in VIDEO_EXTENSIONS else ".wav"
            out_path = src_path.with_name(f"{src_path.stem}_자동말투전환_15초미리보기{suffix}")
        else:
            out_path = (
                Path(out_str)
                if out_str
                else src_path.with_name(f"{src_path.stem}_남성말투_내목소리.mp4")
            )

        edited_text = self.dub_script_edit.toPlainText().strip()
        # 대본을 직접 검수하지 않은 상태에서 원본이 이미 남성 화자(<=165Hz)라면 고음질 직접 변환 안내
        if not edited_text:
            try:
                src_f0 = estimate_median_f0_hz(src_path)
            except Exception:
                src_f0 = 200.0
            if src_f0 <= 165.0:
                reply = QMessageBox.question(
                    self,
                    "원본이 이미 남성 목소리입니다",
                    f"감지된 원본 음높이: {src_f0:.0f} Hz (남성 화자)\n\n"
                    "이 영상은 원본 자체가 이미 자연스러운 남성 목소리입니다.\n"
                    "[자동 말투 전환(TTS 재합성)] 대신 [기존 MP4 직접 48kHz 변환]을 사용하면\n"
                    "원본의 생동감 있는 억양·발음·속도를 100% 살리면서 훨씬 고음질로 변환됩니다.\n\n"
                    "고음질 [기존 MP4 직접 변환]으로 바로 전환해서 실행할까요?\n"
                    "(아니오를 누르면 자동 말투 전환을 그대로 진행합니다)",
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.No
                    | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Yes,
                )
                if reply == QMessageBox.StandardButton.Cancel:
                    return
                if reply == QMessageBox.StandardButton.Yes:
                    self.rb_mode_media.setChecked(True)
                    self.rvc_mode_stack.setCurrentIndex(1)
                    self.rvc_src_input.setText(str(src_path))
                    self._start_media_rvc(preview_sec=preview_sec)
                    return

        parsed_segments = parse_segments_from_editor(edited_text) if edited_text else None
        if edited_text and not parsed_segments:
            QMessageBox.warning(
                self,
                "타임스탬프 형식 오류",
                "대본 편집창의 [MM:SS.ss - MM:SS.ss] 타임스탬프 형식을 유지해 주세요.\n"
                "자동 인식으로 진행하려면 [비우기] 버튼을 눌러 비워 두세요.",
            )
            return

        voice = str(self.dub_voice_combo.currentData())
        whisper_model = str(self.dub_whisper_combo.currentData())
        pitch_mode = str(self.dub_pitch_combo.currentData())
        ref_voice_str = self.dub_ref_voice_input.text().strip()
        smooth_flow = self.cb_dub_smooth_flow.isChecked()
        index_rate = float(self.rvc_index_spin.value())
        protect = float(self.rvc_protect_spin.value())
        formant_timbre = float(self.rvc_formant_spin.value())
        studio_eq = self.cb_rvc_studio_eq.isChecked()
        mode_tag = "제로샷 복제" if dub_style_mode == "f5_clone" else ("습관 이식" if dub_style_mode == "prosody_rvc" else "자동 말투 전환")
        label = f"{mode_tag} 15초 미리보기" if preview_sec else f"전체 MP4 {mode_tag}"

        self._set_busy(True, f"{label}을 시작합니다...")

        def task(status_cb, progress_cb, log_cb):
            return auto_dub_media_to_my_voice(
                src_path,
                pth_path,
                idx_path,
                out_path,
                segments=parsed_segments,
                dub_style_mode=dub_style_mode,
                ref_voice_path=ref_voice_str or None,
                smooth_flow=smooth_flow,
                whisper_model=whisper_model,
                narrator_voice=voice,
                pitch_mode=pitch_mode,
                index_rate=index_rate,
                protect=protect,
                formant_timbre=formant_timbre,
                studio_eq=studio_eq,
                preview_sec=preview_sec,
                status_cb=status_cb,
                progress_cb=progress_cb,
                log_cb=log_cb,
            )

        def done(saved: Path) -> None:
            self._last_output = saved
            self.btn_open_result.setEnabled(True)
            self.btn_open_folder.setEnabled(True)
            self._set_busy(False, f"{label} 완료: {saved.name}")
            if preview_sec is not None:
                os.startfile(str(saved))
            else:
                QMessageBox.information(
                    self,
                    "자동 말투 전환 완료",
                    f"차분한 남성 말투 + 48kHz 내 목소리 변환을 완료했습니다:\n{saved}",
                )

        self._run_worker(task, done)

    def _pick_rvc_output_media(self) -> None:
        current = self.rvc_out_input.text().strip() or "output_내목소리_48k.mp4"
        path, _ = QFileDialog.getSaveFileName(
            self, "저장 위치", current, "MP4 동영상 (*.mp4);;WAV 오디오 (*.wav)"
        )
        if path:
            self.rvc_out_input.setText(path)

    def _pick_output_media(self) -> None:
        current = self.out_input.text().strip() or "output_내목소리.mp4"
        path, _ = QFileDialog.getSaveFileName(
            self, "저장 위치", current, "MP4 동영상 (*.mp4);;WAV 오디오 (*.wav)"
        )
        if path:
            self.out_input.setText(path)

    def _start_media_rvc(self, *, preview_sec: float | None) -> None:
        model = self._get_selected_rvc_model()
        if model is None:
            return
        pth_path, idx_path = model

        src_str = self.rvc_src_input.text().strip()
        if not src_str or not Path(src_str).exists():
            QMessageBox.warning(self, "원본 파일 필요", "변환할 원본 MP4 또는 오디오 파일을 선택해 주세요.")
            return

        src_path = Path(src_str)
        out_str = self.rvc_out_input.text().strip()
        if preview_sec is not None:
            suffix = ".mp4" if src_path.suffix.lower() in VIDEO_EXTENSIONS else ".wav"
            out_path = src_path.with_name(f"{src_path.stem}_48k_15초미리보기{suffix}")
        else:
            out_path = Path(out_str) if out_str else src_path.with_name(f"{src_path.stem}_내목소리_48k.mp4")

        pitch_mode = str(self.rvc_pitch_combo.currentData())
        index_rate = float(self.rvc_index_spin.value())
        protect = float(self.rvc_protect_spin.value())
        formant_timbre = float(self.rvc_formant_spin.value())
        remove_breath = self.cb_rvc_remove_breath.isChecked()
        studio_eq = self.cb_rvc_studio_eq.isChecked()
        label = "48kHz 15초 미리보기" if preview_sec else "48kHz 전체 MP4 변환"

        self._set_busy(True, f"{label}을 시작합니다...")

        def task(status_cb, progress_cb, log_cb):
            return convert_media_with_rvc(
                src_path,
                pth_path,
                idx_path,
                out_path,
                pitch_mode=pitch_mode,
                index_rate=index_rate,
                protect=protect,
                formant_timbre=formant_timbre,
                remove_breath=remove_breath,
                studio_eq=studio_eq,
                preview_sec=preview_sec,
                status_cb=status_cb,
                progress_cb=progress_cb,
                log_cb=log_cb,
            )

        def done(saved: Path) -> None:
            self._last_output = saved
            self.btn_open_result.setEnabled(True)
            self.btn_open_folder.setEnabled(True)
            self._set_busy(False, f"{label} 완료: {saved.name}")
            if preview_sec is not None:
                os.startfile(str(saved))
            else:
                QMessageBox.information(self, "변환 완료", f"48kHz 내 목소리 변환을 완료했습니다:\n{saved}")

        self._run_worker(task, done)

    # ------------------------------------------------------------------
    # 탭 3: 기존 kNN-VC 제로샷 변환
    # ------------------------------------------------------------------
    def _build_profile_cache_now(self) -> None:
        if not self._ref_files:
            return
        refs = list(self._ref_files)
        self._set_busy(True, "kNN-VC 프로필 특징을 캐시로 저장하는 중...")

        def task(status_cb, progress_cb, _log_cb):
            return rebuild_voice_profile_cache(refs, status_cb=status_cb, progress_cb=progress_cb)

        def done(_saved: Path) -> None:
            self._set_busy(False, "kNN-VC 프로필 캐시 저장 완료!")
            self._refresh_cache_status()

        self._run_worker(task, done)

    def _start_knn_conversion(self, *, preview_sec: float | None) -> None:
        src_str = self.src_input.text().strip()
        if not src_str or not Path(src_str).exists():
            QMessageBox.warning(self, "원본 파일 필요", "변환할 원본 MP4 또는 오디오 파일을 선택해 주세요.")
            return

        engine = str(self.engine_combo.currentData())
        if engine == "knn_vc" and not self._ref_files:
            QMessageBox.warning(self, "샘플 필요", "내 목소리 샘플을 1개 이상 등록해 주세요.")
            return

        src_path = Path(src_str)
        out_str = self.out_input.text().strip()
        if preview_sec is not None:
            suffix = ".mp4" if src_path.suffix.lower() in VIDEO_EXTENSIONS else ".wav"
            out_path = src_path.with_name(f"{src_path.stem}_15초미리보기{suffix}")
        else:
            out_path = Path(out_str) if out_str else src_path.with_name(f"{src_path.stem}_내목소리.mp4")

        topk = int(self.topk_spin.value())
        remove_breath = self.cb_remove_breath.isChecked()
        studio_eq = self.cb_studio_eq.isChecked()
        pre_pitch_mode = str(self.pre_pitch_combo.currentData())
        refs = list(self._ref_files)
        label = "kNN-VC 15초 미리보기" if preview_sec else "kNN-VC 전체 변환"
        self._set_busy(True, f"{label}을 시작합니다...")

        def task(status_cb, progress_cb, _log_cb):
            return convert_media_voice(
                src_path,
                refs,
                out_path,
                engine=engine,  # type: ignore[arg-type]
                topk=topk,
                remove_breath=remove_breath,
                studio_eq=studio_eq,
                pre_pitch_mode=pre_pitch_mode,
                preview_sec=preview_sec,
                status_cb=status_cb,
                progress_cb=progress_cb,
            )

        def done(saved: Path) -> None:
            self._last_output = saved
            self.btn_open_result.setEnabled(True)
            self.btn_open_folder.setEnabled(True)
            self._set_busy(False, f"{label} 완료: {saved.name}")
            self._refresh_cache_status()
            if preview_sec is not None:
                os.startfile(str(saved))
            else:
                QMessageBox.information(self, "변환 완료", f"변환을 완료했습니다:\n{saved}")

        self._run_worker(task, done)

    # ------------------------------------------------------------------
    # 워커 실행 및 공통 유틸
    # ------------------------------------------------------------------
    def _run_worker(self, task: Callable, on_done: Callable) -> None:
        worker = _WorkerThread(task, self)
        self._worker = worker
        worker.status.connect(self.status_lbl.setText)
        worker.progress.connect(lambda c, t: (self.progress_bar.setMaximum(max(1, t)), self.progress_bar.setValue(c)))
        worker.log_line.connect(self.train_log.appendPlainText)

        def _ok(res) -> None:
            self._worker = None
            on_done(res)

        def _fail(msg: str) -> None:
            self._worker = None
            self._set_busy(False, f"오류: {msg[:160]}")
            QMessageBox.critical(self, "작업 실패", msg)

        worker.finished_ok.connect(_ok)
        worker.failed.connect(_fail)
        worker.start()

    def _set_busy(self, busy: bool, message: str) -> None:
        for btn in (
            self.btn_dub_extract_script,
            self.btn_dub_preview,
            self.btn_dub_convert,
            self.btn_run_script_rvc,
            self.btn_rvc_preview,
            self.btn_rvc_convert,
            self.btn_start_train,
            self.btn_train_yt,
            self.btn_yt_extract,
            self.btn_preview,
            self.btn_convert,
        ):
            btn.setEnabled(not busy)
        self.btn_build_cache.setEnabled((not busy) and bool(self._ref_files))
        self.status_lbl.setText(message)
        if busy:
            self.progress_bar.setValue(0)

    def _open_last_result(self) -> None:
        if self._last_output and self._last_output.exists():
            os.startfile(str(self._last_output))

    def _open_last_folder(self) -> None:
        if self._last_output and self._last_output.parent.exists():
            os.startfile(str(self._last_output.parent))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.exists() and p.suffix.lower() in (VIDEO_EXTENSIONS | AUDIO_EXTENSIONS):
                self._set_source_file(p)
                return


def main() -> int:
    ensure_utf8_console()
    app = QApplication(sys.argv)
    app.setApplicationName("Voice Studio")
    win = VoiceChangerWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
