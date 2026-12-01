"""장편 웹툰(1화~120화+) 시리즈 바이블(마스터 설정집) 및 회차 통합 관리 모듈."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Sequence

from apps.webtoon_studio.models import (
    BackgroundSheet,
    CharacterSheet,
    WebtoonProject,
)
from apps.webtoon_studio.stylizer import export_webtoon_pdf

SERIES_ROOT_DIR = Path(__file__).resolve().parent / "series"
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
