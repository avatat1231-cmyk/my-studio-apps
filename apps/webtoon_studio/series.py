"""장편 웹툰(1화~120화+) 시리즈 바이블(마스터 설정집) 및 회차 통합 관리 모듈."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
import sys
from typing import Sequence

from apps.webtoon_studio.ai_engine import (
    clean_novel_text,
    detect_story_era,
    extract_characters_from_korean_novel,
    plan_webtoon_project,
)
from apps.webtoon_studio.models import (
    BackgroundSheet,
    CharacterSheet,
    WebtoonProject,
)
from apps.webtoon_studio.stylizer import export_webtoon_pdf

_SERIES_BASE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
SERIES_ROOT_DIR = _SERIES_BASE / "series"
BIBLE_FILENAME = "series_bible.json"


def _slugify(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9가-힣_-]+", "_", name.strip()).strip("_")
    return cleaned or "my_series"


@dataclass
class SeriesBible:
    """장편 시리즈 전체 회차(1~120화+)가 공유하는 마스터 설정집."""

    series_title: str = "새 웹툰 시리즈"
    art_style: str = "korean_webtoon"
    aspect_preset: str = "webtoon_vertical"
    era_setting: str = "auto"
    section_count: int = 4
    output_color_mode: str = "color"
    directing_notes: str = ""
    style_ref_images: list[str] = field(default_factory=list)
    characters: list[CharacterSheet] = field(default_factory=list)
    backgrounds: list[BackgroundSheet] = field(default_factory=list)
    ip_adapter_enabled: bool = True
    ip_adapter_scale: float = 0.60
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "SeriesBible":
        chars = [CharacterSheet(**c) for c in data.get("characters", []) if isinstance(c, dict)]
        bgs = [BackgroundSheet(**b) for b in data.get("backgrounds", []) if isinstance(b, dict)]
        return cls(
            series_title=str(data.get("series_title") or "새 웹툰 시리즈"),
            art_style=str(data.get("art_style") or "korean_webtoon"),
            aspect_preset=str(data.get("aspect_preset") or "webtoon_vertical"),
            era_setting=str(data.get("era_setting") or "auto"),
            section_count=max(4, min(6, int(data.get("section_count", 4) or 4))),
            output_color_mode=str(data.get("output_color_mode") or "color"),
            directing_notes=str(data.get("directing_notes") or ""),
            style_ref_images=[str(x) for x in data.get("style_ref_images", []) if str(x)],
            characters=chars,
            backgrounds=bgs,
            ip_adapter_enabled=bool(data.get("ip_adapter_enabled", True)),
            ip_adapter_scale=float(data.get("ip_adapter_scale", 0.60) or 0.60),
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
        )

    def save(self, series_dir: Path | str) -> Path:
        sdir = Path(series_dir)
        sdir.mkdir(parents=True, exist_ok=True)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not self.created_at:
            self.created_at = now
        self.updated_at = now
        target = sdir / BIBLE_FILENAME
        target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, series_dir: Path | str) -> "SeriesBible":
        target = Path(series_dir) / BIBLE_FILENAME
        raw = json.loads(target.read_text(encoding="utf-8"))
        return cls.from_dict(raw)


def create_series_from_project(
    series_title: str,
    base_project: WebtoonProject | None = None,
    *,
    root_dir: Path | None = None,
) -> tuple[SeriesBible, Path, WebtoonProject, Path]:
    """새 시리즈 폴더와 마스터 설정집(series_bible.json), 그리고 제1화 프로젝트를 생성합니다."""
    root = root_dir or SERIES_ROOT_DIR
    sdir = root / _slugify(series_title)
    sdir.mkdir(parents=True, exist_ok=True)

    proj = copy.deepcopy(base_project) if base_project is not None else WebtoonProject(title=f"{series_title} 제1화")
    proj.series_dir = str(sdir)
    proj.episode_number = max(1, int(proj.episode_number or 1))
    if not proj.title or proj.title == "새 웹툰 프로젝트":
        proj.title = f"{series_title} 제{proj.episode_number:03d}화"

    bible = SeriesBible(
        series_title=series_title.strip() or "새 웹툰 시리즈",
        art_style=proj.art_style,
        aspect_preset=proj.aspect_preset,
        era_setting=proj.era_setting,
        section_count=proj.section_count,
        output_color_mode=proj.output_color_mode,
        directing_notes=proj.directing_notes,
        style_ref_images=list(proj.style_ref_images),
        characters=copy.deepcopy(proj.characters),
        backgrounds=copy.deepcopy(proj.backgrounds),
        ip_adapter_enabled=proj.ip_adapter_enabled,
        ip_adapter_scale=proj.ip_adapter_scale,
    )
    bible.save(sdir)

    ep_path = sdir / f"ep_{proj.episode_number:03d}.wtproj.json"
    proj.save(ep_path)
    return bible, sdir, proj, ep_path


def list_all_series(*, root_dir: Path | None = None) -> list[tuple[SeriesBible, Path]]:
    """저장된 모든 시리즈 목록을 반환합니다."""
    root = root_dir or SERIES_ROOT_DIR
    if not root.exists():
        return []
    found: list[tuple[SeriesBible, Path]] = []
    for sub in sorted(root.iterdir()):
        if sub.is_dir() and (sub / BIBLE_FILENAME).exists():
            try:
                found.append((SeriesBible.load(sub), sub))
            except Exception:
                continue
    return found


def list_series_episodes(series_dir: Path | str) -> list[dict]:
    """시리즈 폴더 안의 모든 회차(ep_001 ~ ep_120+)와 실시간 진행률을 반환합니다."""
    sdir = Path(series_dir)
    if not sdir.exists():
        return []
    episodes: list[dict] = []
    for ep_file in sorted(sdir.glob("ep_*.wtproj.json")):
        try:
            proj = WebtoonProject.load(ep_file)
            total = len(proj.panels)
            done_color = sum(1 for p in proj.panels if p.color_path and Path(p.color_path).exists())
            episodes.append(
                {
                    "episode_number": proj.episode_number,
                    "title": proj.title,
                    "path": ep_file,
                    "total_panels": total,
                    "done_color": done_color,
                    "exported": proj.exported,
                    "last_saved_at": proj.last_saved_at,
                }
            )
        except Exception:
            continue
    episodes.sort(key=lambda x: x["episode_number"])
    return episodes


def create_next_episode(series_dir: Path | str) -> tuple[WebtoonProject, Path]:
    """시리즈 마스터의 캐릭터·배경·화풍·무드보드·얼굴 고정 설정을 100% 상속한 다음 화를 생성합니다."""
    sdir = Path(series_dir)
    bible = SeriesBible.load(sdir)
    existing = list_series_episodes(sdir)
    next_no = (max(e["episode_number"] for e in existing) + 1) if existing else 1

    proj = WebtoonProject(
        title=f"{bible.series_title} 제{next_no:03d}화",
        input_mode="novel",
        art_style=bible.art_style,
        aspect_preset=bible.aspect_preset,
        era_setting=bible.era_setting,
        section_count=bible.section_count,
        output_color_mode=bible.output_color_mode,
        directing_notes=bible.directing_notes,
        style_ref_images=list(bible.style_ref_images),
        characters=copy.deepcopy(bible.characters),
        backgrounds=copy.deepcopy(bible.backgrounds),
        series_dir=str(sdir),
        episode_number=next_no,
        ip_adapter_enabled=bible.ip_adapter_enabled,
        ip_adapter_scale=bible.ip_adapter_scale,
    )
    ep_path = sdir / f"ep_{next_no:03d}.wtproj.json"
    proj.save(ep_path)
    return proj, ep_path


def sync_project_to_bible(project: WebtoonProject, series_dir: Path | str | None = None) -> SeriesBible:
    """현재 회차에서 새로 추가·수정한 캐릭터/배경 시트와 화풍을 시리즈 마스터에 병합 저장합니다."""
    sdir = Path(series_dir or project.series_dir)
    bible = SeriesBible.load(sdir)
    bible.art_style = project.art_style
    bible.aspect_preset = project.aspect_preset
    bible.era_setting = project.era_setting
    bible.section_count = project.section_count
    bible.output_color_mode = project.output_color_mode
    bible.directing_notes = project.directing_notes
    bible.style_ref_images = list(project.style_ref_images)
    bible.ip_adapter_enabled = project.ip_adapter_enabled
    bible.ip_adapter_scale = project.ip_adapter_scale

    # 이름 기준 캐릭터 병합 (새 캐릭터 추가, 기존 캐릭터 시트/외형 업데이트)
    char_map = {c.name: c for c in bible.characters}
    for c in project.characters:
        if c.name in char_map:
            dst = char_map[c.name]
            if c.gender:
                dst.gender = c.gender
            if c.appearance:
                dst.appearance = c.appearance
            if c.image_path and Path(c.image_path).exists():
                dst.image_path = c.image_path
        else:
            bible.characters.append(copy.deepcopy(c))
            char_map[c.name] = bible.characters[-1]

    bg_map = {b.name: b for b in bible.backgrounds}
    for b in project.backgrounds:
        if b.name in bg_map:
            dst = bg_map[b.name]
            if b.mood:
                dst.mood = b.mood
            if b.description:
                dst.description = b.description
            if b.image_path and Path(b.image_path).exists():
                dst.image_path = b.image_path
        else:
            bible.backgrounds.append(copy.deepcopy(b))
            bg_map[b.name] = bible.backgrounds[-1]

    bible.save(sdir)
    return bible


def sync_bible_to_project(project: WebtoonProject, series_dir: Path | str | None = None) -> WebtoonProject:
    """시리즈 마스터의 최신 캐릭터/배경 시트와 스타일을 현재 회차에 동기화합니다 (컷 데이터 유지)."""
    sdir = Path(series_dir or project.series_dir)
    bible = SeriesBible.load(sdir)
    project.art_style = bible.art_style
    project.aspect_preset = bible.aspect_preset
    project.era_setting = bible.era_setting
    project.directing_notes = bible.directing_notes
    project.style_ref_images = list(bible.style_ref_images)
    project.ip_adapter_enabled = bible.ip_adapter_enabled
    project.ip_adapter_scale = bible.ip_adapter_scale

    char_map = {c.name: c for c in project.characters}
    for mc in bible.characters:
        if mc.name in char_map:
            dst = char_map[mc.name]
            if mc.image_path and Path(mc.image_path).exists():
                dst.image_path = mc.image_path
            if mc.gender and not dst.gender:
                dst.gender = mc.gender
            if mc.appearance:
                dst.appearance = mc.appearance
        else:
            project.characters.append(copy.deepcopy(mc))
    return project


def export_series_omnibus_pdf(
    episode_paths: Sequence[Path | str],
    output_pdf: Path | str,
    *,
    title: str = "웹툰 단행본",
    manga_80s_layout: bool = False,
    color_mode: str = "color",
) -> Path:
    """여러 회차(.wtproj.json)의 컷들을 순서대로 묶어 단행본 합본 PDF 1권으로 내보냅니다."""
    all_panels = []
    target_size = (720, 1280)
    for ep_p in episode_paths:
        p = Path(ep_p)
        if not p.exists():
            continue
        proj = WebtoonProject.load(p)
        target_size = proj.target_size()
        all_panels.extend(proj.panels)
    if not all_panels:
        raise ValueError("합본할 회차에 컷이 없습니다.")
    return export_webtoon_pdf(
        all_panels,
        output_pdf,
        target_size=target_size,
        manga_80s_layout=manga_80s_layout,
        title=title,
        color_mode=color_mode,
    )


def export_series_episodes_pdfs(
    episode_paths: Sequence[Path | str],
    output_dir: Path | str,
    *,
    series_title: str = "",
    manga_80s_layout: bool | None = None,
    stage_override: str = "auto",
    color_mode: str = "color",
) -> list[Path]:
    """시리즈의 각 회차(.wtproj.json)를 화 단위로 분리해 개별 PDF 파일(제001화.pdf, 제002화.pdf, ...)로 일괄 저장합니다."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved_pdfs: list[Path] = []
    prefix = _slugify(series_title) if series_title.strip() else ""

    for ep_p in episode_paths:
        p = Path(ep_p)
        if not p.exists():
            continue
        proj = WebtoonProject.load(p)
        if not proj.panels:
            continue
        ep_no = max(1, int(proj.episode_number or 1))
        name_base = f"{prefix}_제{ep_no:03d}화" if prefix else _slugify(proj.title or f"제{ep_no:03d}화")
        pdf_path = out_dir / f"{name_base}.pdf"
        use_80s = (proj.aspect_preset == "manga_print_80s") if manga_80s_layout is None else manga_80s_layout
        saved = export_webtoon_pdf(
            proj.panels,
            pdf_path,
            target_size=proj.target_size(),
            manga_80s_layout=use_80s,
            title=proj.title or f"{series_title} 제{ep_no:03d}화".strip(),
            stage_override=stage_override,
            color_mode=color_mode or proj.output_color_mode,
        )
        saved_pdfs.append(saved)

    if not saved_pdfs:
        raise ValueError("내보낼 컷이 있는 회차가 없습니다.")
    return saved_pdfs


_CHAPTER_HEAD_RE = re.compile(
    r"^\s*(?:제\s*\d+\s*[회화장편절부]|Chapter\s+\d+|CHAPTER\s+\d+|제\s*[일이삼사오육칠팔구십]+\s*[회화장편])(?:\s*[:.\-·]?\s*.*)?$",
    re.MULTILINE,
)


def _split_chunk_by_length(text: str, chars_per_episode: int, min_episode_chars: int) -> list[str]:
    """문장·대화("...") 완결 경계를 엄격히 지키며 긴 원고를 chars_per_episode 내외의 회차들로 분할합니다."""
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text.strip()) if p.strip()]
    if len(paragraphs) <= 2:
        # 문단 구분이 적은 원고는 따옴표 대사를 보존하며 완결된 문장(.!?。”") 단위로만 분리
        raw_sents = [
            s.strip()
            for s in re.split(r'(?<=[.!?。]["”’]?)\s+', text.strip())
            if s.strip()
        ]
        # 열린 따옴표(“)가 닫히기 전에 쪼개진 문장은 하나로 합쳐 대사 중간 절단 방지
        merged_sents: list[str] = []
        for s in raw_sents:
            if merged_sents and (merged_sents[-1].count("“") > merged_sents[-1].count("”") or merged_sents[-1].count('"') % 2 == 1):
                merged_sents[-1] = merged_sents[-1] + " " + s
            else:
                merged_sents.append(s)
        paragraphs = merged_sents
    if not paragraphs:
        return [text.strip()] if text.strip() else []

    episodes: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for para in paragraphs:
        if buf and buf_len + len(para) > chars_per_episode and buf_len >= min_episode_chars:
            episodes.append("\n\n".join(buf))
            buf = [para]
            buf_len = len(para)
        else:
            buf.append(para)
            buf_len += len(para) + 2
    if buf:
        last_chunk = "\n\n".join(buf)
        if episodes and len(last_chunk) < min_episode_chars:
            episodes[-1] = episodes[-1] + "\n\n" + last_chunk
        else:
            episodes.append(last_chunk)
    return episodes


def split_novel_text_into_episodes(
    full_text: str,
    *,
    chars_per_episode: int = 4500,
    min_episode_chars: int = 1200,
    max_panels_per_episode: int = 40,
) -> list[dict]:
    """장편 소설 원고(PDF/HWP/MD/TXT)를 자동으로 회차(제1화, 제2화, ...)와 권장 컷 수로 분할합니다."""
    cleaned = clean_novel_text(full_text)
    if not cleaned:
        return []

    target_chars = max(800, int(chars_per_episode))
    min_chars = max(300, min(int(min_episode_chars), target_chars // 2))
    max_panels = max(6, min(60, int(max_panels_per_episode)))

    matches = list(_CHAPTER_HEAD_RE.finditer(cleaned))
    raw_sections: list[tuple[str, str]] = []

    if len(matches) >= 2:
        # 명시적 장/회 제목이 있는 경우 우선 활용하되, 너무 긴 장은 내부에서 추가 분할
        if matches[0].start() > min_chars:
            raw_sections.append(("서장", cleaned[: matches[0].start()].strip()))
        for idx, m in enumerate(matches):
            head = m.group(0).strip()
            end_pos = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned)
            body = cleaned[m.end() : end_pos].strip()
            if not body:
                continue
            if len(body) > int(target_chars * 1.6):
                sub_parts = _split_chunk_by_length(body, target_chars, min_chars)
                for sp_i, sp_txt in enumerate(sub_parts, start=1):
                    raw_sections.append((f"{head} ({sp_i})", sp_txt))
            else:
                raw_sections.append((head, body))
    else:
        chunks = _split_chunk_by_length(cleaned, target_chars, min_chars)
        for idx, ch in enumerate(chunks, start=1):
            first_line = ch.splitlines()[0].strip()
            preview = (first_line[:24] + "...") if len(first_line) > 24 else first_line
            raw_sections.append((preview, ch))

    episodes: list[dict] = []
    for idx, (sec_title, ep_text) in enumerate(raw_sections, start=1):
        char_cnt = len(ep_text)
        rec_panels = max(6, min(max_panels, int(round(char_cnt / 110.0))))
        episodes.append(
            {
                "episode_number": idx,
                "subtitle": sec_title,
                "text": ep_text,
                "char_count": char_cnt,
                "recommended_panels": rec_panels,
            }
        )
    return episodes


def create_series_from_long_novel(
    series_title: str,
    full_text: str,
    *,
    art_style: str = "korean_webtoon",
    aspect_preset: str = "webtoon_vertical",
    era_setting: str = "auto",
    chars_per_episode: int = 4500,
    max_panels_per_episode: int = 40,
    section_count: int = 4,
    output_color_mode: str = "color",
    directing_notes: str = "",
    root_dir: Path | None = None,
) -> tuple[SeriesBible, Path, list[Path], dict]:
    """장편 소설 전체를 자동 분석(시대 감지 + 등장인물 추출 + 회차 분할)해 시리즈와 모든 회차(.wtproj.json)를 일괄 생성합니다."""
    cleaned = clean_novel_text(full_text)
    if not cleaned:
        raise ValueError("분할할 소설 원고가 비어 있습니다.")

    era_info = detect_story_era(cleaned, override=era_setting)
    episodes = split_novel_text_into_episodes(
        cleaned,
        chars_per_episode=chars_per_episode,
        max_panels_per_episode=max_panels_per_episode,
    )
    if not episodes:
        raise ValueError("회차로 분할할 수 있는 본문을 찾지 못했습니다.")

    # 고전 사극인데 기본 현대 화풍이면 수묵 담채/문학 감성 화풍 안내 가능 (사용자 선택 존중하되 마스터에 시대 저장)
    master_chars = extract_characters_from_korean_novel(cleaned, era_setting=era_info["key"])
    master_bgs = [
        BackgroundSheet(
            name=f"주요 배경 ({era_info['label_ko']})",
            mood=f"{era_info['label_ko']} 대표 분위기",
            description=era_info["default_bg_tags"],
        )
    ]

    root = root_dir or SERIES_ROOT_DIR
    sdir = root / _slugify(series_title)
    sdir.mkdir(parents=True, exist_ok=True)

    bible = SeriesBible(
        series_title=series_title.strip() or "새 장편 웹툰 시리즈",
        art_style=art_style,
        aspect_preset=aspect_preset,
        era_setting=era_info["key"],
        section_count=max(4, min(6, int(section_count))),
        output_color_mode=output_color_mode,
        directing_notes=directing_notes.strip(),
        characters=copy.deepcopy(master_chars),
        backgrounds=copy.deepcopy(master_bgs),
    )
    bible.save(sdir)

    ep_paths: list[Path] = []
    for ep in episodes:
        ep_no = ep["episode_number"]
        proj = plan_webtoon_project(
            ep["text"],
            input_mode="novel",
            art_style=art_style,
            aspect_preset=aspect_preset,
            panel_count=ep["recommended_panels"],
            engine_mode="local_fast",  # 일괄 분할 시 즉시 오프라인 초기 콘티 생성 (개별 화 열어서 Gemini 정밀 기획 가능)
            directing_notes=directing_notes,
            era_setting=era_info["key"],
        )
        proj.title = f"{bible.series_title} 제{ep_no:03d}화"
        proj.series_dir = str(sdir)
        proj.episode_number = ep_no
        proj.section_count = bible.section_count
        proj.output_color_mode = bible.output_color_mode
        proj.era_setting = era_info["key"]
        # 시리즈 마스터 캐릭터/배경 시트 상속
        proj.characters = copy.deepcopy(master_chars)
        proj.backgrounds = copy.deepcopy(master_bgs)
        ep_path = sdir / f"ep_{ep_no:03d}.wtproj.json"
        proj.save(ep_path)
        ep_paths.append(ep_path)

    summary = {
        "era_key": era_info["key"],
        "era_label": era_info["label_ko"],
        "total_chars": len(cleaned),
        "episode_count": len(ep_paths),
        "total_panels": sum(ep["recommended_panels"] for ep in episodes),
        "character_names": [c.name for c in master_chars],
    }
    return bible, sdir, ep_paths, summary
