"""PySide6 기반 Webtoon Studio — 소설/콘셉트/이미지 7단계 웹툰 제작 스튜디오."""

from __future__ import annotations

import gc
import io
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apps.webtoon_studio.ai_engine import (
    check_local_rtx_diffusers_status,
    clean_novel_text,
    detect_story_era,
    extract_characters_from_korean_novel,
    generate_panels_batch_local_rtx,
    generate_stage_artwork,
    load_studio_settings,
    plan_webtoon_project,
    record_recent_entry,
    resolve_effective_engine,
    save_studio_settings,
)
from apps.webtoon_studio.doc_reader import TEXT_DOC_EXTENSIONS, load_story_document
from apps.webtoon_studio.icon import ensure_icon
from apps.webtoon_studio.models import (
    ART_STYLES,
    ASPECT_PRESETS,
    COLOR_OUTPUT_MODES,
    DIRECTING_PRESETS,
    EFFECT_PRESETS,
    ERA_PRESETS,
    STAGE_LABELS,
    STAGE_ORDER,
    BackgroundSheet,
    CharacterSheet,
    PanelItem,
    SfxItem,
    SpeechBubble,
    StageName,
    WebtoonProject,
)
from apps.webtoon_studio.series import (
    create_next_episode,
    create_series_from_long_novel,
    create_series_from_project,
    export_series_episodes_pdfs,
    export_series_omnibus_pdf,
    list_all_series,
    list_series_episodes,
    split_novel_text_into_episodes,
    sync_project_to_bible,
)
from apps.webtoon_studio.stylizer import (
    export_slides_16_9,
    export_vertical_scroll_by_sections,
    export_vertical_scroll_png,
    export_webtoon_pdf,
    render_panel_with_overlays,
)
from apps.webtoon_studio.video_exporter import (
    OUTPUT_DELIVERABLES,
    TTS_VOICES,
    VIDEO_MODES,
    export_webtoon_video,
)
from shared.runtime import ensure_utf8_console

_WRITABLE_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
WORK_ASSETS_DIR = _WRITABLE_ROOT / "workspace_assets"
PROJECTS_DIR = _WRITABLE_ROOT / "projects"
CHECKPOINTS_DIR = PROJECTS_DIR / "checkpoints"
EXPORTS_DIR = _WRITABLE_ROOT / "exports"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _pil_to_pixmap(pil_img) -> QPixmap:
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    qimg = QImage.fromData(buf.getvalue(), "PNG")
    return QPixmap.fromImage(qimg)


def _set_label_pixmap(label: QLabel, path_or_pixmap: str | Path | QPixmap | None, empty_text: str) -> None:
    if path_or_pixmap is None:
        label.setPixmap(QPixmap())
        label.setText(empty_text)
        return
    if isinstance(path_or_pixmap, QPixmap):
        pm = path_or_pixmap
    else:
        p = Path(path_or_pixmap)
        if not str(path_or_pixmap) or not p.exists():
            label.setPixmap(QPixmap())
            label.setText(empty_text)
            return
        pm = QPixmap(str(p))
    if pm.isNull():
        label.setPixmap(QPixmap())
        label.setText(empty_text)
        return
    scaled = pm.scaled(
        max(160, label.width() - 10),
        max(160, label.height() - 10),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    label.setText("")
    label.setPixmap(scaled)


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
            res = self._fn(
                lambda msg: self.status.emit(msg),
                lambda cur, tot: self.progress.emit(cur, tot),
            )
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class _ApiSettingsDialog(QDialog):
    def __init__(self, settings: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI 엔진 & API 키 설정")
        self.resize(520, 230)
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.api_edit = QLineEdit(settings.get("gemini_api_key", ""))
        self.api_edit.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.api_edit.setPlaceholderText("Google AI Studio Gemini API 키 (AIza...)")
        form.addRow("Gemini API 키:", self.api_edit)

        self.local_model_edit = QLineEdit(settings.get("local_sd_model", "stabilityai/sdxl-turbo"))
        self.local_model_edit.setPlaceholderText("예: stabilityai/sdxl-turbo 또는 cagliostrolab/animagine-xl-3.1")
        form.addRow("로컬 RTX 모델:", self.local_model_edit)
        layout.addLayout(form)

        rtx_info = check_local_rtx_diffusers_status()
        tip = QLabel(
            f"• 로컬 GPU 상태: {rtx_info['detail']}\n"
            "• Gemini API 키가 없어도 [로컬 고속 스타일러]로 사진→웹툰 4단계 변환 및 콘티·말풍선·내보내기가 100% 동작합니다."
        )
        tip.setStyleSheet("color: #475569; font-size: 11px;")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def values(self) -> dict:
        return {
            "gemini_api_key": self.api_edit.text().strip(),
            "local_sd_model": self.local_model_edit.text().strip() or "stabilityai/sdxl-turbo",
        }


class _VideoExportDialog(QDialog):
    """웹툰 컷을 4가지 버전(무음 / BGM / 음성 자막 / BGM+음성 자막)의 MP4 영상으로 만드는 설정 창."""

    def __init__(self, parent: QWidget | None = None, *, default_deliverable: str = "video_only") -> None:
        super().__init__(parent)
        self.setWindowTitle("🎬 결과물 · 영상(애니메이션) 내보내기 설정")
        self.resize(560, 440)
        layout = QVBoxLayout(self)

        grp_deliv = QGroupBox("1단계: 최종 결과물 형태 선택")
        dv = QVBoxLayout(grp_deliv)
        self._deliv_group = QButtonGroup(self)
        for idx, (dkey, dlabel) in enumerate(OUTPUT_DELIVERABLES):
            rb = QRadioButton(dlabel)
            rb.setProperty("deliv_key", dkey)
            if dkey == default_deliverable:
                rb.setChecked(True)
            self._deliv_group.addButton(rb, idx)
            dv.addWidget(rb)
        layout.addWidget(grp_deliv)

        grp_mode = QGroupBox("2단계: 영상(애니메이션) 오디오 · 자막 버전 선택 (영상 포함 시)")
        mv = QVBoxLayout(grp_mode)
        self._mode_group = QButtonGroup(self)
        self._radios: list[QRadioButton] = []
        for idx, (key, label) in enumerate(VIDEO_MODES):
            rb = QRadioButton(label)
            rb.setProperty("mode_key", key)
            if key == "bgm_and_tts":
                rb.setChecked(True)
            self._mode_group.addButton(rb, idx)
            self._radios.append(rb)
            mv.addWidget(rb)
        layout.addWidget(grp_mode)

        form = QFormLayout()
        bgm_row = QHBoxLayout()
        self.bgm_edit = QLineEdit()
        self.bgm_edit.setPlaceholderText("비워두면 내장 감성 BGM이 자동 생성됩니다 (선택)")
        btn_bgm = QPushButton("음악 파일...")
        btn_bgm.clicked.connect(self._pick_bgm)
        bgm_row.addWidget(self.bgm_edit, 1)
        bgm_row.addWidget(btn_bgm)
        form.addRow("배경음악(BGM):", bgm_row)

        self.voice_combo = QComboBox()
        for vkey, vlabel in TTS_VOICES:
            self.voice_combo.addItem(vlabel, vkey)
        form.addRow("자막 음성 성우:", self.voice_combo)

        self.sec_spin = QDoubleSpinBox()
        self.sec_spin.setRange(1.5, 12.0)
        self.sec_spin.setSingleStep(0.5)
        self.sec_spin.setValue(3.5)
        self.sec_spin.setSuffix(" 초 (음성 길이에 맞춰 자동 연장)")
        form.addRow("컷당 기본 시간:", self.sec_spin)
        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("영상 만들기 시작")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _pick_bgm(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "배경음악 파일 선택", "", "오디오 파일 (*.mp3 *.wav *.m4a *.ogg *.flac);;모든 파일 (*.*)"
        )
        if path:
            self.bgm_edit.setText(path)

    def values(self) -> dict:
        checked_deliv = self._deliv_group.checkedButton()
        deliverable = str(checked_deliv.property("deliv_key")) if checked_deliv else "video_only"
        checked = self._mode_group.checkedButton()
        mode = str(checked.property("mode_key")) if checked else "bgm_and_tts"
        return {
            "deliverable": deliverable,
            "mode": mode,
            "bgm_path": self.bgm_edit.text().strip() or None,
            "tts_voice": str(self.voice_combo.currentData() or "ko-KR-SunHiNeural"),
            "default_panel_sec": float(self.sec_spin.value()),
        }


class _VideoExportWorker(QThread):
    status = Signal(str)
    done = Signal(object, object)
    failed = Signal(str)

    def __init__(self, panels: list[PanelItem], out_mp4: Path, opts: dict, target_size: tuple[int, int], stage_override: str, color_mode: str, parent=None) -> None:
        super().__init__(parent)
        self._panels = panels
        self._out_mp4 = out_mp4
        self._opts = opts
        self._target_size = target_size
        self._stage_override = stage_override
        self._color_mode = color_mode

    def run(self) -> None:
        try:
            mp4_path, srt_path = export_webtoon_video(
                self._panels,
                self._out_mp4,
                mode=self._opts["mode"],
                target_size=self._target_size,
                stage_override=self._stage_override,
                color_mode=self._color_mode,
                bgm_path=self._opts["bgm_path"],
                tts_voice=self._opts["tts_voice"],
                default_panel_sec=self._opts["default_panel_sec"],
                progress_cb=lambda msg: self.status.emit(msg),
            )
            self.done.emit(mp4_path, srt_path)
        except Exception as exc:
            self.failed.emit(str(exc))


class _TimelineHistoryDialog(QDialog):
    """저장된 작업 타임라인 이력을 시간순으로 보고, 원하는 중간 저장(체크포인트)으로 복원하는 창."""

    def __init__(self, project: WebtoonProject, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("🕒 작업 타임라인 & 중간 저장 기록")
        self.resize(680, 420)
        self.selected_snapshot: Path | None = None
        self._entries = list(reversed(project.timeline))

        layout = QVBoxLayout(self)
        info = QLabel(
            f"작품: {project.title}  |  총 기록 {len(self._entries)}건  "
            f"(마지막 저장: {project.last_saved_at or '미저장'})"
        )
        info.setStyleSheet("font-weight: bold; color: #1e293b;")
        layout.addWidget(info)

        self.list_widget = QListWidget()
        for entry in self._entries:
            has_snap = bool(entry.snapshot_path and Path(entry.snapshot_path).exists())
            badge = "💾 체크포인트" if has_snap else "📝 작업 기록"
            self.list_widget.addItem(f"[{entry.timestamp}] ({entry.step_key}) {badge} — {entry.message}")
        layout.addWidget(self.list_widget, 1)

        btn_row = QHBoxLayout()
        self.btn_restore = QPushButton("⏪ 선택한 중간 저장 시점으로 복원")
        self.btn_restore.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold; padding: 7px 14px;")
        self.btn_restore.clicked.connect(self._restore_selected)
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_restore)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _restore_selected(self) -> None:
        row = self.list_widget.currentRow()
        if row < 0 or row >= len(self._entries):
            QMessageBox.information(self, "선택 필요", "복원할 체크포인트 기록을 먼저 선택해 주세요.")
            return
        snap = self._entries[row].snapshot_path
        if not snap or not Path(snap).exists():
            QMessageBox.warning(
                self,
                "체크포인트 없음",
                "선택한 항목은 단순 작업 기록입니다.\n[💾 체크포인트] 표시가 있는 중간 저장 항목을 선택해 주세요.",
            )
            return
        self.selected_snapshot = Path(snap)
        self.accept()


class _LongNovelSplitDialog(QDialog):
    """장편 소설 원고의 시대 배경·회차 분량·화당 컷 수를 확인하고 시리즈로 자동 분할하는 대화상자."""

    def __init__(
        self,
        default_title: str,
        raw_text: str,
        *,
        default_era: str = "auto",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("📚 장편 소설 자동 회차 분할 → 시리즈 일괄 생성")
        self.resize(520, 320)
        self._cleaned = clean_novel_text(raw_text)
        detected = detect_story_era(self._cleaned, override=default_era)

        layout = QVBoxLayout(self)
        info = QLabel(
            f"본문 분량: 약 {len(self._cleaned):,}자 (학술 각주·쪽번호 자동 정제 완료)\n"
            f"자동 감지된 시대 배경: [{detected['label_ko']}]"
        )
        info.setStyleSheet(
            "background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 6px; padding: 8px; color: #14532d; font-weight: bold;"
        )
        layout.addWidget(info)

        form = QFormLayout()
        self.title_edit = QLineEdit(default_title.strip() or "새 장편 웹툰")
        form.addRow("시리즈 제목:", self.title_edit)

        self.era_combo = QComboBox()
        for k, lbl in ERA_PRESETS:
            self.era_combo.addItem(lbl, k)
        ei = self.era_combo.findData(detected["key"])
        if ei >= 0:
            self.era_combo.setCurrentIndex(ei)
        form.addRow("시대 배경 고정:", self.era_combo)

        self.chars_spin = QSpinBox()
        self.chars_spin.setRange(1000, 12000)
        self.chars_spin.setSingleStep(500)
        self.chars_spin.setValue(4500)
        self.chars_spin.setSuffix(" 자 / 회차")
        self.chars_spin.valueChanged.connect(self._update_preview)
        form.addRow("회차당 분량:", self.chars_spin)

        self.panels_spin = QSpinBox()
        self.panels_spin.setRange(6, 60)
        self.panels_spin.setValue(40)
        self.panels_spin.setSuffix(" 컷 (최대)")
        self.panels_spin.valueChanged.connect(self._update_preview)
        form.addRow("회차당 최대 컷:", self.panels_spin)
        layout.addLayout(form)

        self.preview_lbl = QLabel("")
        self.preview_lbl.setStyleSheet("color: #1e40af; font-size: 12px; font-weight: bold;")
        layout.addWidget(self.preview_lbl)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("📚 회차 자동 분할 및 시리즈 생성")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)
        self._update_preview()

    def _update_preview(self) -> None:
        eps = split_novel_text_into_episodes(
            self._cleaned,
            chars_per_episode=self.chars_spin.value(),
            max_panels_per_episode=self.panels_spin.value(),
        )
        tot_panels = sum(e["recommended_panels"] for e in eps)
        self.preview_lbl.setText(
            f"예상 분할 결과: 총 {len(eps)}개 회차 (제001화 ~ 제{len(eps):03d}화 · 전체 약 {tot_panels}컷)"
        )

    def values(self) -> dict:
        return {
            "title": self.title_edit.text().strip() or "새 장편 웹툰",
            "era_setting": str(self.era_combo.currentData() or "auto"),
            "chars_per_episode": int(self.chars_spin.value()),
            "max_panels_per_episode": int(self.panels_spin.value()),
        }


class _SeriesManagerDialog(QDialog):
    """장편(1~120화+) 시리즈 바이블 & 회차 목록 관리 및 단행본 합본 PDF 내보내기 창."""

    def __init__(self, current_project: WebtoonProject, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("📚 시리즈 · 회차 통합 관리 (마스터 캐릭터/배경 공유)")
        self.resize(840, 480)
        self._current_project = current_project
        self._series_items: list[tuple] = []
        self._episodes: list[dict] = []
        self.opened_episode_path: Path | None = None

        root = QVBoxLayout(self)
        tip = QLabel(
            "• 1화~120화 장편을 하나의 시리즈로 묶어 마스터 캐릭터·배경·화풍·무드보드를 자동 공유합니다.\n"
            "• [+ 다음 화 만들기]를 누르면 이전 화의 캐릭터 시트(얼굴 고정 포함)가 100% 자동 상속됩니다."
        )
        tip.setStyleSheet("color: #334155; font-size: 12px;")
        root.addWidget(tip)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 좌측: 시리즈 목록
        left = QGroupBox("작품(시리즈) 목록")
        lv = QVBoxLayout(left)
        self.series_list = QListWidget()
        self.series_list.currentRowChanged.connect(self._on_series_selected)
        lv.addWidget(self.series_list, 1)
        btn_bind = QPushButton("➕ 현재 작업을 새 시리즈로 묶기")
        btn_bind.setStyleSheet("background: #4f46e5; color: #ffffff; font-weight: bold;")
        btn_bind.clicked.connect(self._create_series_now)
        lv.addWidget(btn_bind)

        btn_auto_novel = QPushButton("📖 장편 소설 파일 → 자동 회차 분할")
        btn_auto_novel.setStyleSheet("background: #0f766e; color: #ffffff; font-weight: bold;")
        btn_auto_novel.setToolTip("PDF·HWP·TXT 장편 소설 1개를 넣으면 자동으로 여러 회차 시리즈를 일괄 생성합니다.")
        btn_auto_novel.clicked.connect(self._import_long_novel_series)
        lv.addWidget(btn_auto_novel)
        splitter.addWidget(left)

        # 우측: 회차 목록
        right = QGroupBox("회차 목록 (1화 ~ 120화+)")
        rv = QVBoxLayout(right)
        self.ep_list = QListWidget()
        self.ep_list.itemDoubleClicked.connect(lambda _item: self._open_selected_ep())
        rv.addWidget(self.ep_list, 1)

        ep_btns = QHBoxLayout()
        btn_open_ep = QPushButton("📂 선택 회차 열기")
        btn_open_ep.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold;")
        btn_open_ep.clicked.connect(self._open_selected_ep)

        btn_next_ep = QPushButton("➕ 다음 화 만들기 (마스터 상속)")
        btn_next_ep.setStyleSheet("background: #0f766e; color: #ffffff; font-weight: bold;")
        btn_next_ep.clicked.connect(self._make_next_ep)

        btn_ep_pdfs = QPushButton("📄 화별 PDF 일괄 저장")
        btn_ep_pdfs.setStyleSheet("background: #0369a1; color: #ffffff; font-weight: bold;")
        btn_ep_pdfs.setToolTip("각 회차를 '제001화.pdf, 제002화.pdf...' 형태로 화 단위 PDF 파일로 일괄 내보냅니다.")
        btn_ep_pdfs.clicked.connect(self._export_episodes_pdfs)

        btn_omnibus = QPushButton("📕 전체 단행본 PDF")
        btn_omnibus.setStyleSheet("background: #7c3aed; color: #ffffff; font-weight: bold;")
        btn_omnibus.clicked.connect(self._export_omnibus)

        ep_btns.addWidget(btn_open_ep)
        ep_btns.addWidget(btn_next_ep, 1)
        ep_btns.addWidget(btn_ep_pdfs)
        ep_btns.addWidget(btn_omnibus)
        rv.addLayout(ep_btns)
        splitter.addWidget(right)
        splitter.setSizes([280, 520])
        root.addWidget(splitter, 1)

        close_row = QHBoxLayout()
        close_row.addStretch()
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.reject)
        close_row.addWidget(btn_close)
        root.addLayout(close_row)

        self._reload_series()

    def _reload_series(self) -> None:
        self._series_items = list_all_series()
        self.series_list.clear()
        for bible, sdir in self._series_items:
            eps = list_series_episodes(sdir)
            self.series_list.addItem(f"📚 {bible.series_title} ({len(eps)}화 · 인물 {len(bible.characters)}명)")
        if self._series_items:
            self.series_list.setCurrentRow(0)

    def _selected_series_dir(self) -> Path | None:
        row = self.series_list.currentRow()
        if 0 <= row < len(self._series_items):
            return self._series_items[row][1]
        return None

    def _on_series_selected(self, row: int) -> None:
        self.ep_list.clear()
        if row < 0 or row >= len(self._series_items):
            self._episodes = []
            return
        _bible, sdir = self._series_items[row]
        self._episodes = list_series_episodes(sdir)
        for ep in self._episodes:
            mark = "✓" if (ep["total_panels"] > 0 and ep["done_color"] >= ep["total_panels"]) else ("●" if ep["done_color"] > 0 else "○")
            self.ep_list.addItem(
                f"{mark} 제{ep['episode_number']:03d}화 — {ep['title']}  (채색 {ep['done_color']}/{ep['total_panels']}컷)"
            )

    def _create_series_now(self) -> None:
        default_name = self._current_project.title.split("제")[0].strip() or "새 웹툰 시리즈"
        name, ok = QInputDialog.getText(self, "새 시리즈 만들기", "시리즈(작품) 제목을 입력하세요:", text=default_name)
        if not ok or not name.strip():
            return
        _bible, _sdir, _proj, ep_path = create_series_from_project(name.strip(), self._current_project)
        self._reload_series()
        QMessageBox.information(
            self,
            "시리즈 생성 완료",
            f"'{name.strip()}' 시리즈 마스터 설정집과 제001화를 생성했습니다.\n이제 [+ 다음 화 만들기]로 2화~120화를 이어갈 수 있습니다.",
        )
        self.opened_episode_path = ep_path
        self.accept()

    def _import_long_novel_series(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "자동 회차 분할할 장편 소설 선택",
            "",
            "원고 문서 (*.pdf *.hwp *.hwpx *.md *.markdown *.txt *.docx);;PDF 문서 (*.pdf);;한글 문서 (*.hwp *.hwpx);;모든 파일 (*.*)",
        )
        if not path:
            return
        try:
            raw_text = load_story_document(path)
        except Exception as exc:
            QMessageBox.critical(self, "문서 불러오기 실패", str(exc))
            return
        dlg = _LongNovelSplitDialog(
            Path(path).stem,
            raw_text,
            default_era=self._current_project.era_setting,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        cfg = dlg.values()
        _bible, _sdir, ep_paths, summary = create_series_from_long_novel(
            cfg["title"],
            raw_text,
            art_style=self._current_project.art_style,
            aspect_preset=self._current_project.aspect_preset,
            era_setting=cfg["era_setting"],
            chars_per_episode=cfg["chars_per_episode"],
            max_panels_per_episode=cfg["max_panels_per_episode"],
            section_count=self._current_project.section_count,
            output_color_mode=self._current_project.output_color_mode,
            directing_notes=self._current_project.directing_notes,
        )
        self._reload_series()
        QMessageBox.information(
            self,
            "장편 자동 회차 분할 완료",
            f"'{cfg['title']}' 시리즈를 자동 생성했습니다!\n\n"
            f"• 감지/적용 시대: {summary['era_label']}\n"
            f"• 분할 회차 수: 총 {summary['episode_count']}화 (전체 약 {summary['total_panels']}컷)\n"
            f"• 추출된 주요 인물: {', '.join(summary['character_names'])}\n\n"
            f"제001화를 바로 열어 작업할 수 있습니다.",
        )
        if ep_paths:
            self.opened_episode_path = ep_paths[0]
            self.accept()

    def _open_selected_ep(self) -> None:
        row = self.ep_list.currentRow()
        if row < 0 or row >= len(self._episodes):
            QMessageBox.information(self, "회차 선택", "열어볼 회차를 먼저 선택해 주세요.")
            return
        self.opened_episode_path = Path(self._episodes[row]["path"])
        self.accept()

    def _make_next_ep(self) -> None:
        sdir = self._selected_series_dir()
        if sdir is None:
            QMessageBox.information(self, "시리즈 선택", "먼저 좌측에서 시리즈를 선택하거나 새로 만들어 주세요.")
            return
        proj, ep_path = create_next_episode(sdir)
        self.opened_episode_path = ep_path
        QMessageBox.information(
            self,
            "다음 화 생성 완료",
            f"제{proj.episode_number:03d}화가 생성되었습니다!\n마스터 캐릭터({len(proj.characters)}명)·배경·화풍·얼굴 고정 설정이 자동 상속되었습니다.",
        )
        self.accept()

    def _export_episodes_pdfs(self) -> None:
        sdir = self._selected_series_dir()
        if sdir is None or not self._episodes:
            return
        bible = self._series_items[self.series_list.currentRow()][0]
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        folder = QFileDialog.getExistingDirectory(
            self,
            f"'{bible.series_title}' 화별 PDF 일괄 저장 폴더 선택",
            str(EXPORTS_DIR),
        )
        if not folder:
            return
        ep_paths = [e["path"] for e in self._episodes]
        try:
            saved = export_series_episodes_pdfs(
                ep_paths,
                folder,
                series_title=bible.series_title,
                manga_80s_layout=(bible.aspect_preset == "manga_print_80s"),
                stage_override=self._current_project.output_stage,
                color_mode=bible.output_color_mode,
            )
        except Exception as exc:
            QMessageBox.critical(self, "화별 PDF 저장 오류", str(exc))
            return
        QMessageBox.information(
            self,
            "화별 PDF 일괄 저장 완료",
            f"총 {len(saved)}개 회차의 PDF를 화 단위로 저장했습니다!\n\n"
            f"• 저장 폴더: {folder}\n"
            f"• 파일 예시: {saved[0].name} ~ {saved[-1].name}",
        )
        os.startfile(str(folder))

    def _export_omnibus(self) -> None:
        sdir = self._selected_series_dir()
        if sdir is None or not self._episodes:
            return
        bible = self._series_items[self.series_list.currentRow()][0]
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "단행본 합본 PDF 저장",
            str(EXPORTS_DIR / f"{bible.series_title}_합본.pdf"),
            "PDF 문서 (*.pdf)",
        )
        if not path:
            return
        ep_paths = [e["path"] for e in self._episodes]
        saved = export_series_omnibus_pdf(
            ep_paths,
            path,
            title=bible.series_title,
            manga_80s_layout=(bible.aspect_preset == "manga_print_80s"),
            color_mode=bible.output_color_mode,
        )
        QMessageBox.information(self, "단행본 내보내기 완료", f"총 {len(ep_paths)}개 회차를 묶어 저장했습니다:\n{saved}")


class _HelpGuideDialog(QDialog):
    """Webtoon Studio 내장 작업 과정 안내 & README.md 마크다운 뷰어."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("❓ Webtoon Studio 작업 과정 및 사용 설명서")
        self.resize(780, 620)
        layout = QVBoxLayout(self)

        quick = QLabel(
            "⚡ 빠른 작업 흐름:  "
            "① 원고(.hwp/.md/.txt) 드래그·기획  →  "
            "② 캐릭터 시트 생성 + 🔒얼굴 고정 + 📚시리즈 묶기  →  "
            "③ 영역별(기·승·전·결) 또는 특정 단계 작화  →  "
            "④ 출력 단계·컬러/흑백 선택 후 PNG/PDF 저장"
        )
        quick.setWordWrap(True)
        quick.setStyleSheet(
            "background: #eef2ff; color: #312e81; border: 1px solid #c7d2fe; "
            "border-radius: 6px; padding: 8px 10px; font-weight: 600; font-size: 12px;"
        )
        layout.addWidget(quick)

        viewer = QTextBrowser()
        viewer.setOpenExternalLinks(True)
        readme_path = Path(__file__).resolve().parent / "README.md"
        if readme_path.exists():
            viewer.setMarkdown(readme_path.read_text(encoding="utf-8"))
        else:
            viewer.setPlainText("사용 설명서(README.md) 파일을 찾을 수 없습니다.")
        layout.addWidget(viewer, 1)

        close_row = QHBoxLayout()
        close_row.addStretch()
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.accept)
        close_row.addWidget(btn_close)
        layout.addLayout(close_row)


class WebtoonStudioWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Webtoon Studio - 소설·이미지 7단계 웹툰 제작 스튜디오")
        self.resize(1220, 860)
        self.setAcceptDrops(True)

        icon_path = ensure_icon()
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._settings = load_studio_settings()
        self._project = WebtoonProject()
        self._project_path: Path | None = None
        self._worker: _WorkerThread | None = None
        self._active_stage: StageName = "color"
        self._last_export_path: Path | None = None
        self._syncing_ui = False
        self._timeline_buttons: dict[str, QPushButton] = {}
        self._timeline_steps_cache: list[dict] = []

        self._setup_ui()
        self._setup_menu_bar()
        self._apply_style()
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        self.btn_open_export.setEnabled(True)
        # 앱 실행 시 항상 깨끗한 빈 상태로 시작 (이전 작업은 메뉴 [최근 연 파일/폴더] 또는 [열기]/[시리즈]로 불러오기)
        self._reset_workspace_clean(status_msg="새 작업 준비됨 — 원고를 열거나 [파일 → 최근 연 파일/폴더]·[📚 시리즈/회차]로 이전 작업을 불러오세요.")

    # ------------------------------------------------------------------
    # 상단 메뉴바 (파일 · 최근 연 파일 · 최근 연 폴더 · 도움말)
    # ------------------------------------------------------------------
    def _setup_menu_bar(self) -> None:
        mbar = self.menuBar()
        file_menu = mbar.addMenu("파일(&F)")

        act_new = QAction("🆕 새 작업 (메모리 초기화)", self)
        act_new.setShortcut("Ctrl+N")
        act_new.triggered.connect(self._new_project)
        file_menu.addAction(act_new)

        act_open = QAction("📂 프로젝트 열기...", self)
        act_open.setShortcut("Ctrl+O")
        act_open.triggered.connect(self._open_project)
        file_menu.addAction(act_open)

        act_series = QAction("📚 시리즈 · 회차 관리...", self)
        act_series.triggered.connect(self._open_series_manager)
        file_menu.addAction(act_series)

        file_menu.addSeparator()
        self.recent_files_menu = file_menu.addMenu("🕒 최근 연 파일")
        self.recent_folders_menu = file_menu.addMenu("📁 최근 연 폴더")
        file_menu.addSeparator()

        act_save = QAction("💾 저장", self)
        act_save.setShortcut("Ctrl+S")
        act_save.triggered.connect(self._save_project)
        file_menu.addAction(act_save)

        act_save_as = QAction("💾 다른 이름으로 저장...", self)
        act_save_as.setShortcut("Ctrl+Shift+S")
        act_save_as.triggered.connect(self._save_project_as)
        file_menu.addAction(act_save_as)

        file_menu.addSeparator()
        act_quit = QAction("종료", self)
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        help_menu = mbar.addMenu("도움말(&H)")
        act_help = QAction("❓ 사용법 및 작업 과정 (F1)", self)
        act_help.triggered.connect(self._open_help_guide)
        help_menu.addAction(act_help)

        self._rebuild_recent_menus()

    def _rebuild_recent_menus(self) -> None:
        if not hasattr(self, "recent_files_menu"):
            return
        self.recent_files_menu.clear()
        r_files = [str(x) for x in self._settings.get("recent_files", []) if str(x)]
        if r_files:
            for fp in r_files:
                p = Path(fp)
                label = f"{p.name}   ({p.parent})"
                act = QAction(label, self)
                act.triggered.connect(lambda _checked=False, path_str=fp: self._load_project_from_path(path_str))
                self.recent_files_menu.addAction(act)
            self.recent_files_menu.addSeparator()
            act_clear_f = QAction("최근 파일 목록 비우기", self)
            act_clear_f.triggered.connect(self._clear_recent_files)
            self.recent_files_menu.addAction(act_clear_f)
        else:
            empty_f = QAction("(최근 연 파일 없음)", self)
            empty_f.setEnabled(False)
            self.recent_files_menu.addAction(empty_f)

        self.recent_folders_menu.clear()
        r_folders = [str(x) for x in self._settings.get("recent_folders", []) if str(x)]
        if r_folders:
            for dp in r_folders:
                act = QAction(dp, self)
                act.triggered.connect(lambda _checked=False, dir_str=dp: self._open_recent_folder(dir_str))
                self.recent_folders_menu.addAction(act)
            self.recent_folders_menu.addSeparator()
            act_clear_d = QAction("최근 폴더 목록 비우기", self)
            act_clear_d.triggered.connect(self._clear_recent_folders)
            self.recent_folders_menu.addAction(act_clear_d)
        else:
            empty_d = QAction("(최근 연 폴더 없음)", self)
            empty_d.setEnabled(False)
            self.recent_folders_menu.addAction(empty_d)

        # 상단 툴바 '최근 작업' 드롭다운 버튼 메뉴도 동일하게 동기화
        if hasattr(self, "recent_btn_menu"):
            self.recent_btn_menu.clear()
            sub_f = self.recent_btn_menu.addMenu("🕒 최근 연 파일")
            for a in self.recent_files_menu.actions():
                sub_f.addAction(a)
            sub_d = self.recent_btn_menu.addMenu("📁 최근 연 폴더")
            for a in self.recent_folders_menu.actions():
                sub_d.addAction(a)

    def _clear_recent_files(self) -> None:
        self._settings["recent_files"] = []
        save_studio_settings(self._settings)
        self._rebuild_recent_menus()

    def _clear_recent_folders(self) -> None:
        self._settings["recent_folders"] = []
        save_studio_settings(self._settings)
        self._rebuild_recent_menus()

    def _open_recent_folder(self, folder_str: str) -> None:
        folder = Path(folder_str)
        if not folder.exists():
            QMessageBox.warning(self, "폴더 없음", f"폴더를 찾을 수 없습니다:\n{folder_str}")
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"폴더에서 프로젝트/원고 열기 ({folder.name})",
            str(folder),
            "Webtoon 프로젝트 및 원고 (*.wtproj.json *.json *.pdf *.hwp *.hwpx *.md *.txt *.docx);;Webtoon 프로젝트 (*.wtproj.json *.json);;모든 파일 (*.*)",
        )
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() == ".json":
            self._load_project_from_path(p)
        else:
            try:
                txt = load_story_document(p)
                self._after_novel_loaded(p, txt)
            except Exception as exc:
                QMessageBox.critical(self, "문서 불러오기 실패", str(exc))

    # ------------------------------------------------------------------
    # 전체 UI 레이아웃
    # ------------------------------------------------------------------
    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(8)
        root.setContentsMargins(12, 10, 12, 10)

        # 상단 프로젝트 / 시리즈 / AI 엔진 / 화풍 공용 바
        top_bar = QHBoxLayout()
        btn_series = QPushButton("📚 시리즈/회차")
        btn_series.setStyleSheet("background: #4f46e5; color: #ffffff; font-weight: bold;")
        btn_series.setToolTip("1~120화 장편 시리즈 마스터 설정집·회차 관리·다음 화 자동 상속·단행본 PDF")
        btn_series.clicked.connect(self._open_series_manager)
        btn_new = QPushButton("🆕 새 작업")
        btn_new.setToolTip("기존 작업 내용을 메모리에서 완전히 제거하고 깨끗한 새 작업을 시작합니다 (Ctrl+N)")
        btn_new.clicked.connect(self._new_project)
        btn_open = QPushButton("📂 열기...")
        btn_open.clicked.connect(self._open_project)
        btn_recent = QPushButton("🕒 최근")
        btn_recent.setToolTip("최근 연 프로젝트 파일 및 최근 연 폴더에서 바로 이어하기")
        self.recent_btn_menu = QMenu(btn_recent)
        btn_recent.setMenu(self.recent_btn_menu)
        btn_save = QPushButton("💾 저장")
        btn_save.clicked.connect(self._save_project)

        self.engine_combo = QComboBox()
        self.engine_combo.addItem("하이브리드 (Gemini 우선 · 미설정 시 RTX 5060 Ti 자동)", "hybrid")
        self.engine_combo.addItem("🌟 Gemini 기획 + RTX 5060 Ti 작화 (내용 정확 + 그림 무료)", "gemini_plan_rtx_draw")
        self.engine_combo.addItem("로컬 RTX 5060 Ti (무료 GPU AI · Animagine XL)", "local_rtx")
        self.engine_combo.addItem("Gemini API 전용 (최고 화질 · 캐릭터 일관성)", "gemini")
        self.engine_combo.addItem("로컬 고속 스타일러 (사진→웹툰 즉시 필터)", "local_fast")
        idx_eng = self.engine_combo.findData(self._settings.get("engine_mode", "hybrid"))
        if idx_eng >= 0:
            self.engine_combo.setCurrentIndex(idx_eng)
        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)

        self.style_combo = QComboBox()
        for key, lbl in ART_STYLES:
            self.style_combo.addItem(lbl, key)
        self.style_combo.currentIndexChanged.connect(self._on_style_or_aspect_changed)

        self.aspect_combo = QComboBox()
        for key, lbl, _sz in ASPECT_PRESETS:
            self.aspect_combo.addItem(lbl, key)
        self.aspect_combo.currentIndexChanged.connect(self._on_style_or_aspect_changed)

        btn_api = QPushButton("🔑 API/GPU 설정")
        btn_api.clicked.connect(self._open_api_dialog)

        btn_help = QPushButton("❓ 사용법")
        btn_help.setStyleSheet("background: #eef2ff; color: #3730a3; border: 1px solid #c7d2fe; font-weight: bold;")
        btn_help.setToolTip("Webtoon Studio 전체 작업 과정 및 사용 설명서 열기 (F1)")
        btn_help.setShortcut("F1")
        btn_help.clicked.connect(self._open_help_guide)

        top_bar.addWidget(btn_series)
        top_bar.addWidget(btn_new)
        top_bar.addWidget(btn_open)
        top_bar.addWidget(btn_recent)
        top_bar.addWidget(btn_save)
        top_bar.addSpacing(8)
        top_bar.addWidget(QLabel("엔진:"))
        top_bar.addWidget(self.engine_combo, 1)
        top_bar.addWidget(QLabel("화풍:"))
        top_bar.addWidget(self.style_combo, 1)
        top_bar.addWidget(QLabel("규격:"))
        top_bar.addWidget(self.aspect_combo)
        top_bar.addWidget(btn_api)
        top_bar.addWidget(btn_help)
        root.addLayout(top_bar)

        # 7단계 인터랙티브 공정 타임라인 & 중간 저장 / 이어하기 바
        timeline_frame = QFrame()
        timeline_frame.setStyleSheet(
            "QFrame { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; }"
        )
        tl_v = QVBoxLayout(timeline_frame)
        tl_v.setContentsMargins(10, 8, 10, 8)
        tl_v.setSpacing(6)

        steps_row = QHBoxLayout()
        steps_row.setSpacing(4)
        step_keys = [
            ("story", "1. 스토리"),
            ("design", "2. 캐릭터·배경"),
            ("conti", "3. 콘티"),
            ("sketch", "4. 밑그림"),
            ("lineart", "5. 선화"),
            ("color", "6. 채색"),
            ("compose", "7. 연출·대사"),
        ]
        for idx, (skey, slbl) in enumerate(step_keys):
            btn = QPushButton(f"○ {slbl}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _chk=False, k=skey: self._jump_to_pipeline_step(k))
            self._timeline_buttons[skey] = btn
            steps_row.addWidget(btn, 1)
            if idx < len(step_keys) - 1:
                arr = QLabel("→")
                arr.setStyleSheet("color: #94a3b8; font-weight: bold; border: none;")
                steps_row.addWidget(arr)
        tl_v.addLayout(steps_row)

        resume_row = QHBoxLayout()
        self.next_step_lbl = QLabel("▶ 다음 추천 작업: 1. 스토리 구상을 시작하세요.")
        self.next_step_lbl.setStyleSheet("color: #1e3a8a; font-weight: 600; font-size: 12px; border: none;")

        self.btn_resume_next = QPushButton("▶ 다음 작업 바로 이어하기")
        self.btn_resume_next.setStyleSheet(
            "background: #4f46e5; color: #ffffff; font-weight: bold; padding: 5px 12px; border-radius: 5px;"
        )
        self.btn_resume_next.clicked.connect(self._resume_recommended_step)

        self.btn_checkpoint = QPushButton("💾 현재 단계 중간 저장")
        self.btn_checkpoint.setStyleSheet(
            "background: #0f766e; color: #ffffff; font-weight: bold; padding: 5px 12px; border-radius: 5px;"
        )
        self.btn_checkpoint.clicked.connect(self._save_manual_checkpoint)

        self.btn_history = QPushButton("🕒 타임라인 기록 (0)")
        self.btn_history.clicked.connect(self._open_timeline_history)

        resume_row.addWidget(self.next_step_lbl, 1)
        resume_row.addWidget(self.btn_resume_next)
        resume_row.addWidget(self.btn_checkpoint)
        resume_row.addWidget(self.btn_history)
        tl_v.addLayout(resume_row)
        root.addWidget(timeline_frame)

        # 현재 탭 맞춤형 1줄 작업 가이드 배너
        self.step_guide_lbl = QLabel("")
        self.step_guide_lbl.setStyleSheet(
            "background: #f0f9ff; color: #0c4a6e; border: 1px solid #bae6fd; "
            "border-radius: 6px; padding: 5px 10px; font-size: 12px;"
        )
        root.addWidget(self.step_guide_lbl)

        # 메인 4개 제작 공정 탭
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_story_tab(), "📝 1. 시작 & 스토리 구상")
        self.tabs.addTab(self._build_design_tab(), "🎨 2. 캐릭터 & 배경 디자인")
        self.tabs.addTab(self._build_stage_tab(), "✏️ 3. 콘티 → 밑그림 → 선화 → 채색")
        self.tabs.addTab(self._build_compose_tab(), "💬 4. 연출 · 말풍선 · 효과음 & 내보내기")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs, 1)
        self._update_step_guide(0)

        # 하단 진행 상태 바
        footer = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.btn_open_export = QPushButton("결과 열기")
        self.btn_open_export.setEnabled(False)
        self.btn_open_export.clicked.connect(self._open_last_export)
        footer.addWidget(self.progress_bar, 1)
        footer.addWidget(self.btn_open_export)
        root.addLayout(footer)

        self.status_lbl = QLabel("준비됨 — 소설, 콘셉트, 또는 사진을 올려 웹툰 제작을 시작해 보세요.")
        self.status_lbl.setStyleSheet("color: #334155; font-size: 12px;")
        root.addWidget(self.status_lbl)

    # ------------------------------------------------------------------
    # 탭 1: 시작 & 스토리 구상
    # ------------------------------------------------------------------
    def _build_story_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        # 시작 모드 선택
        grp_mode = QGroupBox("작업 시작 방식 선택")
        m_row = QHBoxLayout(grp_mode)
        self.rb_novel = QRadioButton("📖 소설 한 장면 / 전체 → 웹툰화")
        self.rb_concept = QRadioButton("💡 콘셉트 제시 → 창작 스토리 구상부터 웹툰화")
        self.rb_image = QRadioButton("🖼 사진 / 그림 → 웹툰 4단계 변환 (콘티·밑그림·선화·채색)")
        self.rb_novel.setChecked(True)
        self.input_mode_group = QButtonGroup(self)
        self.input_mode_group.addButton(self.rb_novel, 0)
        self.input_mode_group.addButton(self.rb_concept, 1)
        self.input_mode_group.addButton(self.rb_image, 2)
        m_row.addWidget(self.rb_novel)
        m_row.addWidget(self.rb_concept)
        m_row.addWidget(self.rb_image)
        m_row.addStretch()
        layout.addWidget(grp_mode)

        # 입력 영역 (텍스트 + 사진 파일)
        grp_in = QGroupBox("원고 / 콘셉트 / 원본 이미지 입력 (파일 드래그 가능)")
        in_v = QVBoxLayout(grp_in)

        img_row = QHBoxLayout()
        self.src_img_input = QLineEdit()
        self.src_img_input.setPlaceholderText("(사진→웹툰 모드 또는 참조 이미지) 로컬 사진/그림 파일 선택 또는 창으로 드래그")
        btn_pick_img = QPushButton("이미지 선택...")
        btn_pick_img.clicked.connect(self._pick_source_image)
        btn_load_txt = QPushButton("원고 열기 (.pdf/.hwp/.md/.txt)...")
        btn_load_txt.clicked.connect(self._load_novel_txt)
        img_row.addWidget(QLabel("원본 이미지:"))
        img_row.addWidget(self.src_img_input, 1)
        img_row.addWidget(btn_pick_img)
        img_row.addWidget(btn_load_txt)
        in_v.addLayout(img_row)

        self.source_text_edit = QPlainTextEdit()
        self.source_text_edit.setPlaceholderText(
            "• [소설→웹툰화]: 소설 텍스트를 붙여넣거나 .pdf / .hwp / .hwpx / .md / .txt / .docx 파일을 끌어다 놓으세요.\n"
            "• [콘셉트 창작]: 예) '조선시대 서당에서 시를 쓰던 소녀가 현대의 국어 교실로 타임슬립하는 감동 성장 웹툰'\n"
            "• [사진→웹툰화]: 위에서 사진/그림을 선택하고 아래에 넣고 싶은 대사나 장면 설명(선택)을 적어주세요."
        )
        self.source_text_edit.setMinimumHeight(95)
        in_v.addWidget(self.source_text_edit, 1)

        ctrl_row = QHBoxLayout()
        self.panel_count_spin = QSpinBox()
        self.panel_count_spin.setRange(1, 60)
        self.panel_count_spin.setValue(6)
        self.panel_count_spin.setToolTip("압축 웹툰 8~16컷, 정식 웹소설 1화(5,000자) 기준 40~60컷 추천")

        self.section_count_combo = QComboBox()
        self.section_count_combo.addItem("4개 영역 (기·승·전·결 — 추천)", 4)
        self.section_count_combo.addItem("5개 영역 (발단·전개·위기·절정·결말)", 5)
        self.section_count_combo.addItem("6개 영역 (도입·전개1·전개2·위기·절정·결말)", 6)
        self.section_count_combo.currentIndexChanged.connect(self._on_section_count_changed)

        self.era_combo = QComboBox()
        for k, lbl in ERA_PRESETS:
            self.era_combo.addItem(lbl, k)
        self.era_combo.setToolTip(
            "소설의 시대 배경을 자동 감지하거나 수동 고정합니다. 고전 사극(명나라/조선) 선택 시 현대 의상·건물이 자동 차단됩니다."
        )
        self.era_combo.currentIndexChanged.connect(self._on_era_changed)

        era_row = QHBoxLayout()
        era_row.addWidget(QLabel("시대 배경:"))
        era_row.addWidget(self.era_combo, 1)
        self.btn_auto_split_series = QPushButton("📚 장편 자동 회차 분할 → 시리즈 생성")
        self.btn_auto_split_series.setStyleSheet(
            "background: #0369a1; color: #ffffff; font-weight: bold; padding: 7px 14px; border-radius: 6px;"
        )
        self.btn_auto_split_series.setToolTip(
            "긴 장편 소설(PDF·HWP·TXT)을 자동으로 여러 회차(제001화~제0XX화)로 나누어 시리즈를 일괄 생성합니다."
        )
        self.btn_auto_split_series.clicked.connect(self._run_auto_split_long_novel)
        era_row.addWidget(self.btn_auto_split_series)
        in_v.addLayout(era_row)

        self.deliverable_combo = QComboBox()
        for dkey, dlbl in OUTPUT_DELIVERABLES:
            self.deliverable_combo.addItem(dlbl, dkey)
        self.deliverable_combo.setCurrentIndex(2)
        self.deliverable_combo.setToolTip("원클릭 완성 후 생성할 최종 결과물(웹툰만 / 영상만 / 웹툰+영상 같이)을 선택합니다.")

        self.btn_plan_story = QPushButton("✨ 1단계: 스토리 · 캐릭터 · 컷 콘티 기획 생성")
        self.btn_plan_story.setStyleSheet(
            "background: #0f766e; color: #ffffff; font-weight: bold; padding: 10px 18px; border-radius: 6px;"
        )
        self.btn_plan_story.clicked.connect(self._run_story_planning)

        self.btn_one_click = QPushButton("🚀 원클릭 전체 공정 자동 완성 (기획 → 4단계 작화 → 연출)")
        self.btn_one_click.setStyleSheet(
            "background: #4f46e5; color: #ffffff; font-weight: bold; padding: 10px 22px; border-radius: 6px; font-size: 13px;"
        )
        self.btn_one_click.clicked.connect(self._run_one_click_pipeline)

        ctrl_row.addWidget(QLabel("목표 컷 수:"))
        ctrl_row.addWidget(self.panel_count_spin)
        ctrl_row.addWidget(QLabel("영역 분할:"))
        ctrl_row.addWidget(self.section_count_combo)
        ctrl_row.addWidget(QLabel("결과물:"))
        ctrl_row.addWidget(self.deliverable_combo)
        ctrl_row.addWidget(self.btn_plan_story)
        ctrl_row.addWidget(self.btn_one_click, 1)
        in_v.addLayout(ctrl_row)
        layout.addWidget(grp_in, 1)

        # 화풍 무드보드 & 연출 스타일 가이드
        grp_ref = QGroupBox("🎨 화풍 무드보드(색감·분위기 참고 이미지) & 연출 가이드")
        ref_form = QFormLayout(grp_ref)

        mood_row = QHBoxLayout()
        self.mood_list_lbl = QLabel("등록된 무드보드 없음 (선택 사항 — 1~2장 등록 시 전체 컷 색감·화풍 통일)")
        self.mood_list_lbl.setStyleSheet("color: #475569; font-size: 12px;")
        btn_add_mood = QPushButton("무드보드 이미지 추가...")
        btn_add_mood.clicked.connect(self._add_style_moodboard)
        btn_clr_mood = QPushButton("비우기")
        btn_clr_mood.clicked.connect(self._clear_style_moodboard)
        mood_row.addWidget(self.mood_list_lbl, 1)
        mood_row.addWidget(btn_add_mood)
        mood_row.addWidget(btn_clr_mood)
        ref_form.addRow("화풍 무드보드:", mood_row)

        dir_row = QHBoxLayout()
        self.dir_preset_combo = QComboBox()
        for val, lbl in DIRECTING_PRESETS:
            self.dir_preset_combo.addItem(lbl, val)
        self.dir_preset_combo.currentIndexChanged.connect(self._on_dir_preset_changed)
        self.dir_notes_edit = QLineEdit()
        self.dir_notes_edit.setPlaceholderText("예: 한 말풍선 1~2줄, 여백 넉넉하게, 서정적인 문학 강의 분위기")
        self.dir_notes_edit.editingFinished.connect(self._sync_project_meta_from_ui)
        dir_row.addWidget(self.dir_preset_combo)
        dir_row.addWidget(self.dir_notes_edit, 1)
        ref_form.addRow("연출 가이드:", dir_row)
        layout.addWidget(grp_ref)

        # 기획 결과 요약
        grp_syn = QGroupBox("생성된 작품 제목 & 스토리 시놉시스")
        syn_form = QFormLayout(grp_syn)
        self.proj_title_edit = QLineEdit()
        self.proj_title_edit.editingFinished.connect(self._sync_project_meta_from_ui)
        self.proj_synopsis_edit = QPlainTextEdit()
        self.proj_synopsis_edit.setMaximumHeight(95)
        self.proj_synopsis_edit.textChanged.connect(self._sync_project_meta_from_ui)
        syn_form.addRow("작품 제목:", self.proj_title_edit)
        syn_form.addRow("줄거리 요약:", self.proj_synopsis_edit)
        layout.addWidget(grp_syn)
        return tab

    # ------------------------------------------------------------------
    # 탭 2: 캐릭터 & 배경 디자인
    # ------------------------------------------------------------------
    def _build_design_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 좌측: 캐릭터 디자인
        char_box = QGroupBox("캐릭터 디자인 시트 (컷 생성 시 얼굴·의상 일관성 참조)")
        cv = QVBoxLayout(char_box)
        self.char_list = QListWidget()
        self.char_list.setMaximumHeight(110)
        self.char_list.currentRowChanged.connect(self._on_char_selected)
        cv.addWidget(self.char_list)

        c_btns = QHBoxLayout()
        btn_c_auto = QPushButton("🔍 원고에서 인물 자동 분석")
        btn_c_auto.setToolTip("1단계에 입력된 소설 텍스트에서 등장인물과 성별·역할을 자동으로 분석해 저장합니다.")
        btn_c_auto.clicked.connect(self._auto_analyze_characters)
        btn_c_add = QPushButton("추가")
        btn_c_add.clicked.connect(self._add_character)
        btn_c_del = QPushButton("삭제")
        btn_c_del.clicked.connect(self._del_character)
        self.btn_gen_char = QPushButton("🎨 캐릭터 시트 그리기")
        self.btn_gen_char.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold;")
        self.btn_gen_char.clicked.connect(self._generate_character_sheet)
        c_btns.addWidget(btn_c_auto)
        c_btns.addWidget(btn_c_add)
        c_btns.addWidget(btn_c_del)
        c_btns.addWidget(self.btn_gen_char, 1)
        cv.addLayout(c_btns)

        c_form = QFormLayout()
        self.char_name_edit = QLineEdit()
        self.char_role_edit = QLineEdit()
        self.char_gender_combo = QComboBox()
        self.char_gender_combo.addItem("자동 / 미지정", "")
        self.char_gender_combo.addItem("남성 고정 (1boy — 여자 출현 차단)", "male")
        self.char_gender_combo.addItem("여성 고정 (1girl)", "female")
        self.char_app_edit = QPlainTextEdit()
        self.char_app_edit.setMaximumHeight(68)
        self.char_name_edit.editingFinished.connect(self._save_current_char)
        self.char_role_edit.editingFinished.connect(self._save_current_char)
        self.char_gender_combo.currentIndexChanged.connect(self._save_current_char)
        self.char_app_edit.textChanged.connect(self._save_current_char)
        c_form.addRow("이름:", self.char_name_edit)
        c_form.addRow("역할:", self.char_role_edit)
        c_form.addRow("성별 고정:", self.char_gender_combo)
        c_form.addRow("외형·의상:", self.char_app_edit)
        cv.addLayout(c_form)

        self.char_preview = QLabel("캐릭터 시트 미리보기")
        self.char_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.char_preview.setMinimumHeight(220)
        self.char_preview.setStyleSheet("background: #f1f5f9; border: 1px dashed #cbd5e1; border-radius: 6px;")
        cv.addWidget(self.char_preview, 1)

        # RTX 5060 Ti 로컬 IP-Adapter 얼굴 고정 + 시리즈 마스터 동기화 바
        ip_row = QHBoxLayout()
        self.cb_ip_adapter = QCheckBox("🔒 RTX 얼굴 고정 (IP-Adapter)")
        self.cb_ip_adapter.setChecked(True)
        self.cb_ip_adapter.setToolTip(
            "캐릭터 시트 이미지를 참조해 RTX 5060 Ti 로컬 작화 시 모든 컷에서 동일 얼굴·의상을 유지합니다."
        )
        self.cb_ip_adapter.toggled.connect(self._on_ip_adapter_changed)
        self.ip_scale_spin = QDoubleSpinBox()
        self.ip_scale_spin.setRange(0.25, 0.90)
        self.ip_scale_spin.setSingleStep(0.05)
        self.ip_scale_spin.setValue(0.60)
        self.ip_scale_spin.setToolTip("얼굴 고정 강도 (추천: 0.55~0.65)")
        self.ip_scale_spin.valueChanged.connect(self._on_ip_adapter_changed)
        btn_sync_bible = QPushButton("🔄 시리즈 마스터 동기화")
        btn_sync_bible.setToolTip("현재 캐릭터·배경 시트를 시리즈 전체(1~120화)에 공유합니다.")
        btn_sync_bible.clicked.connect(self._sync_to_series_bible)
        ip_row.addWidget(self.cb_ip_adapter)
        ip_row.addWidget(QLabel("강도:"))
        ip_row.addWidget(self.ip_scale_spin)
        ip_row.addWidget(btn_sync_bible)
        cv.addLayout(ip_row)
        splitter.addWidget(char_box)

        # 우측: 배경 디자인
        bg_box = QGroupBox("배경 디자인 시트 (장소·조명·분위기 통일)")
        bv = QVBoxLayout(bg_box)
        self.bg_list = QListWidget()
        self.bg_list.setMaximumHeight(110)
        self.bg_list.currentRowChanged.connect(self._on_bg_selected)
        bv.addWidget(self.bg_list)

        b_btns = QHBoxLayout()
        btn_b_add = QPushButton("배경 추가")
        btn_b_add.clicked.connect(self._add_background)
        btn_b_del = QPushButton("삭제")
        btn_b_del.clicked.connect(self._del_background)
        self.btn_gen_bg = QPushButton("🏞 배경 시트 그리기")
        self.btn_gen_bg.setStyleSheet("background: #0f766e; color: #ffffff; font-weight: bold;")
        self.btn_gen_bg.clicked.connect(self._generate_background_sheet)
        b_btns.addWidget(btn_b_add)
        b_btns.addWidget(btn_b_del)
        b_btns.addWidget(self.btn_gen_bg, 1)
        bv.addLayout(b_btns)

        b_form = QFormLayout()
        self.bg_name_edit = QLineEdit()
        self.bg_mood_edit = QLineEdit()
        self.bg_desc_edit = QPlainTextEdit()
        self.bg_desc_edit.setMaximumHeight(70)
        self.bg_name_edit.editingFinished.connect(self._save_current_bg)
        self.bg_mood_edit.editingFinished.connect(self._save_current_bg)
        self.bg_desc_edit.textChanged.connect(self._save_current_bg)
        b_form.addRow("배경명:", self.bg_name_edit)
        b_form.addRow("분위기:", self.bg_mood_edit)
        b_form.addRow("묘사:", self.bg_desc_edit)
        bv.addLayout(b_form)

        self.bg_preview = QLabel("배경 시트 미리보기")
        self.bg_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bg_preview.setMinimumHeight(240)
        self.bg_preview.setStyleSheet("background: #f1f5f9; border: 1px dashed #cbd5e1; border-radius: 6px;")
        bv.addWidget(self.bg_preview, 1)
        splitter.addWidget(bg_box)

        layout.addWidget(splitter, 1)
        return tab

    # ------------------------------------------------------------------
    # 탭 3: 콘티 → 밑그림 → 선화 → 채색 (컷별 4단계 작업실)
    # ------------------------------------------------------------------
    def _build_stage_tab(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 좌측: 컷 리스트 + 컷 프롬프트
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)

        grp_list = QGroupBox("영역별 컷 목록 (기·승·전·결 분할 작화)")
        gl = QVBoxLayout(grp_list)
        sec_row = QHBoxLayout()
        self.stage_section_combo = QComboBox()
        self.stage_section_combo.currentIndexChanged.connect(self._on_stage_section_filter_changed)
        sec_row.addWidget(QLabel("작업 영역:"))
        sec_row.addWidget(self.stage_section_combo, 1)
        gl.addLayout(sec_row)

        self.stage_panel_list = QListWidget()
        self.stage_panel_list.currentRowChanged.connect(self._on_stage_panel_selected)
        gl.addWidget(self.stage_panel_list, 1)
        p_btns = QHBoxLayout()
        btn_p_add = QPushButton("+ 컷 추가")
        btn_p_add.clicked.connect(self._add_panel)
        btn_p_del = QPushButton("선택 컷 삭제")
        btn_p_del.clicked.connect(self._del_panel)
        p_btns.addWidget(btn_p_add)
        p_btns.addWidget(btn_p_del)
        gl.addLayout(p_btns)
        lv.addWidget(grp_list, 1)

        grp_desc = QGroupBox("선택 컷 연출 & 작화 프롬프트")
        df = QFormLayout(grp_desc)
        self.panel_title_edit = QLineEdit()
        self.panel_camera_edit = QLineEdit()
        self.panel_desc_edit = QPlainTextEdit()
        self.panel_desc_edit.setMaximumHeight(68)
        self.panel_prompt_edit = QPlainTextEdit()
        self.panel_prompt_edit.setMaximumHeight(76)
        self.panel_title_edit.editingFinished.connect(self._save_current_panel_meta)
        self.panel_camera_edit.editingFinished.connect(self._save_current_panel_meta)
        self.panel_desc_edit.textChanged.connect(self._save_current_panel_meta)
        self.panel_prompt_edit.textChanged.connect(self._save_current_panel_meta)
        df.addRow("컷 제목:", self.panel_title_edit)
        df.addRow("카메라:", self.panel_camera_edit)
        df.addRow("장면 설명:", self.panel_desc_edit)
        df.addRow("AI 프롬프트:", self.panel_prompt_edit)
        lv.addWidget(grp_desc)
        splitter.addWidget(left)

        # 우측: 4단계 공정 선택 + 대형 미리보기 + 생성 버튼
        right = QGroupBox("4단계 작화 공정 (콘티 → 밑그림 → 선화 → 채색)")
        rv = QVBoxLayout(right)

        stage_bar = QHBoxLayout()
        self.stage_btn_group = QButtonGroup(self)
        self._stage_radios: dict[StageName, QRadioButton] = {}
        for idx, st in enumerate(STAGE_ORDER):
            rb = QRadioButton(STAGE_LABELS[st])
            if st == "color":
                rb.setChecked(True)
            self.stage_btn_group.addButton(rb, idx)
            self._stage_radios[st] = rb
            stage_bar.addWidget(rb)
        self.stage_btn_group.idClicked.connect(self._on_stage_radio_changed)
        stage_bar.addStretch()
        rv.addLayout(stage_bar)

        self.stage_preview = QLabel("컷을 선택하고 아래 생성 버튼을 누르면 단계별 작화가 표시됩니다.")
        self.stage_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stage_preview.setMinimumSize(420, 420)
        self.stage_preview.setStyleSheet("background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 8px;")
        rv.addWidget(self.stage_preview, 1)

        gen_row = QHBoxLayout()
        self.btn_gen_single_stage = QPushButton("✏️ 현재 컷·단계만")
        self.btn_gen_single_stage.clicked.connect(self._run_generate_current_stage)

        self.btn_gen_stage_only_batch = QPushButton("🎯 선택 단계만 영역 일괄")
        self.btn_gen_stage_only_batch.setStyleSheet("background: #d97706; color: #ffffff; font-weight: bold; padding: 8px 12px;")
        self.btn_gen_stage_only_batch.setToolTip(
            "상단에서 고른 특정 작업(콘티/밑그림·스케치/선화·선따기/채색) 1가지만 선택 영역(또는 전체)에 일괄 적용합니다."
        )
        self.btn_gen_stage_only_batch.clicked.connect(self._run_generate_stage_only_batch)

        self.btn_gen_panel_all = QPushButton("🎨 선택 컷 4단계")
        self.btn_gen_panel_all.setStyleSheet("background: #0f766e; color: #ffffff; font-weight: bold; padding: 8px 10px;")
        self.btn_gen_panel_all.clicked.connect(self._run_generate_panel_all_stages)

        self.btn_gen_section_all = QPushButton("📑 선택 영역 4단계")
        self.btn_gen_section_all.setStyleSheet("background: #4f46e5; color: #ffffff; font-weight: bold; padding: 8px 12px;")
        self.btn_gen_section_all.setToolTip("좌측 [작업 영역]에서 고른 1개 영역(예: 기 15컷)의 4단계를 일괄 생성합니다.")
        self.btn_gen_section_all.clicked.connect(self._run_generate_selected_section)

        self.btn_gen_all_panels = QPushButton("🚀 전체 컷 4단계")
        self.btn_gen_all_panels.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold; padding: 8px 10px;")
        self.btn_gen_all_panels.clicked.connect(self._run_generate_all_panels)

        gen_row.addWidget(self.btn_gen_single_stage)
        gen_row.addWidget(self.btn_gen_stage_only_batch, 1)
        gen_row.addWidget(self.btn_gen_panel_all)
        gen_row.addWidget(self.btn_gen_section_all, 1)
        gen_row.addWidget(self.btn_gen_all_panels)
        rv.addLayout(gen_row)

        splitter.addWidget(right)
        splitter.setSizes([430, 740])
        layout.addWidget(splitter)
        return tab

    # ------------------------------------------------------------------
    # 탭 4: 연출 · 말풍선 · 효과음 & 최종 내보내기
    # ------------------------------------------------------------------
    def _build_compose_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 좌측 컨트롤
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)

        top_sel = QHBoxLayout()
        self.compose_panel_combo = QComboBox()
        self.compose_panel_combo.currentIndexChanged.connect(self._on_compose_panel_changed)
        self.effect_combo = QComboBox()
        for key, lbl in EFFECT_PRESETS:
            self.effect_combo.addItem(lbl, key)
        self.effect_combo.currentIndexChanged.connect(self._on_effect_changed)
        top_sel.addWidget(QLabel("편집 컷:"))
        top_sel.addWidget(self.compose_panel_combo, 1)
        top_sel.addWidget(QLabel("연출:"))
        top_sel.addWidget(self.effect_combo, 1)
        lv.addLayout(top_sel)

        # 말풍선 편집 그룹
        grp_b = QGroupBox("💬 말풍선 / 대사 / 내레이션 편집")
        bv = QVBoxLayout(grp_b)
        self.bubble_list = QListWidget()
        self.bubble_list.setMaximumHeight(95)
        self.bubble_list.currentRowChanged.connect(self._on_bubble_selected)
        bv.addWidget(self.bubble_list)

        bb_btns = QHBoxLayout()
        btn_b_add = QPushButton("+ 말풍선 추가")
        btn_b_add.clicked.connect(self._add_bubble)
        btn_b_del = QPushButton("삭제")
        btn_b_del.clicked.connect(self._del_bubble)
        bb_btns.addWidget(btn_b_add)
        bb_btns.addWidget(btn_b_del)
        bb_btns.addStretch()
        bv.addLayout(bb_btns)

        bf = QFormLayout()
        self.b_style_combo = QComboBox()
        self.b_style_combo.addItem("일반 대사 말풍선", "normal")
        self.b_style_combo.addItem("외침 / 강조 말풍선", "shout")
        self.b_style_combo.addItem("속마음 / 생각 말풍선", "thought")
        self.b_style_combo.addItem("네모 내레이션 박스", "narration")
        self.b_text_edit = QLineEdit()
        self.b_x_spin = QDoubleSpinBox()
        self.b_x_spin.setRange(0.10, 0.90)
        self.b_x_spin.setSingleStep(0.05)
        self.b_y_spin = QDoubleSpinBox()
        self.b_y_spin.setRange(0.08, 0.92)
        self.b_y_spin.setSingleStep(0.05)
        self.b_size_spin = QSpinBox()
        self.b_size_spin.setRange(14, 60)
        self.b_size_spin.setValue(26)

        for w in (self.b_style_combo, self.b_text_edit, self.b_x_spin, self.b_y_spin, self.b_size_spin):
            if isinstance(w, QComboBox):
                w.currentIndexChanged.connect(self._save_current_bubble)
            elif isinstance(w, QLineEdit):
                w.textChanged.connect(self._save_current_bubble)
            else:
                w.valueChanged.connect(self._save_current_bubble)

        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel("X:"))
        pos_row.addWidget(self.b_x_spin)
        pos_row.addWidget(QLabel("Y:"))
        pos_row.addWidget(self.b_y_spin)
        pos_row.addWidget(QLabel("크기:"))
        pos_row.addWidget(self.b_size_spin)
        bf.addRow("말풍선 유형:", self.b_style_combo)
        bf.addRow("대사 내용:", self.b_text_edit)
        bf.addRow("위치/크기:", pos_row)
        bv.addLayout(bf)
        lv.addWidget(grp_b)

        # 효과음 편집 그룹
        grp_s = QGroupBox("💥 한글 효과음 (SFX) 편집")
        sv = QVBoxLayout(grp_s)
        self.sfx_list = QListWidget()
        self.sfx_list.setMaximumHeight(80)
        self.sfx_list.currentRowChanged.connect(self._on_sfx_selected)
        sv.addWidget(self.sfx_list)

        sb_btns = QHBoxLayout()
        btn_s_add = QPushButton("+ 효과음 추가")
        btn_s_add.clicked.connect(self._add_sfx)
        btn_s_del = QPushButton("삭제")
        btn_s_del.clicked.connect(self._del_sfx)
        sb_btns.addWidget(btn_s_add)
        sb_btns.addWidget(btn_s_del)
        sb_btns.addStretch()
        sv.addLayout(sb_btns)

        sf_form = QFormLayout()
        self.s_text_edit = QLineEdit()
        self.s_color_combo = QComboBox()
        self.s_color_combo.addItem("강렬한 빨강 (#ef4444)", "#ef4444")
        self.s_color_combo.addItem("딥 블루 (#2563eb)", "#2563eb")
        self.s_color_combo.addItem("선명한 오렌지 (#f97316)", "#f97316")
        self.s_color_combo.addItem("먹색 검정 (#0f172a)", "#0f172a")
        self.s_color_combo.addItem("보라 (#7c3aed)", "#7c3aed")
        self.s_x_spin = QDoubleSpinBox()
        self.s_x_spin.setRange(0.10, 0.90)
        self.s_x_spin.setSingleStep(0.05)
        self.s_y_spin = QDoubleSpinBox()
        self.s_y_spin.setRange(0.10, 0.90)
        self.s_y_spin.setSingleStep(0.05)
        self.s_angle_spin = QSpinBox()
        self.s_angle_spin.setRange(-45, 45)
        self.s_angle_spin.setValue(-10)

        for w in (self.s_text_edit, self.s_color_combo, self.s_x_spin, self.s_y_spin, self.s_angle_spin):
            if isinstance(w, QComboBox):
                w.currentIndexChanged.connect(self._save_current_sfx)
            elif isinstance(w, QLineEdit):
                w.textChanged.connect(self._save_current_sfx)
            else:
                w.valueChanged.connect(self._save_current_sfx)

        s_pos = QHBoxLayout()
        s_pos.addWidget(QLabel("X:"))
        s_pos.addWidget(self.s_x_spin)
        s_pos.addWidget(QLabel("Y:"))
        s_pos.addWidget(self.s_y_spin)
        s_pos.addWidget(QLabel("기울기:"))
        s_pos.addWidget(self.s_angle_spin)
        sf_form.addRow("효과음:", self.s_text_edit)
        sf_form.addRow("색상:", self.s_color_combo)
        sf_form.addRow("위치/각도:", s_pos)
        sv.addLayout(sf_form)
        lv.addWidget(grp_s)
        splitter.addWidget(left)

        # 우측 실시간 완성 컷 미리보기
        right = QGroupBox("실시간 최종 연출·말풍선·효과음 미리보기")
        rv = QVBoxLayout(right)
        self.compose_preview = QLabel("완성 컷 미리보기")
        self.compose_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.compose_preview.setMinimumSize(440, 440)
        self.compose_preview.setStyleSheet("background: #0f172a; border-radius: 8px; color: #cbd5e1;")
        rv.addWidget(self.compose_preview, 1)
        splitter.addWidget(right)
        splitter.setSizes([480, 690])
        layout.addWidget(splitter, 1)

        # 출력 기준 단계(콘티/밑그림/선화/채색) & 저장 색상(컬러/흑백) 선택 바
        out_opt_row = QHBoxLayout()
        self.output_stage_combo = QComboBox()
        self.output_stage_combo.addItem("자동 (가장 완성된 단계 출력)", "auto")
        for st in STAGE_ORDER:
            self.output_stage_combo.addItem(f"{STAGE_LABELS[st]}만 출력", st)
        self.output_stage_combo.currentIndexChanged.connect(self._on_output_options_changed)

        self.color_mode_combo = QComboBox()
        for key, lbl in COLOR_OUTPUT_MODES:
            self.color_mode_combo.addItem(lbl, key)
        self.color_mode_combo.currentIndexChanged.connect(self._on_output_options_changed)

        out_opt_row.addWidget(QLabel("출력 단계:"))
        out_opt_row.addWidget(self.output_stage_combo, 1)
        out_opt_row.addSpacing(12)
        out_opt_row.addWidget(QLabel("저장 색상:"))
        out_opt_row.addWidget(self.color_mode_combo, 1)
        layout.addLayout(out_opt_row)

        # 하단 최종 내보내기 바
        exp_row = QHBoxLayout()
        btn_exp_sec_scroll = QPushButton("📑 영역별 세로 웹툰 분할 PNG (추천)")
        btn_exp_sec_scroll.setStyleSheet("background: #4f46e5; color: #ffffff; font-weight: bold; padding: 9px 12px;")
        btn_exp_sec_scroll.clicked.connect(self._export_section_vertical_scrolls)

        btn_exp_scroll = QPushButton("📱 전체 1장 합본 PNG")
        btn_exp_scroll.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold; padding: 9px 12px;")
        btn_exp_scroll.clicked.connect(self._export_vertical_scroll)

        btn_exp_16_9 = QPushButton("🎬 16:9 강의 슬라이드")
        btn_exp_16_9.setStyleSheet("background: #0f766e; color: #ffffff; font-weight: bold; padding: 9px 12px;")
        btn_exp_16_9.clicked.connect(self._export_youtube_slides)

        btn_exp_pngs = QPushButton("🖼 개별 컷 PNG")
        btn_exp_pngs.clicked.connect(self._export_individual_pngs)

        btn_exp_pdf = QPushButton("📄 PDF 내보내기")
        btn_exp_pdf.setStyleSheet("background: #7c3aed; color: #ffffff; font-weight: bold; padding: 9px 12px;")
        btn_exp_pdf.clicked.connect(self._export_pdf)

        btn_exp_video = QPushButton("🎬 웹툰 영상(MP4) 만들기")
        btn_exp_video.setStyleSheet("background: #e11d48; color: #ffffff; font-weight: bold; padding: 9px 12px;")
        btn_exp_video.setToolTip("1) 영상만 / 2) BGM / 3) 자막 음성 / 4) BGM+자막 음성 4가지 버전 중 선택해 MP4로 만듭니다.")
        btn_exp_video.clicked.connect(self._export_video)

        exp_row.addWidget(btn_exp_sec_scroll, 1)
        exp_row.addWidget(btn_exp_scroll)
        exp_row.addWidget(btn_exp_16_9)
        exp_row.addWidget(btn_exp_pngs)
        exp_row.addWidget(btn_exp_pdf)
        exp_row.addWidget(btn_exp_video)
        layout.addLayout(exp_row)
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
                color: #4f46e5;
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
            QLabel, QRadioButton { color: #0f172a; font-weight: normal; }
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
                selection-background-color: #4f46e5;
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
    # 프로젝트 관리 & 설정
    # ------------------------------------------------------------------
    def _engine_mode(self) -> str:
        return str(self.engine_combo.currentData() or "hybrid")

    def _on_engine_changed(self) -> None:
        self._settings["engine_mode"] = self._engine_mode()
        save_studio_settings(self._settings)

    def _on_style_or_aspect_changed(self) -> None:
        if self._syncing_ui:
            return
        self._project.art_style = str(self.style_combo.currentData() or "korean_webtoon")
        self._project.aspect_preset = str(self.aspect_combo.currentData() or "webtoon_vertical")

    def _open_api_dialog(self) -> None:
        dlg = _ApiSettingsDialog(self._settings, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._settings.update(dlg.values())
            save_studio_settings(self._settings)
            self.status_lbl.setText("AI 엔진 및 API 키 설정이 저장되었습니다.")

    def _open_help_guide(self) -> None:
        dlg = _HelpGuideDialog(self)
        dlg.exec()

    def _update_step_guide(self, tab_idx: int) -> None:
        guides = {
            0: "💡 1단계 안내: 소설(.pdf/.hwp/.hwpx/.md/.txt)·콘셉트·사진을 올리고 [✨ 1단계 기획]을 누르세요. (5,000자 1화 = 40~60컷 · 4~6영역 분할 추천 | 자세한 설명은 우측 상단 ❓사용법)",
            1: "💡 2단계 안내: 주인공 성별 고정 확인 → [🎨 캐릭터 시트 그리기] → [🔒 RTX 얼굴 고정] ON → 장편(1~120화)은 상단 [📚 시리즈/회차]에서 시리즈로 묶어 관리하세요.",
            2: "💡 3단계 안내: 좌측에서 [작업 영역(기·승·전·결)]을 고른 뒤 [📑 선택 영역 4단계] 또는 [🎯 선택 단계만 영역 일괄(스케치/선따기 전용)]을 실행하세요.",
            3: "💡 4단계 안내: 하단에서 [출력 단계(콘티/스케치/선화/채색)]와 [저장 색상(컬러/흑백)]을 고른 뒤 영역별 PNG 또는 80년대 만화책 A4 PDF로 내보내세요.",
        }
        self.step_guide_lbl.setText(guides.get(tab_idx, guides[0]))

    def _open_series_manager(self) -> None:
        self._sync_project_meta_from_ui()
        dlg = _SeriesManagerDialog(self._project, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.opened_episode_path:
            try:
                self._project = WebtoonProject.load(dlg.opened_episode_path)
                self._project_path = dlg.opened_episode_path
                record_recent_entry(self._settings, file_path=self._project_path)
                self._rebuild_recent_menus()
                self._refresh_all_views()
                self.status_lbl.setText(
                    f"시리즈 회차 열림: {self._project.title} (제{self._project.episode_number:03d}화)"
                )
            except Exception as exc:
                QMessageBox.critical(self, "회차 열기 실패", str(exc))

    def _on_ip_adapter_changed(self) -> None:
        if self._syncing_ui:
            return
        self._project.ip_adapter_enabled = self.cb_ip_adapter.isChecked()
        self._project.ip_adapter_scale = float(self.ip_scale_spin.value())

    def _sync_to_series_bible(self) -> None:
        if not self._project.series_dir or not Path(self._project.series_dir).exists():
            QMessageBox.information(
                self,
                "시리즈 연결 필요",
                "먼저 상단 [📚 시리즈/회차] 버튼에서 현재 작업을 시리즈로 묶어 주세요.",
            )
            return
        bible = sync_project_to_bible(self._project)
        self.status_lbl.setText(
            f"🔄 시리즈 마스터 '{bible.series_title}' 동기화 완료 (인물 {len(bible.characters)}명 · 배경 {len(bible.backgrounds)}개)"
        )

    def _has_active_work(self) -> bool:
        return bool(
            self._project.panels
            or self._project.characters
            or self._project.backgrounds
            or self.source_text_edit.toPlainText().strip()
            or self.src_img_input.text().strip()
        )

    def _reset_workspace_clean(self, status_msg: str = "새 작업을 시작했습니다. (기존 작업 내용 메모리 초기화 완료)") -> None:
        """메모리와 모든 UI 입력·목록·미리보기에서 이전 작업 내용을 완전히 제거합니다."""
        self._project = WebtoonProject()
        self._project_path = None
        self._last_export_path = None
        self._active_stage = "color"
        self._timeline_steps_cache = []
        self._syncing_ui = True
        self.rb_novel.setChecked(True)
        self.panel_count_spin.setValue(6)
        self.dir_preset_combo.setCurrentIndex(0)
        self.source_text_edit.clear()
        self.src_img_input.clear()
        self._syncing_ui = False
        self._refresh_all_views()
        self.tabs.setCurrentIndex(0)
        gc.collect()
        self.status_lbl.setText(status_msg)

    def _new_project(self) -> None:
        if self._has_active_work():
            box = QMessageBox(self)
            box.setWindowTitle("새 작업 시작")
            box.setText("현재 작업 내용을 저장한 뒤 새 작업을 시작할까요?\n새 작업을 시작하면 기존 작업 내용은 메모리에서 완전히 제거됩니다.")
            btn_save_new = box.addButton("💾 저장 후 새 작업", QMessageBox.ButtonRole.AcceptRole)
            btn_discard = box.addButton("🗑 저장 안 하고 비우기", QMessageBox.ButtonRole.DestructiveRole)
            btn_cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_cancel:
                return
            if clicked == btn_save_new:
                if not self._save_project():
                    return
        self._reset_workspace_clean()

    def _load_project_from_path(self, path: Path | str) -> bool:
        target = Path(path)
        if not target.exists():
            QMessageBox.warning(self, "파일 없음", f"프로젝트 파일을 찾을 수 없습니다:\n{target}")
            return False
        try:
            loaded = WebtoonProject.load(target)
        except Exception as exc:
            QMessageBox.critical(self, "열기 실패", str(exc))
            return False
        self._project = loaded
        self._project_path = target
        self._last_export_path = None
        record_recent_entry(self._settings, file_path=target)
        self._rebuild_recent_menus()
        self._refresh_all_views()
        self.status_lbl.setText(f"프로젝트를 열었습니다: {target.name}")
        return True

    def _open_project(self) -> None:
        start_dir = str(PROJECTS_DIR)
        r_folders = self._settings.get("recent_folders", [])
        if r_folders and Path(r_folders[0]).exists():
            start_dir = str(r_folders[0])
        path, _ = QFileDialog.getOpenFileName(
            self, "웹툰 프로젝트 열기", start_dir, "Webtoon 프로젝트 (*.wtproj.json *.json)"
        )
        if not path:
            return
        self._load_project_from_path(path)

    def _save_project(self) -> bool:
        target = self._project_path
        if target is None:
            return self._save_project_as()
        self._sync_project_meta_from_ui()
        self._project.last_saved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._project.save(target)
        self._project_path = target
        record_recent_entry(self._settings, file_path=target)
        self._rebuild_recent_menus()
        self._refresh_timeline_bar()
        self.status_lbl.setText(f"프로젝트 저장 완료: {target.name}")
        return True

    def _save_project_as(self) -> bool:
        PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "웹툰 프로젝트 저장",
            str(PROJECTS_DIR / f"{self._project.title}.wtproj.json"),
            "Webtoon 프로젝트 (*.wtproj.json)",
        )
        if not path:
            return False
        self._project_path = Path(path)
        return self._save_project()

    def _current_step_key(self) -> str:
        tab_idx = self.tabs.currentIndex()
        if tab_idx == 0:
            return "story"
        if tab_idx == 1:
            return "design"
        if tab_idx == 2:
            return self._active_stage
        return "compose"

    def _auto_save_progress(self, step_key: str, message: str) -> None:
        """공정이 완료될 때마다 자동으로 프로젝트 파일을 갱신하고 타임라인에 기록합니다."""
        self._sync_project_meta_from_ui()
        self._project.last_saved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._project.add_timeline_event(step_key, message)
        PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
        if self._project_path is None:
            import re

            safe = re.sub(r"[^A-Za-z0-9가-힣_-]+", "_", self._project.title.strip()).strip("_") or "webtoon"
            self._project_path = PROJECTS_DIR / f"{safe}_autosave.wtproj.json"
        try:
            self._project.save(self._project_path)
            record_recent_entry(self._settings, file_path=self._project_path)
            self._rebuild_recent_menus()
        except OSError:
            pass
        self._refresh_timeline_bar()

    def _save_manual_checkpoint(self) -> None:
        self._sync_project_meta_from_ui()
        step_key = self._current_step_key()
        default_note = f"{step_key} 단계 중간 저장 (컷 {len(self._project.panels)}개)"
        note, ok = QInputDialog.getText(
            self,
            "현재 단계 중간 저장 (체크포인트)",
            "타임라인에 남길 메모를 입력하세요 (예: 컷 3까지 선화 완료):",
            text=default_note,
        )
        if not ok:
            return
        ckpt = self._project.save_checkpoint(CHECKPOINTS_DIR, step_key, note=note.strip() or default_note)
        # 메인 자동저장 파일도 함께 동기화
        PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
        if self._project_path is None:
            self._project_path = ckpt
        else:
            self._project.save(self._project_path)
        record_recent_entry(self._settings, file_path=self._project_path)
        self._rebuild_recent_menus()
        self._refresh_timeline_bar()
        self.status_lbl.setText(f"💾 중간 저장 완료: {ckpt.name}")

    def _open_timeline_history(self) -> None:
        dlg = _TimelineHistoryDialog(self._project, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_snapshot:
            try:
                self._project = WebtoonProject.load(dlg.selected_snapshot)
                self._refresh_all_views()
                self.status_lbl.setText(f"체크포인트 복원 완료: {dlg.selected_snapshot.name}")
            except Exception as exc:
                QMessageBox.critical(self, "복원 실패", str(exc))

    def _refresh_timeline_bar(self) -> None:
        steps = self._project.compute_pipeline_progress()
        self._timeline_steps_cache = steps
        for st in steps:
            btn = self._timeline_buttons.get(st["key"])
            if btn is None:
                continue
            status = st["status"]
            if status == "done":
                icon = "✓"
                style = (
                    "background: #dcfce7; color: #166534; border: 1px solid #86efac; "
                    "border-radius: 5px; padding: 5px 6px; font-weight: bold; font-size: 11px;"
                )
            elif status == "in_progress":
                icon = "●"
                style = (
                    "background: #dbeafe; color: #1e40af; border: 1px solid #60a5fa; "
                    "border-radius: 5px; padding: 5px 6px; font-weight: bold; font-size: 11px;"
                )
            else:
                icon = "○"
                style = (
                    "background: #f1f5f9; color: #64748b; border: 1px solid #cbd5e1; "
                    "border-radius: 5px; padding: 5px 6px; font-weight: 600; font-size: 11px;"
                )
            btn.setText(f"{icon} {st['label']}\n({st['detail']})")
            btn.setStyleSheet(style)

        rec = self._project.recommend_next_step()
        saved_hint = f" · 최근 저장 {self._project.last_saved_at[-8:]}" if self._project.last_saved_at else ""
        self.next_step_lbl.setText(f"▶ 다음 추천 작업: {rec['summary']}{saved_hint}")
        self.btn_history.setText(f"🕒 타임라인 기록 ({len(self._project.timeline)})")

    def _jump_to_pipeline_step(self, step_key: str) -> None:
        for st in self._timeline_steps_cache:
            if st["key"] == step_key:
                self.tabs.setCurrentIndex(int(st["tab_idx"]))
                if st["stage"] in self._stage_radios:
                    self._active_stage = st["stage"]
                    self._stage_radios[st["stage"]].setChecked(True)
                    p_idx = int(st.get("first_pending_panel", 0))
                    if 0 <= p_idx < self.stage_panel_list.count():
                        self.stage_panel_list.setCurrentRow(p_idx)
                    self._refresh_stage_preview()
                return

    def _resume_recommended_step(self) -> None:
        rec = self._project.recommend_next_step()
        self._jump_to_pipeline_step(rec["step"]["key"])

    def _asset_dir(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d")
        d = WORK_ASSETS_DIR / stamp
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ------------------------------------------------------------------
    # 탭 1 액션: 스토리 구상 / 원클릭 완성
    # ------------------------------------------------------------------
    def _add_style_moodboard(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "화풍·색감 무드보드 이미지 선택 (최대 2장 권장)", "", "이미지 파일 (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        for f in files:
            if f not in self._project.style_ref_images and len(self._project.style_ref_images) < 2:
                self._project.style_ref_images.append(f)
        self._refresh_moodboard_label()

    def _clear_style_moodboard(self) -> None:
        self._project.style_ref_images.clear()
        self._refresh_moodboard_label()

    def _refresh_moodboard_label(self) -> None:
        valid = [Path(p).name for p in self._project.style_ref_images if Path(p).exists()]
        if valid:
            self.mood_list_lbl.setStyleSheet("color: #15803d; font-size: 12px; font-weight: bold;")
            self.mood_list_lbl.setText(f"✓ 참고 중 ({len(valid)}장): " + ", ".join(valid))
        else:
            self.mood_list_lbl.setStyleSheet("color: #475569; font-size: 12px;")
            self.mood_list_lbl.setText("등록된 무드보드 없음 (선택 사항 — 1~2장 등록 시 전체 컷 색감·화풍 통일)")

    def _on_dir_preset_changed(self) -> None:
        if self._syncing_ui:
            return
        val = str(self.dir_preset_combo.currentData() or "")
        if val:
            self.dir_notes_edit.setText(val)
            self._project.directing_notes = val

    def _pick_source_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "원본 사진/그림 선택", "", "이미지 파일 (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if path:
            self.src_img_input.setText(path)
            self._project.source_image_path = path
            self.rb_image.setChecked(True)

    def _on_era_changed(self) -> None:
        if self._syncing_ui:
            return
        self._project.era_setting = str(self.era_combo.currentData() or "auto")

    def _run_auto_split_long_novel(self, default_title: str = "") -> None:
        raw_text = self.source_text_edit.toPlainText().strip()
        if not raw_text:
            QMessageBox.information(
                self,
                "원고 필요",
                "먼저 장편 소설 파일(.pdf / .hwp / .md / .txt)을 불러오거나 텍스트를 붙여넣어 주세요.",
            )
            return
        title_hint = default_title or (self._project.title if self._project.title != "새 웹툰 프로젝트" else "새 장편 웹툰")
        dlg = _LongNovelSplitDialog(
            title_hint,
            raw_text,
            default_era=str(self.era_combo.currentData() or "auto"),
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        cfg = dlg.values()
        try:
            _bible, sdir, ep_paths, summary = create_series_from_long_novel(
                cfg["title"],
                raw_text,
                art_style=str(self.style_combo.currentData() or "korean_webtoon"),
                aspect_preset=str(self.aspect_combo.currentData() or "webtoon_vertical"),
                era_setting=cfg["era_setting"],
                chars_per_episode=cfg["chars_per_episode"],
                max_panels_per_episode=cfg["max_panels_per_episode"],
                section_count=int(self.section_count_combo.currentData() or 4),
                output_color_mode=self._project.output_color_mode,
                directing_notes=self.dir_notes_edit.text().strip(),
            )
        except Exception as exc:
            QMessageBox.critical(self, "자동 분할 오류", str(exc))
            return

        if ep_paths:
            self._project = WebtoonProject.load(ep_paths[0])
            self._project_path = ep_paths[0]
            record_recent_entry(self._settings, file_path=ep_paths[0], folder_path=sdir)
            self._rebuild_recent_menus()
            self._refresh_all_views()
            self.tabs.setCurrentIndex(1)

        QMessageBox.information(
            self,
            "장편 자동 회차 분할 완료",
            f"'{cfg['title']}' 시리즈를 자동 생성했습니다!\n\n"
            f"• 시대 배경: {summary['era_label']} (현대 요소 자동 차단)\n"
            f"• 자동 분할: 총 {summary['episode_count']}개 회차 (전체 약 {summary['total_panels']}컷)\n"
            f"• 주요 인물: {', '.join(summary['character_names'])}\n"
            f"• 저장 위치: {sdir}\n\n"
            f"현재 제001화가 열려 있습니다. 다른 회차는 상단 [📚 시리즈·회차 관리]에서 언제든 열 수 있습니다.",
        )
        self.status_lbl.setText(
            f"장편 자동 분할 완료: {cfg['title']} ({summary['episode_count']}화 · {summary['era_label']}) — 제001화 열림"
        )

    def _after_novel_loaded(self, file_path: Path, text: str) -> None:
        record_recent_entry(self._settings, folder_path=file_path.parent)
        self._rebuild_recent_menus()
        self.source_text_edit.setPlainText(text)
        self.rb_novel.setChecked(True)
        era = detect_story_era(text, override="auto")
        # 고전 사극이면 시대 콤보를 자동 반영해 사용자에게 즉시 알림
        ei = self.era_combo.findData(era["key"])
        if ei >= 0:
            self.era_combo.setCurrentIndex(ei)
        self._project.era_setting = era["key"]
        cleaned_len = len(clean_novel_text(text))
        self.status_lbl.setText(
            f"원고 불러옴: {file_path.name} ({cleaned_len:,}자 · 감지 시대: {era['label_ko']})"
        )
        # 7,000자 이상의 장편 소설이면 자동 회차 분할을 친절하게 제안
        if cleaned_len >= 7000:
            est_eps = max(2, int(round(cleaned_len / 4500.0)))
            reply = QMessageBox.question(
                self,
                "장편 소설 자동 회차 분할",
                f"불러온 '{file_path.name}'은(는) 약 {cleaned_len:,}자의 장편 소설입니다.\n"
                f"• 자동 감지된 시대 배경: [{era['label_ko']}]\n"
                f"• 예상 분할 회차: 약 {est_eps}개 회차 (회차당 약 4,500자)\n\n"
                "지금 자동으로 회차를 나누어 시리즈(제001화~)로 일괄 생성할까요?\n"
                "([아니오]를 누르면 원고만 불러와 1화 분량으로 직접 작업합니다.)",
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._run_auto_split_long_novel(default_title=file_path.stem)

    def _load_novel_txt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "소설/원고 파일 열기",
            "",
            "원고 문서 (*.pdf *.hwp *.hwpx *.md *.markdown *.txt *.docx);;PDF 문서 (*.pdf);;한글 문서 (*.hwp *.hwpx);;마크다운/텍스트 (*.md *.txt);;모든 파일 (*.*)",
        )
        if not path:
            return
        try:
            text = load_story_document(path)
        except Exception as exc:
            QMessageBox.critical(self, "문서 불러오기 실패", str(exc))
            return
        self._after_novel_loaded(Path(path), text)

    def _current_input_mode(self) -> str:
        idx = self.input_mode_group.checkedId()
        return ("novel", "concept", "image")[idx if idx in (0, 1, 2) else 0]

    def _preserve_existing_project_context(self, new_proj: WebtoonProject) -> WebtoonProject:
        """이미 열려 있는 프로젝트/시리즈 회차를 재기획할 때 기존 경로·타임라인·시리즈 연결·캐릭터 시트를 보존합니다."""
        old = self._project
        if old.series_dir:
            new_proj.series_dir = old.series_dir
            new_proj.episode_number = old.episode_number
            if old.title:
                new_proj.title = old.title
        if old.timeline:
            new_proj.timeline = list(old.timeline)
        new_proj.section_count = old.section_count
        new_proj.output_color_mode = old.output_color_mode
        new_proj.output_stage = old.output_stage
        new_proj.ip_adapter_enabled = old.ip_adapter_enabled
        new_proj.ip_adapter_scale = old.ip_adapter_scale
        # 이미 그려둔 캐릭터/배경 시트 이미지 경로가 있으면 이름 매칭으로 그대로 유지
        old_char_imgs = {c.name: c.image_path for c in old.characters if c.image_path and Path(c.image_path).exists()}
        for c in new_proj.characters:
            if not c.image_path and c.name in old_char_imgs:
                c.image_path = old_char_imgs[c.name]
        old_bg_imgs = {b.name: b.image_path for b in old.backgrounds if b.image_path and Path(b.image_path).exists()}
        for b in new_proj.backgrounds:
            if not b.image_path and b.name in old_bg_imgs:
                b.image_path = old_bg_imgs[b.name]
        return new_proj

    def _run_story_planning(self) -> None:
        mode = self._current_input_mode()
        src_text = self.source_text_edit.toPlainText().strip()
        src_img = self.src_img_input.text().strip()

        if mode == "image":
            if not src_img or not Path(src_img).exists():
                QMessageBox.warning(self, "이미지 필요", "웹툰으로 변환할 원본 사진 또는 그림 파일을 선택해 주세요.")
                return
            # 사진→웹툰 모드: 1컷 프로젝트로 깔끔히 구성
            self._project = WebtoonProject(
                title=Path(src_img).stem,
                input_mode="image",
                source_text=src_text,
                source_image_path=src_img,
                art_style=str(self.style_combo.currentData()),
                aspect_preset=str(self.aspect_combo.currentData()),
                synopsis=src_text or f"'{Path(src_img).name}' 이미지를 4단계 웹툰 화풍으로 변환",
                panels=[
                    PanelItem(
                        index=1,
                        title=Path(src_img).stem,
                        scene_desc=src_text or "원본 사진/그림을 웹툰 스타일로 재구성",
                        camera_angle="원본 구도 유지",
                        visual_prompt=src_text or "Transform the reference image into a crisp Korean webtoon panel",
                        bubbles=[SpeechBubble(text=src_text, style="normal")] if src_text else [],
                    )
                ],
            )
            self._refresh_all_views()
            self.tabs.setCurrentIndex(2)
            self.status_lbl.setText("사진→웹툰 프로젝트 준비 완료! [3. 콘티→채색] 탭에서 4단계 변환을 실행해 보세요.")
            return

        if not src_text:
            QMessageBox.warning(self, "내용 필요", "소설 텍스트 또는 창작 콘셉트를 입력해 주세요.")
            return

        art_style = str(self.style_combo.currentData())
        aspect = str(self.aspect_combo.currentData())
        era_setting = str(self.era_combo.currentData() or "auto")
        n_panels = int(self.panel_count_spin.value())
        engine = self._engine_mode()
        api_key = self._settings.get("gemini_api_key", "")
        directing = self.dir_notes_edit.text().strip()
        style_refs = list(self._project.style_ref_images)

        self._set_busy(True, "스토리·캐릭터·배경·컷 콘티를 기획하는 중...")

        def task(status_cb, progress_cb):
            progress_cb(20, 100)
            proj = plan_webtoon_project(
                src_text,
                input_mode=mode,
                art_style=art_style,
                aspect_preset=aspect,
                panel_count=n_panels,
                engine_mode=engine,
                api_key=api_key,
                directing_notes=directing,
                era_setting=era_setting,
                style_ref_images=style_refs,
                status_cb=status_cb,
            )
            proj.source_image_path = src_img
            progress_cb(100, 100)
            return proj

        def done(proj: WebtoonProject) -> None:
            self._project = self._preserve_existing_project_context(proj)
            # 기존 열려 있던 회차/프로젝트 파일 경로가 있으면 그대로 유지해 타임라인과 작업 내용이 한 파일에 누적 저장되도록 함
            self._refresh_all_views()
            self._auto_save_progress("story", f"스토리 & {len(self._project.panels)}컷 콘티 기획 완료")
            self._set_busy(
                False,
                f"기획 완료 및 자동 저장됨! 캐릭터 {len(self._project.characters)}명, 총 {len(self._project.panels)}컷",
            )
            self.tabs.setCurrentIndex(1)

        self._run_worker(task, done)

    def _run_one_click_pipeline(self) -> None:
        mode = self._current_input_mode()
        src_text = self.source_text_edit.toPlainText().strip()
        src_img = self.src_img_input.text().strip()
        if mode == "image" and (not src_img or not Path(src_img).exists()):
            QMessageBox.warning(self, "이미지 필요", "변환할 사진 또는 그림 파일을 선택해 주세요.")
            return
        if mode != "image" and not src_text:
            QMessageBox.warning(self, "내용 필요", "소설 텍스트 또는 콘셉트를 입력해 주세요.")
            return

        reuse_existing_plan = False
        if mode != "image" and len(self._project.panels) > 0:
            reply = QMessageBox.question(
                self,
                "이미 기획된 컷 사용 여부",
                f"현재 회차에 이미 기획된 {len(self._project.panels)}컷이 있습니다.\n\n"
                "• [예]: 기존 컷 기획을 그대로 사용해 바로 3단계 AI 작화(그림 그리기)로 진행 (빠름·추천)\n"
                f"• [아니오]: {int(self.panel_count_spin.value())}컷으로 새로 AI 기획한 뒤 작화 진행",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Cancel:
                return
            reuse_existing_plan = reply == QMessageBox.StandardButton.Yes

        art_style = str(self.style_combo.currentData())
        aspect = str(self.aspect_combo.currentData())
        era_setting = str(self.era_combo.currentData() or "auto")
        n_panels = 1 if mode == "image" else int(self.panel_count_spin.value())
        engine = self._engine_mode()
        api_key = self._settings.get("gemini_api_key", "")
        local_model = self._settings.get("local_sd_model", "stabilityai/sdxl-turbo")
        directing = self.dir_notes_edit.text().strip()
        style_refs = list(self._project.style_ref_images)
        out_dir = self._asset_dir()

        self._set_busy(True, "원클릭 전체 웹툰 공정을 시작합니다...")

        def task(status_cb, progress_cb):
            if reuse_existing_plan:
                proj = self._project
                proj.art_style = art_style
                proj.aspect_preset = aspect
                proj.era_setting = era_setting
                proj.directing_notes = directing
            elif mode == "image":
                proj = WebtoonProject(
                    title=Path(src_img).stem,
                    input_mode="image",
                    source_text=src_text,
                    source_image_path=src_img,
                    art_style=art_style,
                    aspect_preset=aspect,
                    directing_notes=directing,
                    style_ref_images=style_refs,
                    synopsis=src_text or Path(src_img).name,
                    panels=[
                        PanelItem(
                            index=1,
                            title=Path(src_img).stem,
                            scene_desc=src_text or "원본 사진 웹툰화",
                            camera_angle="원본 구도",
                            visual_prompt=src_text or "Convert this photo into a Korean webtoon panel",
                            bubbles=[SpeechBubble(text=src_text, style="normal")] if src_text else [],
                        )
                    ],
                )
            else:
                proj = plan_webtoon_project(
                    src_text,
                    input_mode=mode,
                    art_style=art_style,
                    aspect_preset=aspect,
                    panel_count=n_panels,
                    engine_mode=engine,
                    api_key=api_key,
                    directing_notes=directing,
                    era_setting=era_setting,
                    style_ref_images=style_refs,
                    status_cb=status_cb,
                )
                proj.source_image_path = src_img
                proj = self._preserve_existing_project_context(proj)

            target_size = proj.target_size()
            stamp = datetime.now().strftime("%H%M%S")
            effective = resolve_effective_engine(engine, api_key)
            if effective == "local_rtx":
                char_desc = " ".join(f"{c.name} {c.appearance}" for c in proj.characters[:2])
                char_gender = proj.characters[0].gender if proj.characters else ""
                face_ref = (
                    next((c.image_path for c in proj.characters if c.image_path and Path(c.image_path).exists()), None)
                    if proj.ip_adapter_enabled
                    else None
                )
                generate_panels_batch_local_rtx(
                    proj.panels,
                    out_dir,
                    art_style=proj.art_style,
                    target_size=target_size,
                    character_desc=char_desc,
                    character_gender=char_gender,
                    character_face_ref=face_ref,
                    ip_adapter_scale=proj.ip_adapter_scale,
                    source_image=proj.source_image_path or None,
                    style_refs=proj.style_ref_images,
                    local_sd_model=local_model,
                    stamp=stamp,
                    era_setting=proj.era_setting,
                    context_text=proj.source_text[:1500],
                    status_cb=status_cb,
                    progress_cb=progress_cb,
                )
                return proj

            total_steps = max(1, len(proj.panels) * len(STAGE_ORDER))
            done_steps = 0

            for p in proj.panels:
                prev_img: str | None = None
                for st in STAGE_ORDER:
                    status_cb(f"컷 {p.index}/{len(proj.panels)} — {STAGE_LABELS[st]} 작업 중...")
                    out_p = out_dir / f"p{p.index:02d}_{st}_{stamp}.png"
                    generate_stage_artwork(
                        st,
                        p.visual_prompt or p.scene_desc,
                        out_p,
                        art_style=proj.art_style,
                        target_size=target_size,
                        engine_mode=engine,
                        api_key=api_key,
                        title=p.title,
                        scene_desc=p.scene_desc,
                        camera_angle=p.camera_angle,
                        source_image=proj.source_image_path or None,
                        prev_stage_image=prev_img,
                        style_refs=proj.style_ref_images,
                        directing_notes=proj.directing_notes,
                        era_setting=proj.era_setting,
                        context_text=proj.source_text[:1500],
                        local_sd_model=local_model,
                    )
                    p.set_stage_path(st, str(out_p))
                    prev_img = str(out_p)
                    done_steps += 1
                    progress_cb(int(100 * done_steps / total_steps), 100)
            return proj

        def done(proj: WebtoonProject) -> None:
            self._project = proj
            # 기존 열려 있던 회차/프로젝트 파일 경로(_project_path)를 유지해 타임라인이 사라지지 않도록 함
            self._refresh_all_views()
            self._auto_save_progress("color", f"원클릭 전체 공정 완료 ({len(proj.panels)}컷 4단계 작화)")
            self._set_busy(False, f"원클릭 전체 공정 완료 및 자동 저장됨! ({len(proj.panels)}컷)")
            self.tabs.setCurrentIndex(3)
            deliv = str(self.deliverable_combo.currentData() or "webtoon_only")
            if deliv in ("video_only", "both"):
                self._export_video(default_deliverable=deliv)

        self._run_worker(task, done)

    # ------------------------------------------------------------------
    # 탭 2 액션: 캐릭터 & 배경 디자인
    # ------------------------------------------------------------------
    def _on_char_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._project.characters):
            return
        self._syncing_ui = True
        c = self._project.characters[row]
        self.char_name_edit.setText(c.name)
        self.char_role_edit.setText(c.role)
        gi = self.char_gender_combo.findData(c.gender)
        self.char_gender_combo.setCurrentIndex(max(0, gi))
        self.char_app_edit.setPlainText(c.appearance)
        _set_label_pixmap(self.char_preview, c.image_path, "캐릭터 시트 미생성")
        self._syncing_ui = False

    def _save_current_char(self) -> None:
        if self._syncing_ui:
            return
        row = self.char_list.currentRow()
        if 0 <= row < len(self._project.characters):
            c = self._project.characters[row]
            c.name = self.char_name_edit.text().strip() or c.name
            c.role = self.char_role_edit.text().strip()
            c.gender = str(self.char_gender_combo.currentData() or "")
            c.appearance = self.char_app_edit.toPlainText().strip()
            self.char_list.item(row).setText(f"{c.name} ({c.role})")

    def _auto_analyze_characters(self) -> None:
        src = self.source_text_edit.toPlainText().strip() or self._project.source_text
        if not src:
            QMessageBox.information(self, "원고 필요", "먼저 [1. 시작 & 스토리 구상] 탭에 소설 원고를 입력하거나 불러와 주세요.")
            return
        chars = extract_characters_from_korean_novel(src, era_setting=self._project.era_setting)
        self._project.characters = chars
        self._refresh_design_lists()
        self._auto_save_progress("design", f"소설 원고에서 등장인물 {len(chars)}명 자동 분석·저장 완료")
        self.status_lbl.setText(f"등장인물 {len(chars)}명을 자동 분석해 저장했습니다. 필요 시 외형만 수정하세요.")

    def _add_character(self) -> None:
        self._project.characters.append(CharacterSheet(name=f"인물 {len(self._project.characters) + 1}"))
        self._refresh_design_lists()
        self.char_list.setCurrentRow(len(self._project.characters) - 1)

    def _del_character(self) -> None:
        row = self.char_list.currentRow()
        if 0 <= row < len(self._project.characters):
            self._project.characters.pop(row)
            self._refresh_design_lists()

    def _generate_character_sheet(self) -> None:
        row = self.char_list.currentRow()
        if row < 0 or row >= len(self._project.characters):
            return
        self._save_current_char()
        c = self._project.characters[row]
        out_p = self._asset_dir() / f"char_{row}_{datetime.now().strftime('%H%M%S')}.png"
        prompt = f"Character design turnaround sheet (front and expression portrait) of {c.name} ({c.role}): {c.appearance}"
        self._set_busy(True, f"캐릭터 '{c.name}' 디자인 시트 생성 중...")

        def task(status_cb, progress_cb):
            progress_cb(30, 100)
            res = generate_stage_artwork(
                "color",
                prompt,
                out_p,
                art_style=self._project.art_style,
                target_size=(768, 1024),
                engine_mode=self._engine_mode(),
                api_key=self._settings.get("gemini_api_key", ""),
                title=f"캐릭터: {c.name}",
                scene_desc=c.appearance or c.role,
                camera_angle="캐릭터 시트",
                era_setting=self._project.era_setting,
                context_text=self._project.source_text[:1500],
                local_sd_model=self._settings.get("local_sd_model", "stabilityai/sdxl-turbo"),
                status_cb=status_cb,
            )
            progress_cb(100, 100)
            return res

        def done(saved: Path) -> None:
            c.image_path = str(saved)
            _set_label_pixmap(self.char_preview, saved, "")
            self._auto_save_progress("design", f"캐릭터 '{c.name}' 디자인 시트 완료")
            self._set_busy(False, f"캐릭터 '{c.name}' 시트 생성 완료 (자동 저장됨)")

        self._run_worker(task, done)

    def _on_bg_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._project.backgrounds):
            return
        self._syncing_ui = True
        b = self._project.backgrounds[row]
        self.bg_name_edit.setText(b.name)
        self.bg_mood_edit.setText(b.mood)
        self.bg_desc_edit.setPlainText(b.description)
        _set_label_pixmap(self.bg_preview, b.image_path, "배경 시트 미생성")
        self._syncing_ui = False

    def _save_current_bg(self) -> None:
        if self._syncing_ui:
            return
        row = self.bg_list.currentRow()
        if 0 <= row < len(self._project.backgrounds):
            b = self._project.backgrounds[row]
            b.name = self.bg_name_edit.text().strip() or b.name
            b.mood = self.bg_mood_edit.text().strip()
            b.description = self.bg_desc_edit.toPlainText().strip()
            self.bg_list.item(row).setText(f"{b.name} — {b.mood}")

    def _add_background(self) -> None:
        self._project.backgrounds.append(BackgroundSheet(name=f"배경 {len(self._project.backgrounds) + 1}"))
        self._refresh_design_lists()
        self.bg_list.setCurrentRow(len(self._project.backgrounds) - 1)

    def _del_background(self) -> None:
        row = self.bg_list.currentRow()
        if 0 <= row < len(self._project.backgrounds):
            self._project.backgrounds.pop(row)
            self._refresh_design_lists()

    def _generate_background_sheet(self) -> None:
        row = self.bg_list.currentRow()
        if row < 0 or row >= len(self._project.backgrounds):
            return
        self._save_current_bg()
        b = self._project.backgrounds[row]
        out_p = self._asset_dir() / f"bg_{row}_{datetime.now().strftime('%H%M%S')}.png"
        prompt = f"Webtoon background concept art of {b.name}, mood: {b.mood}, details: {b.description}, no characters"
        self._set_busy(True, f"배경 '{b.name}' 시트 생성 중...")

        def task(status_cb, progress_cb):
            progress_cb(30, 100)
            res = generate_stage_artwork(
                "color",
                prompt,
                out_p,
                art_style=self._project.art_style,
                target_size=(1280, 720),
                engine_mode=self._engine_mode(),
                api_key=self._settings.get("gemini_api_key", ""),
                title=f"배경: {b.name}",
                scene_desc=b.description or b.mood,
                camera_angle="배경 와이드",
                era_setting=self._project.era_setting,
                context_text=self._project.source_text[:1500],
                local_sd_model=self._settings.get("local_sd_model", "stabilityai/sdxl-turbo"),
                status_cb=status_cb,
            )
            progress_cb(100, 100)
            return res

        def done(saved: Path) -> None:
            b.image_path = str(saved)
            _set_label_pixmap(self.bg_preview, saved, "")
            self._auto_save_progress("design", f"배경 '{b.name}' 디자인 시트 완료")
            self._set_busy(False, f"배경 '{b.name}' 시트 생성 완료 (자동 저장됨)")

        self._run_worker(task, done)

    # ------------------------------------------------------------------
    # 탭 3 액션: 컷별 4단계 작화 (콘티 → 밑그림 → 선화 → 채색)
    # ------------------------------------------------------------------
    def _on_section_count_changed(self) -> None:
        if self._syncing_ui:
            return
        self._project.section_count = int(self.section_count_combo.currentData() or 4)
        self._refresh_section_combo()

    def _refresh_section_combo(self) -> None:
        self._syncing_ui = True
        prev_data = self.stage_section_combo.currentData()
        self.stage_section_combo.clear()
        self.stage_section_combo.addItem(f"전체 컷 보기 ({len(self._project.panels)}컷)", -1)
        for sec in self._project.get_sections():
            cnt = len(sec["panels"])
            rng = f"컷 {sec['start_no']}~{sec['end_no']}" if cnt else "0컷"
            self.stage_section_combo.addItem(
                f"{sec['name']} [{rng} · 채색 {sec['done_color']}/{cnt}]",
                sec["idx"],
            )
        if prev_data is not None:
            idx = self.stage_section_combo.findData(prev_data)
            if idx >= 0:
                self.stage_section_combo.setCurrentIndex(idx)
        self._syncing_ui = False

    def _on_stage_section_filter_changed(self) -> None:
        if self._syncing_ui:
            return
        self._populate_stage_panel_list()

    def _populate_stage_panel_list(self) -> None:
        sec_idx = self.stage_section_combo.currentData()
        if sec_idx is None or sec_idx == -1:
            visible = list(self._project.panels)
        else:
            secs = self._project.get_sections()
            visible = list(secs[sec_idx]["panels"]) if 0 <= sec_idx < len(secs) else list(self._project.panels)

        self._visible_stage_panels = visible
        self.stage_panel_list.clear()
        for p in visible:
            done_mark = "✓ " if (p.color_path and Path(p.color_path).exists()) else ""
            self.stage_panel_list.addItem(f"{done_mark}컷 {p.index}: {p.title or p.scene_desc[:18]}")
        if visible:
            self.stage_panel_list.setCurrentRow(0)

    def _current_stage_panel(self) -> PanelItem | None:
        row = self.stage_panel_list.currentRow()
        visible = getattr(self, "_visible_stage_panels", self._project.panels)
        if 0 <= row < len(visible):
            return visible[row]
        return None

    def _on_stage_panel_selected(self, row: int) -> None:
        visible = getattr(self, "_visible_stage_panels", self._project.panels)
        if row < 0 or row >= len(visible):
            return
        self._syncing_ui = True
        p = visible[row]
        self.panel_title_edit.setText(p.title)
        self.panel_camera_edit.setText(p.camera_angle)
        self.panel_desc_edit.setPlainText(p.scene_desc)
        self.panel_prompt_edit.setPlainText(p.visual_prompt)
        self._refresh_stage_preview()
        self._syncing_ui = False

    def _save_current_panel_meta(self) -> None:
        if self._syncing_ui:
            return
        p = self._current_stage_panel()
        if p is None:
            return
        p.title = self.panel_title_edit.text().strip()
        p.camera_angle = self.panel_camera_edit.text().strip()
        p.scene_desc = self.panel_desc_edit.toPlainText().strip()
        p.visual_prompt = self.panel_prompt_edit.toPlainText().strip()

    def _on_stage_radio_changed(self, idx: int) -> None:
        self._active_stage = STAGE_ORDER[max(0, min(3, idx))]
        self._refresh_stage_preview()

    def _refresh_stage_preview(self) -> None:
        p = self._current_stage_panel()
        if p is None:
            _set_label_pixmap(self.stage_preview, None, "컷을 먼저 기획하거나 추가해 주세요.")
            return
        img_path = p.get_stage_path(self._active_stage)
        _set_label_pixmap(
            self.stage_preview,
            img_path,
            f"컷 {p.index} — {STAGE_LABELS[self._active_stage]} 미생성\n아래 버튼을 눌러 생성하세요.",
        )

    def _add_panel(self) -> None:
        idx = len(self._project.panels) + 1
        self._project.panels.append(PanelItem(index=idx, title=f"장면 {idx}"))
        self._refresh_panel_lists()
        self.stage_panel_list.setCurrentRow(idx - 1)

    def _del_panel(self) -> None:
        row = self.stage_panel_list.currentRow()
        if 0 <= row < len(self._project.panels):
            self._project.panels.pop(row)
            for i, p in enumerate(self._project.panels, start=1):
                p.index = i
            self._refresh_panel_lists()

    def _char_ref_paths(self) -> list[str]:
        return [c.image_path for c in self._project.characters if c.image_path and Path(c.image_path).exists()]

    def _run_generate_current_stage(self) -> None:
        p = self._current_stage_panel()
        if p is None:
            return
        self._save_current_panel_meta()
        st = self._active_stage
        st_idx = STAGE_ORDER.index(st)
        prev_img = p.get_stage_path(STAGE_ORDER[st_idx - 1]) if st_idx > 0 else ""
        out_p = self._asset_dir() / f"p{p.index:02d}_{st}_{datetime.now().strftime('%H%M%S')}.png"
        self._set_busy(True, f"컷 {p.index} — {STAGE_LABELS[st]} 생성 중...")

        def task(status_cb, progress_cb):
            progress_cb(30, 100)
            res = generate_stage_artwork(
                st,
                p.visual_prompt or p.scene_desc,
                out_p,
                art_style=self._project.art_style,
                target_size=self._project.target_size(),
                engine_mode=self._engine_mode(),
                api_key=self._settings.get("gemini_api_key", ""),
                title=p.title,
                scene_desc=p.scene_desc,
                camera_angle=p.camera_angle,
                source_image=self._project.source_image_path or None,
                prev_stage_image=prev_img or None,
                character_refs=self._char_ref_paths(),
                style_refs=self._project.style_ref_images,
                directing_notes=self._project.directing_notes,
                era_setting=self._project.era_setting,
                context_text=self._project.source_text[:1500],
                local_sd_model=self._settings.get("local_sd_model", "stabilityai/sdxl-turbo"),
                status_cb=status_cb,
            )
            progress_cb(100, 100)
            return res

        def done(saved: Path) -> None:
            p.set_stage_path(st, str(saved))
            self._refresh_stage_preview()
            self._auto_save_progress(st, f"컷 {p.index} {STAGE_LABELS[st]} 완료")
            self._set_busy(False, f"컷 {p.index} {STAGE_LABELS[st]} 생성 완료 (자동 저장됨)")

        self._run_worker(task, done)

    def _run_generate_panel_all_stages(self) -> None:
        p = self._current_stage_panel()
        if p is None:
            return
        self._save_current_panel_meta()
        self._generate_panels_batch([p])

    def _run_generate_stage_only_batch(self) -> None:
        """현재 라디오로 고른 특정 단계(콘티/밑그림·스케치/선화·선따기/채색)만 선택 영역(또는 전체)에 일괄 생성합니다."""
        if not self._project.panels:
            return
        self._save_current_panel_meta()
        st = self._active_stage
        visible = list(getattr(self, "_visible_stage_panels", self._project.panels))
        if not visible:
            return
        sec_txt = self.stage_section_combo.currentText().split("[")[0].strip()
        self._generate_panels_batch(visible, label_prefix=f"{sec_txt} · {STAGE_LABELS[st]} 전용", only_stage=st)

    def _run_generate_selected_section(self) -> None:
        if not self._project.panels:
            return
        self._save_current_panel_meta()
        sec_idx = self.stage_section_combo.currentData()
        secs = self._project.get_sections()
        if sec_idx is None or sec_idx == -1:
            # 전체 보기 상태면 아직 채색이 안 끝난 첫 번째 영역을 자동 선택
            chosen = next((s for s in secs if s["panels"] and s["done_color"] < len(s["panels"])), secs[0])
            idx = self.stage_section_combo.findData(chosen["idx"])
            if idx >= 0:
                self.stage_section_combo.setCurrentIndex(idx)
            targets = list(chosen["panels"])
            sec_label = chosen["name"]
        else:
            chosen = secs[sec_idx] if 0 <= sec_idx < len(secs) else secs[0]
            targets = list(chosen["panels"])
            sec_label = chosen["name"]
        if not targets:
            QMessageBox.information(self, "빈 영역", "선택한 영역에 배정된 컷이 없습니다.")
            return
        self._generate_panels_batch(targets, label_prefix=sec_label)

    def _run_generate_all_panels(self) -> None:
        if not self._project.panels:
            return
        self._save_current_panel_meta()
        self._generate_panels_batch(list(self._project.panels), label_prefix="전체 컷")

    def _generate_panels_batch(
        self,
        targets: list[PanelItem],
        *,
        label_prefix: str = "",
        only_stage: StageName | None = None,
    ) -> None:
        out_dir = self._asset_dir()
        stamp = datetime.now().strftime("%H%M%S")
        engine = self._engine_mode()
        api_key = self._settings.get("gemini_api_key", "")
        local_model = self._settings.get("local_sd_model", "cagliostrolab/animagine-xl-3.1")
        char_refs = self._char_ref_paths()
        target_size = self._project.target_size()

        stage_desc = STAGE_LABELS[only_stage] if only_stage else "4단계(콘티→채색)"
        self._set_busy(True, f"{len(targets)}개 컷의 {stage_desc} 일괄 생성을 시작합니다...")

        def task(status_cb, progress_cb):
            effective = resolve_effective_engine(engine, api_key)
            if effective == "local_rtx":
                char_desc = " ".join(f"{c.name} {c.appearance}" for c in self._project.characters[:2])
                char_gender = self._project.characters[0].gender if self._project.characters else ""
                face_ref = (
                    char_refs[0]
                    if (self._project.ip_adapter_enabled and char_refs)
                    else None
                )
                generate_panels_batch_local_rtx(
                    targets,
                    out_dir,
                    art_style=self._project.art_style,
                    target_size=target_size,
                    character_desc=char_desc,
                    character_gender=char_gender,
                    character_face_ref=face_ref,
                    ip_adapter_scale=self._project.ip_adapter_scale,
                    source_image=self._project.source_image_path or None,
                    style_refs=self._project.style_ref_images,
                    local_sd_model=local_model,
                    stamp=stamp,
                    only_stage=only_stage,
                    era_setting=self._project.era_setting,
                    context_text=self._project.source_text[:1500],
                    status_cb=status_cb,
                    progress_cb=progress_cb,
                )
                return len(targets)

            stages_to_run: tuple[StageName, ...] = (only_stage,) if only_stage else STAGE_ORDER
            total = len(targets) * len(stages_to_run)
            done_n = 0
            for p in targets:
                prev_img: str | None = None
                if only_stage:
                    st_i = STAGE_ORDER.index(only_stage)
                    prev_img = p.get_stage_path(STAGE_ORDER[st_i - 1]) if st_i > 0 else None
                for st in stages_to_run:
                    status_cb(f"컷 {p.index} — {STAGE_LABELS[st]} 생성 중...")
                    out_p = out_dir / f"p{p.index:02d}_{st}_{stamp}.png"
                    generate_stage_artwork(
                        st,
                        p.visual_prompt or p.scene_desc,
                        out_p,
                        art_style=self._project.art_style,
                        target_size=target_size,
                        engine_mode=engine,
                        api_key=api_key,
                        title=p.title,
                        scene_desc=p.scene_desc,
                        camera_angle=p.camera_angle,
                        source_image=self._project.source_image_path or None,
                        prev_stage_image=prev_img or None,
                        character_refs=char_refs,
                        style_refs=self._project.style_ref_images,
                        directing_notes=self._project.directing_notes,
                        era_setting=self._project.era_setting,
                        context_text=self._project.source_text[:1500],
                        local_sd_model=local_model,
                    )
                    p.set_stage_path(st, str(out_p))
                    prev_img = str(out_p)
                    done_n += 1
                    progress_cb(int(100 * done_n / max(1, total)), 100)
            return len(targets)

        def done(count: int) -> None:
            self._refresh_section_combo()
            self._populate_stage_panel_list()
            self._refresh_stage_preview()
            self._refresh_compose_preview()
            tag = f"[{label_prefix}] " if label_prefix else ""
            step_key = only_stage or "color"
            self._auto_save_progress(step_key, f"{tag}{count}개 컷 {stage_desc} 작화 완료")
            self._set_busy(False, f"{tag}{count}개 컷 작화 완료 (자동 저장됨)")

        self._run_worker(task, done)

    # ------------------------------------------------------------------
    # 탭 4 액션: 연출 · 말풍선 · 효과음 & 내보내기
    # ------------------------------------------------------------------
    def _current_compose_panel(self) -> PanelItem | None:
        idx = self.compose_panel_combo.currentIndex()
        if 0 <= idx < len(self._project.panels):
            return self._project.panels[idx]
        return None

    def _on_compose_panel_changed(self, _idx: int) -> None:
        p = self._current_compose_panel()
        if p is None:
            return
        self._syncing_ui = True
        ei = self.effect_combo.findData(p.effect_preset)
        self.effect_combo.setCurrentIndex(max(0, ei))
        self.bubble_list.clear()
        for b in p.bubbles:
            self.bubble_list.addItem(f"[{b.style}] {b.text[:28]}")
        self.sfx_list.clear()
        for s in p.sfx_items:
            self.sfx_list.addItem(f"{s.text} ({s.color})")
        self._syncing_ui = False
        if p.bubbles:
            self.bubble_list.setCurrentRow(0)
        if p.sfx_items:
            self.sfx_list.setCurrentRow(0)
        self._refresh_compose_preview()

    def _on_effect_changed(self) -> None:
        if self._syncing_ui:
            return
        p = self._current_compose_panel()
        if p is not None:
            p.effect_preset = str(self.effect_combo.currentData() or "none")
            self._refresh_compose_preview()

    def _on_bubble_selected(self, row: int) -> None:
        p = self._current_compose_panel()
        if p is None or row < 0 or row >= len(p.bubbles):
            return
        self._syncing_ui = True
        b = p.bubbles[row]
        si = self.b_style_combo.findData(b.style)
        self.b_style_combo.setCurrentIndex(max(0, si))
        self.b_text_edit.setText(b.text)
        self.b_x_spin.setValue(b.x_pct)
        self.b_y_spin.setValue(b.y_pct)
        self.b_size_spin.setValue(b.font_size)
        self._syncing_ui = False

    def _save_current_bubble(self) -> None:
        if self._syncing_ui:
            return
        p = self._current_compose_panel()
        row = self.bubble_list.currentRow()
        if p is None or row < 0 or row >= len(p.bubbles):
            return
        b = p.bubbles[row]
        b.style = str(self.b_style_combo.currentData() or "normal")
        b.text = self.b_text_edit.text()
        b.x_pct = float(self.b_x_spin.value())
        b.y_pct = float(self.b_y_spin.value())
        b.font_size = int(self.b_size_spin.value())
        self.bubble_list.item(row).setText(f"[{b.style}] {b.text[:28]}")
        self._refresh_compose_preview()

    def _add_bubble(self) -> None:
        p = self._current_compose_panel()
        if p is None:
            return
        p.bubbles.append(SpeechBubble(text="새 대사를 입력하세요", style="normal", x_pct=0.5, y_pct=0.22))
        self._on_compose_panel_changed(self.compose_panel_combo.currentIndex())
        self.bubble_list.setCurrentRow(len(p.bubbles) - 1)

    def _del_bubble(self) -> None:
        p = self._current_compose_panel()
        row = self.bubble_list.currentRow()
        if p is not None and 0 <= row < len(p.bubbles):
            p.bubbles.pop(row)
            self._on_compose_panel_changed(self.compose_panel_combo.currentIndex())

    def _on_sfx_selected(self, row: int) -> None:
        p = self._current_compose_panel()
        if p is None or row < 0 or row >= len(p.sfx_items):
            return
        self._syncing_ui = True
        s = p.sfx_items[row]
        self.s_text_edit.setText(s.text)
        ci = self.s_color_combo.findData(s.color)
        self.s_color_combo.setCurrentIndex(max(0, ci))
        self.s_x_spin.setValue(s.x_pct)
        self.s_y_spin.setValue(s.y_pct)
        self.s_angle_spin.setValue(int(round(s.angle)))
        self._syncing_ui = False

    def _save_current_sfx(self) -> None:
        if self._syncing_ui:
            return
        p = self._current_compose_panel()
        row = self.sfx_list.currentRow()
        if p is None or row < 0 or row >= len(p.sfx_items):
            return
        s = p.sfx_items[row]
        s.text = self.s_text_edit.text()
        s.color = str(self.s_color_combo.currentData() or "#ef4444")
        s.x_pct = float(self.s_x_spin.value())
        s.y_pct = float(self.s_y_spin.value())
        s.angle = float(self.s_angle_spin.value())
        self.sfx_list.item(row).setText(f"{s.text} ({s.color})")
        self._refresh_compose_preview()

    def _add_sfx(self) -> None:
        p = self._current_compose_panel()
        if p is None:
            return
        p.sfx_items.append(SfxItem(text="두근두근", x_pct=0.78, y_pct=0.80))
        self._on_compose_panel_changed(self.compose_panel_combo.currentIndex())
        self.sfx_list.setCurrentRow(len(p.sfx_items) - 1)

    def _del_sfx(self) -> None:
        p = self._current_compose_panel()
        row = self.sfx_list.currentRow()
        if p is not None and 0 <= row < len(p.sfx_items):
            p.sfx_items.pop(row)
            self._on_compose_panel_changed(self.compose_panel_combo.currentIndex())

    def _on_output_options_changed(self) -> None:
        if self._syncing_ui:
            return
        self._project.output_stage = str(self.output_stage_combo.currentData() or "auto")
        self._project.output_color_mode = str(self.color_mode_combo.currentData() or "color")
        self._refresh_compose_preview()

    def _refresh_compose_preview(self) -> None:
        p = self._current_compose_panel()
        if p is None:
            _set_label_pixmap(self.compose_preview, None, "편집할 컷이 없습니다.")
            return
        rendered = render_panel_with_overlays(
            p,
            target_size=self._project.target_size(),
            stage_override=self._project.output_stage,
            color_mode=self._project.output_color_mode,
        )
        _set_label_pixmap(self.compose_preview, _pil_to_pixmap(rendered), "")

    # ------------------------------------------------------------------
    # 최종 내보내기 5종 (컬러/흑백 및 선택 단계 반영)
    # ------------------------------------------------------------------
    def _export_section_vertical_scrolls(self) -> None:
        if not self._project.panels:
            return
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        folder = QFileDialog.getExistingDirectory(
            self, "영역별(기·승·전·결) 세로 웹툰 PNG 저장 폴더 선택", str(EXPORTS_DIR)
        )
        if not folder:
            return
        secs = self._project.get_sections()
        saved = export_vertical_scroll_by_sections(
            secs,
            folder,
            title=self._project.title,
            target_size=self._project.target_size(),
            stage_override=self._project.output_stage,
            color_mode=self._project.output_color_mode,
        )
        self._last_export_path = Path(folder)
        self._project.exported = True
        self._auto_save_progress("compose", f"영역별 세로 웹툰 {len(saved)}개 파일 분할 내보내기 완료 ({self._project.output_color_mode})")
        self.btn_open_export.setEnabled(True)
        self.status_lbl.setText(f"영역별 세로 웹툰 {len(saved)}개 파일 저장 완료!")
        QMessageBox.information(
            self,
            "분할 내보내기 완료",
            f"총 {len(saved)}개 영역의 세로 스크롤 웹툰 PNG를 저장했습니다:\n{folder}",
        )

    def _export_vertical_scroll(self) -> None:
        if not self._project.panels:
            return
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "세로 스크롤 웹툰 합본 저장",
            str(EXPORTS_DIR / f"{self._project.title}_웹툰합본.png"),
            "PNG 이미지 (*.png)",
        )
        if not path:
            return
        saved = export_vertical_scroll_png(
            self._project.panels,
            path,
            target_size=self._project.target_size(),
            stage_override=self._project.output_stage,
            color_mode=self._project.output_color_mode,
        )
        self._last_export_path = saved
        self._project.exported = True
        self._auto_save_progress("compose", f"세로 웹툰 합본 PNG 내보내기 완료 ({saved.name})")
        self.btn_open_export.setEnabled(True)
        self.status_lbl.setText(f"세로 웹툰 합본 저장 완료: {saved.name}")
        QMessageBox.information(self, "내보내기 완료", f"세로 스크롤 웹툰을 저장했습니다:\n{saved}")

    def _export_youtube_slides(self) -> None:
        if not self._project.panels:
            return
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        folder = QFileDialog.getExistingDirectory(
            self, "16:9 유튜브 슬라이드 저장 폴더 선택", str(EXPORTS_DIR)
        )
        if not folder:
            return
        saved = export_slides_16_9(
            self._project.panels,
            folder,
            target_size=self._project.target_size(),
            stage_override=self._project.output_stage,
            color_mode=self._project.output_color_mode,
        )
        self._last_export_path = Path(folder)
        self.btn_open_export.setEnabled(True)
        self.status_lbl.setText(f"16:9 유튜브 슬라이드 {len(saved)}장 저장 완료!")
        QMessageBox.information(self, "내보내기 완료", f"총 {len(saved)}장의 16:9 슬라이드를 저장했습니다:\n{folder}")

    def _export_individual_pngs(self) -> None:
        if not self._project.panels:
            return
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        folder = QFileDialog.getExistingDirectory(
            self, "개별 컷 PNG 저장 폴더 선택", str(EXPORTS_DIR)
        )
        if not folder:
            return
        out_dir = Path(folder)
        for p in self._project.panels:
            img = render_panel_with_overlays(
                p,
                target_size=self._project.target_size(),
                stage_override=self._project.output_stage,
                color_mode=self._project.output_color_mode,
            )
            img.save(str(out_dir / f"panel_{p.index:02d}.png"), format="PNG")
        self._last_export_path = out_dir
        self.btn_open_export.setEnabled(True)
        self.status_lbl.setText(f"개별 컷 PNG {len(self._project.panels)}장 저장 완료!")
        QMessageBox.information(self, "내보내기 완료", f"총 {len(self._project.panels)}장의 컷 이미지를 저장했습니다:\n{folder}")

    def _export_pdf(self) -> None:
        if not self._project.panels:
            return
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "PDF 문서로 내보내기",
            str(EXPORTS_DIR / f"{self._project.title}.pdf"),
            "PDF 문서 (*.pdf)",
        )
        if not path:
            return
        is_80s = self._project.aspect_preset == "manga_print_80s"
        saved = export_webtoon_pdf(
            self._project.panels,
            path,
            target_size=self._project.target_size(),
            manga_80s_layout=is_80s,
            title=self._project.title,
            stage_override=self._project.output_stage,
            color_mode=self._project.output_color_mode,
        )
        self._last_export_path = saved
        self._project.exported = True
        mode_tag = "80년대 만화책 A4 4컷 PDF" if is_80s else "PDF 문서"
        self._auto_save_progress("compose", f"{mode_tag} 내보내기 완료 ({saved.name})")
        self.btn_open_export.setEnabled(True)
        self.status_lbl.setText(f"{mode_tag} 저장 완료: {saved.name}")
        QMessageBox.information(self, "내보내기 완료", f"{mode_tag}를 저장했습니다:\n{saved}")

    def _export_video(self, *, default_deliverable: str = "video_only") -> None:
        if not self._project.panels:
            QMessageBox.information(self, "컷 없음", "먼저 웹툰 컷을 생성해 주세요.")
            return
        dlg = _VideoExportDialog(self, default_deliverable=default_deliverable)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        opts = dlg.values()
        deliv = opts.get("deliverable", "video_only")
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

        if deliv in ("webtoon_only", "both"):
            saved_scroll = export_vertical_scroll_png(
                self._project.panels,
                EXPORTS_DIR / f"{self._project.title}_웹툰.png",
                target_size=self._project.target_size(),
                stage_override=self._project.output_stage,
                color_mode=self._project.output_color_mode,
            )
            self._last_export_path = saved_scroll
            self.btn_open_export.setEnabled(True)
            if deliv == "webtoon_only":
                self._project.exported = True
                self.status_lbl.setText(f"웹툰 저장 완료: {saved_scroll.name}")
                QMessageBox.information(self, "웹툰 내보내기 완료", f"웹툰 이미지를 저장했습니다:\n{saved_scroll}")
                return

        mode_tag = opts["mode"]
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "웹툰 영상(MP4) 저장",
            str(EXPORTS_DIR / f"{self._project.title}_{mode_tag}.mp4"),
            "MP4 영상 (*.mp4)",
        )
        if not out_path:
            return

        self.status_lbl.setText("웹툰 영상(MP4) 제작을 시작합니다...")
        self._video_worker = _VideoExportWorker(
            list(self._project.panels),
            Path(out_path),
            opts,
            self._project.target_size(),
            self._project.output_stage,
            self._project.output_color_mode,
            parent=self,
        )
        self._video_worker.status.connect(self.status_lbl.setText)
        self._video_worker.done.connect(self._on_video_export_done)
        self._video_worker.failed.connect(lambda err: QMessageBox.critical(self, "영상 제작 오류", err))
        self._video_worker.start()

    def _on_video_export_done(self, mp4_path: Path, srt_path: Path | None) -> None:
        self._last_export_path = mp4_path
        self._project.exported = True
        self.btn_open_export.setEnabled(True)
        self.status_lbl.setText(f"웹툰 영상(MP4) 저장 완료: {mp4_path.name}")
        extra = f"\n자막 파일: {srt_path.name}" if srt_path else ""
        QMessageBox.information(
            self,
            "웹툰 영상 완성",
            f"웹툰 영상(MP4)을 완성했습니다!\n\n저장 위치: {mp4_path}{extra}",
        )

    def _open_last_export(self) -> None:
        if self._last_export_path and self._last_export_path.exists():
            target = self._last_export_path if self._last_export_path.is_dir() else self._last_export_path.parent
            os.startfile(str(target))
            return
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(EXPORTS_DIR))

    # ------------------------------------------------------------------
    # 동기화 / 워커 / 드래그 앤 드롭
    # ------------------------------------------------------------------
    def _sync_project_meta_from_ui(self) -> None:
        if self._syncing_ui:
            return
        self._project.title = self.proj_title_edit.text().strip() or "새 웹툰 프로젝트"
        self._project.synopsis = self.proj_synopsis_edit.toPlainText().strip()
        self._project.directing_notes = self.dir_notes_edit.text().strip()

    def _refresh_all_views(self) -> None:
        self._syncing_ui = True
        self.proj_title_edit.setText(self._project.title)
        self.proj_synopsis_edit.setPlainText(self._project.synopsis)
        self.source_text_edit.setPlainText(self._project.source_text)
        self.src_img_input.setText(self._project.source_image_path)
        self.dir_notes_edit.setText(self._project.directing_notes)
        ei = self.era_combo.findData(self._project.era_setting)
        if ei >= 0:
            self.era_combo.setCurrentIndex(ei)
        si = self.style_combo.findData(self._project.art_style)
        if si >= 0:
            self.style_combo.setCurrentIndex(si)
        ai = self.aspect_combo.findData(self._project.aspect_preset)
        if ai >= 0:
            self.aspect_combo.setCurrentIndex(ai)
        sci = self.section_count_combo.findData(self._project.section_count)
        if sci >= 0:
            self.section_count_combo.setCurrentIndex(sci)
        osi = self.output_stage_combo.findData(self._project.output_stage)
        if osi >= 0:
            self.output_stage_combo.setCurrentIndex(osi)
        cmi = self.color_mode_combo.findData(self._project.output_color_mode)
        if cmi >= 0:
            self.color_mode_combo.setCurrentIndex(cmi)
        self.cb_ip_adapter.setChecked(self._project.ip_adapter_enabled)
        self.ip_scale_spin.setValue(self._project.ip_adapter_scale)
        self._syncing_ui = False
        self._refresh_moodboard_label()
        self._refresh_design_lists()
        self._refresh_panel_lists()
        self._refresh_timeline_bar()

    def _refresh_design_lists(self) -> None:
        self.char_list.clear()
        for c in self._project.characters:
            self.char_list.addItem(f"{c.name} ({c.role})")
        if self._project.characters:
            self.char_list.setCurrentRow(0)
        else:
            self._syncing_ui = True
            self.char_name_edit.clear()
            self.char_role_edit.clear()
            self.char_gender_combo.setCurrentIndex(0)
            self.char_app_edit.clear()
            self.char_preview.clear()
            self.char_preview.setText("캐릭터 시트 미리보기")
            self._syncing_ui = False

        self.bg_list.clear()
        for b in self._project.backgrounds:
            self.bg_list.addItem(f"{b.name} — {b.mood}")
        if self._project.backgrounds:
            self.bg_list.setCurrentRow(0)
        else:
            self._syncing_ui = True
            self.bg_name_edit.clear()
            self.bg_mood_edit.clear()
            self.bg_desc_edit.clear()
            self.bg_preview.clear()
            self.bg_preview.setText("배경 시트 미리보기")
            self._syncing_ui = False

    def _refresh_panel_lists(self) -> None:
        self._refresh_section_combo()
        self._populate_stage_panel_list()
        self.compose_panel_combo.clear()
        for p in self._project.panels:
            label = f"컷 {p.index}: {p.title or p.scene_desc[:18]}"
            self.compose_panel_combo.addItem(label)
        if self._project.panels:
            self.compose_panel_combo.setCurrentIndex(0)
            self._on_compose_panel_changed(0)
        else:
            self._syncing_ui = True
            self.panel_title_edit.clear()
            self.panel_camera_edit.clear()
            self.panel_desc_edit.clear()
            self.panel_prompt_edit.clear()
            self.stage_preview.clear()
            self.stage_preview.setText("생성된 컷 이미지 미리보기")
            self.compose_preview.clear()
            self.compose_preview.setText("연출·대사 미리보기")
            self.bubble_list.clear()
            self.sfx_list.clear()
            self.b_text_edit.clear()
            self.s_text_edit.clear()
            self.effect_combo.setCurrentIndex(0)
            self._syncing_ui = False

    def _on_tab_changed(self, idx: int) -> None:
        self._update_step_guide(idx)
        if idx == 2:
            self._refresh_stage_preview()
        elif idx == 3:
            self._refresh_compose_preview()

    def _run_worker(self, task: Callable, on_done: Callable) -> None:
        worker = _WorkerThread(task, self)
        self._worker = worker
        worker.status.connect(self.status_lbl.setText)
        worker.progress.connect(lambda c, t: (self.progress_bar.setMaximum(max(1, t)), self.progress_bar.setValue(c)))

        def _ok(res) -> None:
            self._worker = None
            on_done(res)

        def _fail(msg: str) -> None:
            self._worker = None
            self._set_busy(False, f"오류: {msg[:140]}")
            QMessageBox.critical(self, "작업 실패", msg)

        worker.finished_ok.connect(_ok)
        worker.failed.connect(_fail)
        worker.start()

    def _set_busy(self, busy: bool, message: str) -> None:
        for btn in (
            self.btn_plan_story,
            self.btn_one_click,
            self.btn_gen_char,
            self.btn_gen_bg,
            self.btn_gen_single_stage,
            self.btn_gen_stage_only_batch,
            self.btn_gen_panel_all,
            self.btn_gen_section_all,
            self.btn_gen_all_panels,
        ):
            btn.setEnabled(not busy)
        self.status_lbl.setText(message)
        if busy:
            self.progress_bar.setValue(0)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if not p.exists():
                continue
            ext = p.suffix.lower()
            if ext in IMAGE_EXTENSIONS:
                self.src_img_input.setText(str(p))
                self._project.source_image_path = str(p)
                self.rb_image.setChecked(True)
                self.tabs.setCurrentIndex(0)
                self.status_lbl.setText(f"이미지 불러옴: {p.name}")
                return
            if ext in TEXT_DOC_EXTENSIONS:
                try:
                    txt = load_story_document(p)
                except Exception as exc:
                    QMessageBox.critical(self, "문서 불러오기 실패", str(exc))
                    return
                self.tabs.setCurrentIndex(0)
                self._after_novel_loaded(p, txt)
                return


def main() -> int:
    ensure_utf8_console()
    app = QApplication(sys.argv)
    app.setApplicationName("Webtoon Studio")
    win = WebtoonStudioWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
