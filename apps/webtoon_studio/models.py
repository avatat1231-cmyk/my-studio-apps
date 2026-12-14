"""Webtoon Studio 프로젝트·캐릭터·배경·컷·말풍선·효과음 데이터 모델."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Literal

StageName = Literal["conti", "sketch", "lineart", "color"]
STAGE_ORDER: tuple[StageName, ...] = ("conti", "sketch", "lineart", "color")
STAGE_LABELS: dict[StageName, str] = {
    "conti": "① 콘티 (구도)",
    "sketch": "② 밑그림 (스케치)",
    "lineart": "③ 선화 (선따기)",
    "color": "④ 채색 (완성)",
}

COLOR_OUTPUT_MODES: list[tuple[str, str]] = [
    ("color", "🎨 컬러 (Color — 기본)"),
    ("grayscale", "⚫ 흑백 (만화책 그레이스케일 · 인쇄 추천)"),
    ("bw_ink", "✒ 순수 흑백 잉크 (고대비 펜선 · 프린트용)"),
]

PIPELINE_STEPS: list[tuple[str, str, int, StageName | None]] = [
    ("story", "1. 스토리 구상", 0, None),
    ("design", "2. 캐릭터·배경", 1, None),
    ("conti", "3. 콘티", 2, "conti"),
    ("sketch", "4. 밑그림", 2, "sketch"),
    ("lineart", "5. 선화", 2, "lineart"),
    ("color", "6. 채색", 2, "color"),
    ("compose", "7. 연출·대사", 3, None),
]

SECTION_TEMPLATES: dict[int, list[str]] = {
    4: ["1. 기 (도입)", "2. 승 (전개)", "3. 전 (위기·절정)", "4. 결 (결말)"],
    5: ["1. 발단", "2. 전개", "3. 위기", "4. 절정", "5. 결말"],
    6: ["1. 도입", "2. 전개 1", "3. 전개 2", "4. 위기", "5. 절정", "6. 결말"],
}

ART_STYLES: list[tuple[str, str]] = [
    ("korean_webtoon", "한국 로맨스/드라마 웹툰 (선명한 선화 + 화사한 셀 채색)"),
    ("literature_watercolor", "문학 감성 수채화 일러스트 (따뜻한 질감 · 교과서/강의 추천)"),
    ("action_fantasy", "역동적 액션/판타지 웹툰 (강한 명암 + 드라마틱 연출)"),
    ("traditional_ink", "고전 한국화/수묵 담채 웹툰 (고전 시가·고전 소설 추천)"),
    ("clean_daily", "깔끔한 일상툰/감성 컷툰 (파스텔 톤 · 읽기 편한 스타일)"),
    ("80s_geukhwa", "80년대 고전 극화체 만화 (이현세·박봉성 스타일 · 굵은 펜선+빈티지 지면)"),
]

ERA_PRESETS: list[tuple[str, str]] = [
    ("auto", "🔍 시대 자동 감지 (원고 분석 — 추천)"),
    ("historical_ming", "🏮 고전 명나라·중국 사극 (한푸·누각·사찰 · 현대 요소 차단)"),
    ("historical_joseon", "🏯 고전 조선·한국 사극 (한복·한옥·기와 · 현대 요소 차단)"),
    ("modern", "🏙 현대극 (서울·일상·오피스·스릴러)"),
    ("scifi_fantasy", "✨ 판타지 / SF / 무협"),
]

ASPECT_PRESETS: list[tuple[str, str, tuple[int, int]]] = [
    ("webtoon_vertical", "세로 스크롤 웹툰 (9:16 · 720×1280)", (720, 1280)),
    ("manga_print_80s", "80년대 만화책 규격 (인쇄·학생 배포용 4컷/페이지 · 3:4)", (768, 1024)),
    ("square_cut", "정사각 컷툰 (1:1 · 1024×1024)", (1024, 1024)),
    ("youtube_16_9", "유튜브 강의 삽화 (16:9 · 1280×720)", (1280, 720)),
]

EFFECT_PRESETS: list[tuple[str, str]] = [
    ("none", "연출 없음 (원본 유지)"),
    ("speed_lines", "집중선 (충격·강조 장면)"),
    ("vignette", "감성 비네트 (회상·여운)"),
    ("sunset_warm", "따뜻한 노을 톤 (서정·감동)"),
    ("night_dramatic", "푸른 야경 톤 (긴장·고독)"),
    ("halftone", "만화 스크린톤 (클래식 웹툰)"),
]

DIRECTING_PRESETS: list[tuple[str, str]] = [
    ("", "직접 입력 / 기본 연출"),
    (
        "서정적 문학 웹툰: 여백을 넉넉히 두고, 한 말풍선에 대사는 1~2줄로 간결하게, 인물 표정 클로즈업과 감성 배경을 교차 배치",
        "서정적 문학 웹툰 (여백·감성 클로즈업·간결한 대사)",
    ),
    (
        "긴박한 드라마/액션: 빠른 컷 전환, 로우앵글과 대각선 구도 적극 활용, 짧고 강렬한 외침 대사와 효과음 배치",
        "긴박한 드라마/액션 (빠른 컷 전환·역동적 구도)",
    ),
    (
        "유튜브 국어·문학 해설 삽화: 작품의 핵심 사건과 상징물이 한눈에 보이도록 명확한 구도, 차분한 내레이션 중심",
        "유튜브 문학 해설 삽화 (핵심 사건 명확·내레이션 중심)",
    ),
    (
        "부드러운 일상·공감 웹툰: 따뜻한 파스텔 톤, 대화 위주의 리듬감 있는 미디엄 샷과 친근한 표정 연출",
        "부드러운 일상·공감 웹툰 (따뜻한 대화 중심)",
    ),
]


@dataclass
class SpeechBubble:
    speaker: str = ""
    text: str = ""
    style: str = "normal"  # normal | shout | thought | narration
    x_pct: float = 0.50
    y_pct: float = 0.16
    font_size: int = 28


@dataclass
class SfxItem:
    text: str = ""
    x_pct: float = 0.78
    y_pct: float = 0.78
    color: str = "#ef4444"
    font_size: int = 44
    angle: float = -10.0


@dataclass
class CharacterSheet:
    name: str
    role: str = "주인공"
    gender: str = ""  # "male" | "female" | ""
    appearance: str = ""
    personality: str = ""
    image_path: str = ""


@dataclass
class BackgroundSheet:
    name: str
    mood: str = ""
    description: str = ""
    image_path: str = ""


@dataclass
class PanelItem:
    index: int
    title: str = ""
    scene_desc: str = ""
    camera_angle: str = "미디엄 샷"
    visual_prompt: str = ""
    effect_preset: str = "none"
    conti_path: str = ""
    sketch_path: str = ""
    lineart_path: str = ""
    color_path: str = ""
    bubbles: list[SpeechBubble] = field(default_factory=list)
    sfx_items: list[SfxItem] = field(default_factory=list)

    def get_stage_path(self, stage: StageName) -> str:
        return str(getattr(self, f"{stage}_path", "") or "")

    def set_stage_path(self, stage: StageName, path: str) -> None:
        setattr(self, f"{stage}_path", path)

    def best_available_image(self) -> str:
        """채색 → 선화 → 밑그림 → 콘티 순으로 가장 완성도 높은 이미지 경로를 반환합니다."""
        for st in ("color", "lineart", "sketch", "conti"):
            p = self.get_stage_path(st)
            if p and Path(p).exists():
                return p
        return ""


@dataclass
class TimelineEntry:
    timestamp: str
    step_key: str
    message: str
    snapshot_path: str = ""


@dataclass
class WebtoonProject:
    title: str = "새 웹툰 프로젝트"
    input_mode: str = "novel"  # novel | concept | image
    source_text: str = ""
    source_image_path: str = ""
    art_style: str = "korean_webtoon"
    aspect_preset: str = "webtoon_vertical"
    era_setting: str = "auto"  # auto | historical_ming | historical_joseon | modern | scifi_fantasy
    directing_notes: str = ""
    style_ref_images: list[str] = field(default_factory=list)
    synopsis: str = ""
    characters: list[CharacterSheet] = field(default_factory=list)
    backgrounds: list[BackgroundSheet] = field(default_factory=list)
    panels: list[PanelItem] = field(default_factory=list)
    timeline: list[TimelineEntry] = field(default_factory=list)
    last_saved_at: str = ""
    exported: bool = False
    section_count: int = 4
    output_color_mode: str = "color"  # color | grayscale | bw_ink
    output_stage: str = "auto"  # auto | conti | sketch | lineart | color
    series_dir: str = ""
    episode_number: int = 1
    ip_adapter_enabled: bool = True
    ip_adapter_scale: float = 0.60

    def get_sections(self, count: int | None = None) -> list[dict]:
        """전체 컷을 4개(기·승·전·결) ~ 6개 영역으로 균등 분할해 반환합니다."""
        n_sec = max(4, min(6, int(count or self.section_count or 4)))
        names = SECTION_TEMPLATES.get(n_sec, SECTION_TEMPLATES[4])
        total = len(self.panels)
        sections: list[dict] = []
        if total == 0:
            for idx, name in enumerate(names):
                sections.append(
                    {"idx": idx, "name": name, "panels": [], "start_no": 0, "end_no": 0, "done_color": 0}
                )
            return sections

        for idx, name in enumerate(names):
            lo = int(round(idx * total / n_sec))
            hi = int(round((idx + 1) * total / n_sec))
            sub = self.panels[lo:hi]
            done_c = sum(1 for p in sub if p.color_path and Path(p.color_path).exists())
            sections.append(
                {
                    "idx": idx,
                    "name": name,
                    "panels": sub,
                    "start_no": sub[0].index if sub else 0,
                    "end_no": sub[-1].index if sub else 0,
                    "done_color": done_c,
                }
            )
        return sections

    def target_size(self) -> tuple[int, int]:
        for key, _lbl, dims in ASPECT_PRESETS:
            if key == self.aspect_preset:
                return dims
        return (720, 1280)

    def add_timeline_event(self, step_key: str, message: str, snapshot_path: str = "") -> TimelineEntry:
        entry = TimelineEntry(
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            step_key=step_key,
            message=message,
            snapshot_path=snapshot_path,
        )
        self.timeline.append(entry)
        return entry

    def compute_pipeline_progress(self) -> list[dict]:
        """7단계 웹툰 공정의 현재 완료/진행/대기 상태를 계산합니다."""
        total_panels = len(self.panels)
        results: list[dict] = []

        # 1) 스토리 구상
        story_done = total_panels > 0
        results.append(
            {
                "key": "story",
                "label": "1. 스토리 구상",
                "status": "done" if story_done else "pending",
                "detail": f"{total_panels}컷 기획됨" if story_done else "대기",
                "tab_idx": 0,
                "stage": None,
                "first_pending_panel": 0,
            }
        )

        # 2) 캐릭터·배경 디자인
        total_designs = len(self.characters) + len(self.backgrounds)
        done_designs = sum(1 for c in self.characters if c.image_path and Path(c.image_path).exists()) + sum(
            1 for b in self.backgrounds if b.image_path and Path(b.image_path).exists()
        )
        if total_designs > 0 and done_designs >= total_designs:
            d_status = "done"
        elif done_designs > 0:
            d_status = "in_progress"
        else:
            d_status = "pending"
        results.append(
            {
                "key": "design",
                "label": "2. 캐릭터·배경",
                "status": d_status,
                "detail": f"{done_designs}/{total_designs}장" if total_designs else "선택",
                "tab_idx": 1,
                "stage": None,
                "first_pending_panel": 0,
            }
        )

        # 3~6) 콘티 / 밑그림 / 선화 / 채색
        stage_meta = [
            ("conti", "3. 콘티"),
            ("sketch", "4. 밑그림"),
            ("lineart", "5. 선화"),
            ("color", "6. 채색"),
        ]
        for st_key, st_label in stage_meta:
            done_cnt = 0
            first_missing = 0
            found_missing = False
            for idx, p in enumerate(self.panels):
                sp = p.get_stage_path(st_key)  # type: ignore[arg-type]
                if sp and Path(sp).exists():
                    done_cnt += 1
                elif not found_missing:
                    first_missing = idx
                    found_missing = True
            if total_panels > 0 and done_cnt >= total_panels:
                st_status = "done"
            elif done_cnt > 0:
                st_status = "in_progress"
            else:
                st_status = "pending"
            results.append(
                {
                    "key": st_key,
                    "label": st_label,
                    "status": st_status,
                    "detail": f"{done_cnt}/{total_panels}컷" if total_panels else "대기",
                    "tab_idx": 2,
                    "stage": st_key,
                    "first_pending_panel": first_missing,
                }
            )

        # 7) 연출·대사·내보내기
        has_overlay = any(p.bubbles or p.sfx_items or p.effect_preset != "none" for p in self.panels)
        if self.exported:
            c_status, c_detail = "done", "내보내기 완료"
        elif total_panels > 0 and has_overlay:
            c_status, c_detail = "in_progress", "편집 중"
        else:
            c_status, c_detail = "pending", "대기"
        results.append(
            {
                "key": "compose",
                "label": "7. 연출·대사",
                "status": c_status,
                "detail": c_detail,
                "tab_idx": 3,
                "stage": None,
                "first_pending_panel": 0,
            }
        )
        return results

    def recommend_next_step(self) -> dict:
        """현재 상태에서 작업자가 바로 이어서 해야 할 다음 단계를 자동 추천합니다."""
        steps = self.compute_pipeline_progress()
        # 1) 스토리가 아직 없으면 스토리 구상 추천
        if steps[0]["status"] != "done":
            return {
                "step": steps[0],
                "summary": "소설·콘셉트·사진을 입력하고 [1. 스토리 구상]을 시작하세요.",
            }
        # 2) 캐릭터/배경이 있는데 시트가 하나도 안 그려졌고 사진 모드가 아니라면 디자인 추천
        if self.input_mode != "image" and (self.characters or self.backgrounds) and steps[1]["status"] == "pending":
            return {
                "step": steps[1],
                "summary": "캐릭터·배경 디자인 시트를 그리면 모든 컷의 얼굴·의상이 통일됩니다.",
            }
        # 3) 콘티 -> 밑그림 -> 선화 -> 채색 순으로 미완료 단계 추천
        for st in steps[2:6]:
            if st["status"] != "done":
                p_no = st["first_pending_panel"] + 1
                return {
                    "step": st,
                    "summary": f"{st['label']} ({st['detail']}) — 컷 {p_no}부터 이어서 작업하세요.",
                }
        # 4) 채색까지 모두 끝났으면 연출·대사·내보내기 추천
        if steps[6]["status"] != "done":
            return {
                "step": steps[6],
                "summary": "모든 컷 채색 완료! 말풍선·효과음을 다듬고 최종 웹툰을 내보내세요.",
            }
        return {
            "step": steps[6],
            "summary": "모든 공정이 완료되었습니다! 필요 시 원하는 단계를 클릭해 수정할 수 있습니다.",
        }

    def save_checkpoint(self, checkpoints_dir: Path | str, step_key: str, note: str = "") -> Path:
        """현재 작업 상태를 타임스탬프 체크포인트(.wtproj.json)로 중간 저장하고 타임라인에 기록합니다."""
        cdir = Path(checkpoints_dir)
        cdir.mkdir(parents=True, exist_ok=True)
        safe_title = re.sub(r"[^A-Za-z0-9가-힣_-]+", "_", self.title.strip()).strip("_") or "webtoon"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        ckpt_path = cdir / f"{safe_title}_{step_key}_{stamp}.wtproj.json"
        msg = note.strip() or f"{step_key} 단계 중간 저장"
        self.last_saved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.add_timeline_event(step_key, msg, snapshot_path=str(ckpt_path))
        self.save(ckpt_path)
        return ckpt_path

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "WebtoonProject":
        def _clean_kwargs(dc_cls, raw: dict) -> dict:
            valid = {f.name for f in fields(dc_cls)}
            return {k: v for k, v in raw.items() if k in valid}

        chars: list[CharacterSheet] = []
        for c in data.get("characters", []):
            if not isinstance(c, dict):
                continue
            ck = _clean_kwargs(CharacterSheet, c)
            ck.setdefault("name", str(c.get("name") or "등장인물"))
            chars.append(CharacterSheet(**ck))

        bgs: list[BackgroundSheet] = []
        for b in data.get("backgrounds", []):
            if not isinstance(b, dict):
                continue
            bk = _clean_kwargs(BackgroundSheet, b)
            bk.setdefault("name", str(b.get("name") or "주요 배경"))
            bgs.append(BackgroundSheet(**bk))

        panels: list[PanelItem] = []
        for idx, p in enumerate(data.get("panels", []), start=1):
            if not isinstance(p, dict):
                continue
            bubbles = [
                SpeechBubble(**_clean_kwargs(SpeechBubble, b))
                for b in p.get("bubbles", [])
                if isinstance(b, dict)
            ]
            sfx_items = [
                SfxItem(**_clean_kwargs(SfxItem, s))
                for s in p.get("sfx_items", [])
                if isinstance(s, dict)
            ]
            p_copy = _clean_kwargs(PanelItem, p)
            if not p_copy.get("title") and p.get("name"):
                p_copy["title"] = str(p.get("name"))
            p_copy["bubbles"] = bubbles
            p_copy["sfx_items"] = sfx_items
            p_copy["index"] = int(p_copy.get("index") or idx)
            panels.append(PanelItem(**p_copy))

        timeline: list[TimelineEntry] = []
        for t in data.get("timeline", []):
            if not isinstance(t, dict):
                continue
            tk = _clean_kwargs(TimelineEntry, t)
            if {"timestamp", "step_key", "message"}.issubset(tk.keys()):
                timeline.append(TimelineEntry(**tk))
        return cls(
            title=str(data.get("title") or "새 웹툰 프로젝트"),
            input_mode=str(data.get("input_mode") or "novel"),
            source_text=str(data.get("source_text") or ""),
            source_image_path=str(data.get("source_image_path") or ""),
            art_style=str(data.get("art_style") or "korean_webtoon"),
            aspect_preset=str(data.get("aspect_preset") or "webtoon_vertical"),
            era_setting=str(data.get("era_setting") or "auto"),
            directing_notes=str(data.get("directing_notes") or ""),
            style_ref_images=[str(x) for x in data.get("style_ref_images", []) if str(x)],
            synopsis=str(data.get("synopsis") or ""),
            characters=chars,
            backgrounds=bgs,
            panels=panels,
            timeline=timeline,
            last_saved_at=str(data.get("last_saved_at") or ""),
            exported=bool(data.get("exported", False)),
            section_count=max(4, min(6, int(data.get("section_count", 4) or 4))),
            output_color_mode=str(data.get("output_color_mode") or "color"),
            output_stage=str(data.get("output_stage") or "auto"),
            series_dir=str(data.get("series_dir") or ""),
            episode_number=max(1, int(data.get("episode_number", 1) or 1)),
            ip_adapter_enabled=bool(data.get("ip_adapter_enabled", True)),
            ip_adapter_scale=float(data.get("ip_adapter_scale", 0.60) or 0.60),
        )

    def save(self, path: Path | str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: Path | str) -> "WebtoonProject":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(raw)
