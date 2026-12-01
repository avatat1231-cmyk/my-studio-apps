"""하이브리드 AI 엔진: Gemini API + 로컬 RTX 5060 Ti(Diffusers) + 오프라인 고속 웹툰 스타일러."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable, Sequence

import requests
from PIL import Image

from apps.webtoon_studio.doc_reader import strip_novel_metadata_header
from apps.webtoon_studio.models import (
    BackgroundSheet,
    CharacterSheet,
    PanelItem,
    SfxItem,
    SpeechBubble,
    StageName,
    WebtoonProject,
)
from apps.webtoon_studio.stylizer import (
    apply_moodboard_color_transfer,
    make_clean_lineart,
    make_conti_layout,
    make_rough_sketch,
    make_webtoon_color,
    render_storyboard_card,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
APPLIO_PYTHON = PROJECT_ROOT / "tools" / "applio" / ".venv" / "Scripts" / "python.exe"
LOCAL_SD_WORKER = Path(__file__).resolve().parent / "local_sd_worker.py"
SETTINGS_PATH = Path(__file__).resolve().parent / "settings.json"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

STYLE_PROMPT_MAP: dict[str, str] = {
    "korean_webtoon": "Korean Naver Webtoon digital illustration style, crisp clean ink lineart, cel shading, vibrant studio lighting, expressive anime-manhwa faces",
    "literature_watercolor": "Warm Korean literary textbook watercolor illustration, gentle ink outlines, soft atmospheric light, emotional storytelling art",
    "action_fantasy": "Dynamic Korean action fantasy manhwa art, bold ink lines, dramatic chiaroscuro lighting, cinematic perspective",
    "traditional_ink": "Traditional Korean ink wash painting (Sumukhwa) webtoon style, delicate brush strokes, muted hanji paper tones with subtle color wash",
    "clean_daily": "Clean modern Korean slice-of-life webtoon style, soft pastel palette, minimalist crisp outlines, friendly character design",
}

STAGE_PROMPT_MAP: dict[StageName, str] = {
    "conti": "Rough webtoon storyboard (Conti) thumbnail sketch in light blue pencil lines on white paper, clear composition and camera framing, minimal detail, no speech bubbles or text",
    "sketch": "Detailed graphite pencil rough sketch (Underdrawing) on warm sketch paper, refined character poses and expressions, construction lines visible, monochrome pencil drawing, no speech bubbles or text",
    "lineart": "Clean black and white inked webtoon lineart (Inking) on pure white background, crisp variable-width pen strokes, zero shading, zero color, no speech bubbles or text",
    "color": "Finished full-color webtoon panel with rich cel-shading, atmospheric lighting, clean ink lines, cinematic mood, no speech bubbles or text",
}


def load_studio_settings() -> dict:
    defaults = {
        "gemini_api_key": os.environ.get("GEMINI_API_KEY", ""),
        "engine_mode": "hybrid",  # hybrid | gemini_plan_rtx_draw | gemini | local_rtx | local_fast
        "gemini_text_model": "gemini-3.5-flash",
        "gemini_image_model": "gemini-3.1-flash-image",
        "local_sd_model": "cagliostrolab/animagine-xl-3.1",
    }
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                defaults.update({k: v for k, v in saved.items() if v is not None})
        except (OSError, ValueError):
            pass
    # 구버전 gemini-2.5-flash가 저장되어 있으면 최신 gemini-3.5-flash로 자동 승격
    if defaults.get("gemini_text_model") in ("gemini-2.5-flash", "gemini-3.8-flash"):
        defaults["gemini_text_model"] = "gemini-3.5-flash"
    return defaults


def save_studio_settings(settings: dict) -> None:
    try:
        SETTINGS_PATH.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def check_local_rtx_diffusers_status() -> dict:
    """RTX 5060 Ti 격리 가상환경(tools/applio/.venv)에 diffusers + CUDA가 준비되어 있는지 점검합니다."""
    if not APPLIO_PYTHON.exists():
        return {"ready": False, "cuda": False, "detail": "로컬 CUDA 환경(tools/applio/.venv)을 찾을 수 없습니다."}
    code = (
        "import json, torch\n"
        "has_diff = False\n"
        "try:\n"
        "    import diffusers\n"
        "    has_diff = True\n"
        "except Exception:\n"
        "    pass\n"
        "gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else ''\n"
        "print(json.dumps({'cuda': torch.cuda.is_available(), 'gpu': gpu, 'diffusers': has_diff}))"
    )
    try:
        proc = subprocess.run(
            [str(APPLIO_PYTHON), "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            info = json.loads(proc.stdout.strip().splitlines()[-1])
            ready = bool(info.get("cuda") and info.get("diffusers"))
            if ready:
                detail = f"로컬 GPU AI 준비 완료 ({info['gpu']} · diffusers)"
            elif info.get("cuda"):
                detail = f"GPU 감지됨 ({info['gpu']}) · 로컬 생성용 diffusers 설치 필요"
            else:
                detail = "CUDA GPU를 사용할 수 없습니다."
            return {"ready": ready, "cuda": bool(info.get("cuda")), "gpu": info.get("gpu", ""), "detail": detail}
    except Exception as exc:
        return {"ready": False, "cuda": False, "detail": f"로컬 환경 점검 오류: {exc}"}
    return {"ready": False, "cuda": False, "detail": "로컬 환경 점검 실패"}


# ----------------------------------------------------------------------
# 1. 스토리 · 캐릭터 · 배경 · 콘티 자동 기획 (Gemini + 오프라인 한국어 파서)
# ----------------------------------------------------------------------
def extract_characters_from_korean_novel(text: str) -> list[CharacterSheet]:
    """한국어 소설 원고에서 등장인물 이름·직함·성별·역할을 자동으로 분석해 CharacterSheet 목록을 생성합니다."""
    cleaned = strip_novel_metadata_header(text)
    if not cleaned:
        return [CharacterSheet(name="주인공", role="주인공")]

    candidates: dict[str, dict] = {}

    def _register(name: str, role: str, gender: str = "", hint: str = "") -> None:
        key = name.strip()
        if not key or len(key) < 2 or len(key) > 10:
            return
        if key in ("그러나", "그리고", "하지만", "오늘", "아침", "사람", "세상", "현실", "서울", "미국"):
            return
        if key not in candidates:
            candidates[key] = {"name": key, "role": role, "gender": gender, "hints": [], "count": 0}
        candidates[key]["count"] += 1
        if role and candidates[key]["role"] == "등장인물":
            candidates[key]["role"] = role
        if gender and not candidates[key]["gender"]:
            candidates[key]["gender"] = gender
        if hint and hint not in candidates[key]["hints"]:
            candidates[key]["hints"].append(hint)

    # 1) [이름 직함]: 형식 (메신저/대화 화자)
    for m in re.finditer(r"\[([가-힣]{2,4})(?:\s+(대리|과장|팀장|부장|대표|선생|교수|박사|형사|감독))?\]", cleaned):
        nm, title = m.group(1), m.group(2) or "조연"
        g = "male" if title in ("과장", "팀장", "부장", "대표", "형사", "감독") else ""
        _register(nm, title, g, f"{title} 역할")

    # 2) 이름 + 직함/호칭 (예: 강민수 대리, 최동훈 과장, 김연수 작가, 박태원 씨)
    for m in re.finditer(
        r"([가-힣]{2,4})\s+(대리|과장|팀장|부장|사장|대표|선생|선생님|교수|작가|감독|씨|양|군|노인)",
        cleaned,
    ):
        nm, title = m.group(1), m.group(2)
        g = "female" if title in ("양",) else ("male" if title in ("군", "과장", "팀장", "부장", "노인") else "")
        _register(nm, title, g, f"{title} 직함")

    # 3) "내 이름은 OOO" / "너의 이름은 OOO" 패턴 (주인공 확정)
    for m in re.finditer(r"(?:내|너의)\s*이름은\s*([가-힣]{2,4})", cleaned):
        _register(m.group(1), "주인공", "", "주인공 본인")

    # 4) AI/존재 키워드 (오라클 등)
    if "오라클" in cleaned:
        _register("오라클", "초지능 AI", "", "glowing crimson digital AI hologram presence")

    # 등장 빈도순 정렬 (최대 5명)
    ordered = sorted(
        candidates.values(),
        key=lambda x: (1 if x["role"] == "주인공" else 0, x["count"]),
        reverse=True,
    )[:5]

    male_score = sum(cleaned.count(k) for k in ("넥타이", "와이셔츠", "대리", "과장", "아버지", "남자", "그가"))
    female_score = sum(cleaned.count(k) for k in ("그녀", "소녀", "치마", "드레스", "언니", "여자"))
    default_gender = "male" if male_score >= female_score and male_score > 0 else ("female" if female_score > male_score else "")

    sheets: list[CharacterSheet] = []
    for idx, c in enumerate(ordered):
        g = c["gender"] or (default_gender if idx == 0 else "")
        role = "주인공" if idx == 0 and c["role"] != "초지능 AI" else c["role"]
        if role == "초지능 AI":
            app = "abstract glowing red digital terminal AI interface, futuristic neon data aura"
        elif g == "male":
            app = "30yo Korean man, short neat black hair, white dress shirt, dark suit or necktie"
        elif g == "female":
            app = "young Korean woman, expressive eyes, neat modern outfit"
        else:
            app = "Korean character, neat contemporary outfit, expressive face"
        sheets.append(
            CharacterSheet(
                name=c["name"],
                role=role,
                gender=g,
                appearance=app,
                personality=", ".join(c["hints"][:2]) or "원고 기반 자동 분석 인물",
            )
        )

    if not sheets:
        sheets.append(
            CharacterSheet(
                name="주인공",
                role="주인공",
                gender=default_gender,
                appearance=(
                    "30yo Korean office worker man, short black hair, white dress shirt, dark necktie"
                    if default_gender == "male"
                    else "Korean protagonist, neat modern outfit"
                ),
                personality="원고 기반 자동 분석",
            )
        )
    return sheets


def _offline_plan_story(
    source_text: str,
    input_mode: str,
    art_style: str,
    aspect_preset: str,
    panel_count: int,
) -> WebtoonProject:
    """API 키 없이도 한국어 소설/콘셉트를 분석해 구조화된 캐릭터·배경·컷 콘티를 생성합니다."""
    cleaned = strip_novel_metadata_header(source_text) if input_mode == "novel" else source_text.strip()
    if not cleaned:
        cleaned = "비 내리는 저녁, 주인공이 오래된 서점 앞에서 낡은 편지를 발견하며 이야기가 시작된다."

    # 주인공 성별 자동 추정 (강민수/대리/넥타이/그가 vs 그녀/소녀/여주인공)
    male_score = sum(cleaned.count(k) for k in ("넥타이", "와이셔츠", "대리", "과장", "형", "아버지", "남자", "그가"))
    female_score = sum(cleaned.count(k) for k in ("그녀", "소녀", "치마", "드레스", "언니", "여자"))
    auto_gender = "male" if male_score >= female_score and male_score > 0 else ("female" if female_score > male_score else "")
    auto_app = (
        "30yo Korean office worker man, short black hair, tired sharp eyes, white dress shirt, dark necktie"
        if auto_gender == "male"
        else ("young Korean woman, expressive eyes, neat modern outfit" if auto_gender == "female" else "Korean protagonist, neat modern outfit")
    )

    # 문단 또는 문장 단위로 분할 (구분선 --- 제외)
    raw_chunks = [
        c.strip()
        for c in re.split(r"\n+|(?<=[.!?])\s+", cleaned)
        if c.strip() and not re.fullmatch(r"[-*_]{3,}", c.strip())
    ]
    if not raw_chunks:
        raw_chunks = [cleaned]

    target_n = max(1, min(60, int(panel_count)))
    grouped: list[str] = []
    if len(raw_chunks) <= target_n:
        grouped = list(raw_chunks)
        while len(grouped) < target_n and input_mode == "concept":
            stage_hints = ["도입 — 인물과 배경 등장", "전개 — 사건의 발단", "위기 — 갈등 고조", "절정 — 결정적 장면", "결말 — 여운과 마무리"]
            grouped.append(f"{cleaned} ({stage_hints[len(grouped) % len(stage_hints)]})")
    else:
        step = len(raw_chunks) / target_n
        for i in range(target_n):
            lo = int(round(i * step))
            hi = int(round((i + 1) * step))
            grouped.append(" ".join(raw_chunks[lo:max(lo + 1, hi)]))

    # 대사("...") 자동 추출
    quote_re = re.compile(r'["“]([^"”]+)["”]')
    cameras = ["와이드 샷 (배경 강조)", "미디엄 샷 (인물 대화)", "클로즈업 (표정 강조)", "로우 앵글 (긴장감)", "오버 더 숄더"]
    default_sfx = ["스르륵", "두근...", "화악", "철컥", "휘이잉", "탁!"]

    panels: list[PanelItem] = []
    for idx, chunk in enumerate(grouped, start=1):
        quotes = quote_re.findall(chunk)
        narration_only = quote_re.sub("", chunk).strip()
        bubbles: list[SpeechBubble] = []
        if quotes:
            for q_idx, q in enumerate(quotes[:2]):
                bubbles.append(
                    SpeechBubble(
                        speaker="주인공" if q_idx == 0 else "상대역",
                        text=q.strip(),
                        style="shout" if ("!" in q or "！" in q) else "normal",
                        x_pct=0.35 if q_idx == 0 else 0.65,
                        y_pct=0.16 if q_idx == 0 else 0.34,
                        font_size=26,
                    )
                )
        elif narration_only:
            bubbles.append(
                SpeechBubble(
                    speaker="내레이션",
                    text=narration_only[:75] + ("..." if len(narration_only) > 75 else ""),
                    style="narration",
                    x_pct=0.50,
                    y_pct=0.14,
                    font_size=24,
                )
            )

        sfx_list = [SfxItem(text=default_sfx[(idx - 1) % len(default_sfx)], x_pct=0.80, y_pct=0.82)] if idx in (2, 4) else []
        panels.append(
            PanelItem(
                index=idx,
                title=f"장면 {idx}",
                scene_desc=chunk,
                camera_angle=cameras[(idx - 1) % len(cameras)],
                visual_prompt=f"{STYLE_PROMPT_MAP.get(art_style, '')}, scene: {chunk[:180]}",
                bubbles=bubbles,
                sfx_items=sfx_list,
            )
        )

    title = (raw_chunks[0][:22] + "...") if len(raw_chunks[0]) > 22 else raw_chunks[0]
    return WebtoonProject(
        title=title or "새 웹툰 프로젝트",
        input_mode=input_mode,
        source_text=cleaned,
        art_style=art_style,
        aspect_preset=aspect_preset,
        synopsis=cleaned[:260],
        characters=extract_characters_from_korean_novel(cleaned),
        backgrounds=[
            BackgroundSheet(
                name="주요 배경",
                mood="서정적이고 몰입감 있는 조명",
                description=cleaned[:140],
            )
        ],
        panels=panels,
    )


def _resolve_gemini_text_models(api_key: str, preferred: str = "gemini-3.5-flash") -> list[str]:
    """요청 모델이 404/503일 때 사용 가능한 최신 Gemini Flash 텍스트 모델 목록을 자동 탐색합니다."""
    cands = [preferred, "gemini-3.5-flash", "gemini-3.8-flash", "gemini-flash-latest", "gemini-3.5-flash-lite"]
    try:
        resp = requests.get(
            f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key.strip()}",
            timeout=15,
        )
        if resp.status_code == 200:
            discovered: list[str] = []
            for m in resp.json().get("models", []):
                methods = m.get("supportedGenerationMethods") or []
                name = str(m.get("name") or "").replace("models/", "")
                if "generateContent" in methods and "flash" in name and "image" not in name and "tts" not in name:
                    discovered.append(name)
            # 최신 버전 우선 정렬
            for d in sorted(discovered, reverse=True):
                if d not in cands:
                    cands.append(d)
    except Exception:
        pass
    seen: list[str] = []
    for c in cands:
        if c and c not in seen:
            seen.append(c)
    return seen


def plan_story_with_gemini(
    source_text: str,
    *,
    input_mode: str,
    art_style: str,
    aspect_preset: str,
    panel_count: int,
    api_key: str,
    directing_notes: str = "",
    model: str = "gemini-3.5-flash",
) -> WebtoonProject:
    """Gemini Flash로 소설/콘셉트를 분석해 스토리·캐릭터·배경·컷 콘티 JSON을 생성합니다."""
    if not api_key.strip():
        raise ValueError("Gemini API 키가 입력되어 있지 않습니다.")

    mode_desc = (
        "소설 원문을 충실하게 웹툰 각색"
        if input_mode == "novel"
        else "제시된 콘셉트를 바탕으로 기승전결이 살아있는 창작 웹툰 스토리 구상"
    )
    dir_block = f"\n연출 스타일 가이드: {directing_notes.strip()}" if directing_notes.strip() else ""
    prompt = f"""너는 한국 정상급 웹툰 프로듀서이자 콘티 작가다.
작업 목표: {mode_desc}
화풍: {art_style} ({STYLE_PROMPT_MAP.get(art_style, '')}){dir_block}
요청 컷 수: 정확히 {panel_count}컷
입력 내용:
\"\"\"
{source_text.strip()}
\"\"\"

중요 규칙:
1. 각 컷의 visual_prompt는 반드시 **영어로 구체적인 장면 묘사**를 써라 (주인공 성별 1boy/1girl, 나이, 머리·의상, 정확한 장소/소품, 행동, 표정, 조명).
2. 현대 배경 소설이라면 절대로 판타지 갑옷·칼·괴물·마법 같은 단어를 넣지 마라.
3. 각 컷의 대사(bubbles)는 원문의 실제 대사/내레이션을 충실히 살려 간결하게 넣어라.

아래 JSON 스키마로만 응답해라 (설명 문장이나 마크다운 코드블록 없이 순수 JSON):
{{
  "title": "작품 제목",
  "synopsis": "3~4문장 전체 줄거리 요약",
  "characters": [
    {{"name": "이름", "role": "주인공/조연", "gender": "male 또는 female", "appearance": "외형·머리·의상 상세 영어 묘사", "personality": "성격"}}
  ],
  "backgrounds": [
    {{"name": "배경 장소명", "mood": "분위기/조명", "description": "배경 상세 묘사"}}
  ],
  "panels": [
    {{
      "index": 1,
      "title": "컷 소제목",
      "scene_desc": "한국어 장면 연출 설명",
      "camera_angle": "와이드 샷 / 미디엄 샷 / 클로즈업 등",
      "visual_prompt": "English detailed visual prompt for Animagine XL / image generation (1boy/1girl, exact modern/historical setting, props, pose, expression, lighting, NO text/speech bubbles)",
      "effect_preset": "none | speed_lines | vignette | sunset_warm | night_dramatic | halftone",
      "bubbles": [
        {{"speaker": "화자", "text": "한국어 대사 또는 내레이션", "style": "normal | shout | thought | narration", "x_pct": 0.5, "y_pct": 0.16}}
      ],
      "sfx_items": [
        {{"text": "두근두근", "x_pct": 0.8, "y_pct": 0.8, "color": "#ef4444"}}
      ]
    }}
  ]
}}"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.65,
            "maxOutputTokens": 65536,
        },
    }
    import time

    resp = None
    last_err = ""
    for cand_model in _resolve_gemini_text_models(api_key, preferred=model):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:generateContent?key={api_key.strip()}"
        for attempt in range(2):
            resp = requests.post(url, json=payload, timeout=180)
            if resp.status_code == 200:
                break
            last_err = f"({cand_model} -> {resp.status_code}): {resp.text[:300]}"
            if resp.status_code in (429, 500, 503) and attempt == 0:
                time.sleep(2.0)
                continue
            break
        if resp is not None and resp.status_code == 200:
            break
        if resp is not None and resp.status_code not in (404, 429, 500, 503):
            break

    if resp is None or resp.status_code != 200:
        raise RuntimeError(f"Gemini 기획 API 오류 {last_err}")

    data = resp.json()
    text_out = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    text_out = re.sub(r"^```(?:json)?\s*|\s*```$", "", text_out, flags=re.MULTILINE).strip()
    parsed = json.loads(text_out)
    parsed["input_mode"] = input_mode
    parsed["source_text"] = source_text.strip()
    parsed["art_style"] = art_style
    parsed["aspect_preset"] = aspect_preset
    return WebtoonProject.from_dict(parsed)


def plan_webtoon_project(
    source_text: str,
    *,
    input_mode: str,
    art_style: str,
    aspect_preset: str,
    panel_count: int = 6,
    engine_mode: str = "hybrid",
    api_key: str = "",
    directing_notes: str = "",
    style_ref_images: Sequence[str] = (),
    status_cb: Callable[[str], None] | None = None,
) -> WebtoonProject:
    """엔진 설정에 따라 Gemini API 또는 오프라인 한국어 파서로 웹툰 전체 기획을 생성합니다."""
    if engine_mode in ("hybrid", "gemini", "gemini_plan_rtx_draw") and api_key.strip():
        if status_cb:
            status_cb("Gemini AI로 스토리·캐릭터·배경·컷 콘티를 기획하는 중...")
        clean_src = strip_novel_metadata_header(source_text) if input_mode == "novel" else source_text
        proj = plan_story_with_gemini(
            clean_src,
            input_mode=input_mode,
            art_style=art_style,
            aspect_preset=aspect_preset,
            panel_count=panel_count,
            api_key=api_key,
            directing_notes=directing_notes,
        )
    else:
        if status_cb:
            status_cb("로컬 한국어 스토리 파서로 컷 콘티와 대사를 구성하는 중...")
        proj = _offline_plan_story(source_text, input_mode, art_style, aspect_preset, panel_count)
    proj.directing_notes = directing_notes.strip()
    proj.style_ref_images = [str(x) for x in style_ref_images if str(x)]
    return proj


# ----------------------------------------------------------------------
# 2. 이미지 생성 (Gemini Image / 로컬 RTX 5060 Ti / 로컬 고속 스타일러)
# ----------------------------------------------------------------------
def _encode_image_b64(path: Path | str, max_side: int = 1024) -> tuple[str, str]:
    img = Image.open(path).convert("RGB")
    img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return "image/jpeg", base64.b64encode(buf.getvalue()).decode("ascii")


def _generate_image_gemini(
    prompt: str,
    output_path: Path,
    *,
    api_key: str,
    model: str = "gemini-2.5-flash-image",
    ref_image_paths: Sequence[Path | str] = (),
    target_size: tuple[int, int] = (720, 1280),
) -> Path:
    parts: list[dict] = []
    for rp in ref_image_paths:
        p = Path(rp)
        if p.exists():
            mime, b64 = _encode_image_b64(p)
            parts.append({"inlineData": {"mimeType": mime, "data": b64}})
    parts.append({"text": prompt})

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key.strip()}"
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
    }
    resp = requests.post(url, json=payload, timeout=150)
    if resp.status_code != 200:
        raise RuntimeError(f"Gemini 이미지 생성 오류 ({resp.status_code}): {resp.text[:300]}")

    data = resp.json()
    for cand in data.get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                raw = base64.b64decode(inline["data"])
                img = Image.open(io.BytesIO(raw)).convert("RGB")
                output_path.parent.mkdir(parents=True, exist_ok=True)
                img.save(str(output_path), format="PNG")
                return output_path
    raise RuntimeError("Gemini 응답에 이미지가 포함되지 않았습니다. 프롬프트를 조금 수정해 다시 시도해 주세요.")


def _generate_image_local_rtx(
    prompt: str,
    output_path: Path,
    *,
    target_size: tuple[int, int],
    model_id: str = "cagliostrolab/animagine-xl-3.1",
    init_image: Path | str | None = None,
    strength: float = 0.55,
    ip_adapter_image: Path | str | None = None,
    ip_adapter_scale: float = 0.60,
) -> Path:
    if not APPLIO_PYTHON.exists() or not LOCAL_SD_WORKER.exists():
        raise RuntimeError("로컬 RTX GPU 이미지 생성 워커를 찾을 수 없습니다.")
    w, h = target_size
    cmd = [
        str(APPLIO_PYTHON),
        str(LOCAL_SD_WORKER),
        "--prompt",
        prompt,
        "--output",
        str(output_path),
        "--width",
        str(w),
        "--height",
        str(h),
        "--model",
        model_id,
    ]
    if init_image and Path(init_image).exists():
        cmd.extend(["--init-image", str(init_image), "--strength", f"{strength:.2f}"])
    if ip_adapter_image and Path(ip_adapter_image).exists():
        cmd.extend(["--ip-adapter-image", str(ip_adapter_image), "--ip-adapter-scale", f"{ip_adapter_scale:.2f}"])

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0 or not output_path.exists():
        err = (proc.stderr or proc.stdout or "").strip()[-350:]
        raise RuntimeError(f"로컬 RTX 이미지 생성 오류:\n{err}")
    return output_path


_KO_TO_VISUAL_TAGS: list[tuple[str, str]] = [
    # 장소·배경 (현대 서울·일상·스릴러)
    ("반지하", "cramped damp Seoul semi-basement apartment room, peeling wallpaper, dim grey morning light"),
    ("쇠창살", "small half-basement window with rusty iron bars, street feet visible outside"),
    ("장판", "old worn linoleum floor in a tiny Korean studio room"),
    ("화장실", "small Korean apartment bathroom, harsh white fluorescent light"),
    ("세면대", "bathroom sink and mirror, running tap water"),
    ("거울", "character looking at their own tired reflection in a bathroom mirror"),
    ("칫솔", "brushing teeth with toothbrush and toothpaste foam in front of mirror"),
    ("치약", "brushing teeth in bathroom"),
    ("TV", "old small 15-inch television on desk displaying Korean breaking news broadcast anchor"),
    ("뉴스", "TV screen showing urgent breaking news studio anchor and red emergency ticker"),
    ("앵커", "TV newsroom anchor speaking urgently on television screen"),
    ("속보", "red breaking news alert banner on TV monitor"),
    ("방화벽", "digital stock market charts and red cybersecurity breach warning screens"),
    ("월스트리트", "global financial district skyscrapers and crashing stock tickers on monitors"),
    ("스마트폰", "close-up holding a smartphone displaying urgent message on glowing screen"),
    ("단말기", "holding glowing smartphone in hand"),
    ("액정", "cracked dark smartphone screen suddenly glowing with red terminal code"),
    ("터미널", "ominous red monospace terminal text scrolling on dark smartphone screen"),
    ("고주파", "shocked character clutching ear as smartphone emits sharp glitching red light"),
    ("과열", "overheating smartphone radiating faint heat vapor in dark room"),
    ("사주", "Korean fortune telling app UI on smartphone screen with classical Chinese characters"),
    ("양인격", "intense red glow reflecting in protagonist's sharp eyes, aura of fierce determination"),
    ("병오", "fiery crimson determination glinting in dark eyes"),
    ("넥타이", "putting on and tightening a dark necktie over a crisp white dress shirt"),
    ("현관문", "opening front door of basement apartment stepping out into grey morning alley"),
    ("계단", "walking up concrete steps from semi-basement to Seoul street"),
    ("교차로", "busy Seoul city traffic intersection on a grey wet morning, yellow traffic light"),
    ("신호등", "flashing yellow traffic light over crowded Seoul road"),
    ("덤프트럭", "massive 25-ton heavy dump truck speeding toward a sedan at a city intersection, headlights glaring"),
    ("아반떼", "inside an old silver Korean sedan car, hands gripping steering wheel nervously"),
    ("브레이크", "foot slamming hard on car brake pedal, tense driving close-up"),
    ("액셀", "foot pressing accelerator pedal in car"),
    ("로비", "tall modern corporate office building glass lobby in Gangnam Seoul"),
    ("계약서", "stack of corporate contract papers on an office desk"),
    ("과장", "arrogant middle-aged Korean corporate manager glaring sternly in a suit"),
    ("결재판", "corporate boss tapping document folder sternly"),
    ("접대", "messy Korean BBQ restaurant table with empty soju and beer glasses at night"),
    ("폭탄주", "suffering from severe morning hangover, holding throbbing head"),
    ("두통", "exhausted man rubbing aching forehead on floor futon"),
    ("스마트워치", "close-up of smartwatch on wrist showing elevated heart rate 102 BPM"),
    ("심박수", "tense close-up of pounding heartbeat, sweat drop on cheek"),
    ("땀방울", "cold sweat drop rolling down tense jawline"),
    ("시계", "wall clock showing 7:18 AM in dim room"),
    # 일반 문학·배경
    ("사무실", "modern Korean corporate office interior, desks and computer monitors"),
    ("카페", "cozy Seoul coffee shop interior, warm sunlight through window"),
    ("교실", "Korean high school classroom, afternoon sunlight, wooden desks"),
    ("서점", "warm vintage bookstore filled with tall wooden bookshelves"),
    ("조선", "traditional Joseon dynasty Korean hanok architecture, hanbok attire"),
    ("한복", "elegant traditional Korean hanbok clothing"),
    ("전차", "vintage 1930s Seoul streetcar tram, nostalgic retro atmosphere"),
    ("편지", "hand holding a vintage paper letter, warm soft focus"),
    # 표정·감정
    ("놀라", "shocked wide eyes, pale tense expression"),
    ("분노", "clenched jaw, fierce angry eyes"),
    ("각성", "sharp glowing determined eyes, intense resolve"),
    ("헛웃음", "bitter wry smirk, exhausted eyes"),
    ("숨이 턱", "anxious breathless expression, gripping phone tightly"),
    ("웃", "warm gentle smile, soft lighting"),
    ("눈물", "emotional tearful eyes, touching atmosphere"),
]


def _extract_gender_and_negative(character_desc: str, character_gender: str = "") -> tuple[str, str]:
    """캐릭터 성별을 강제 고정하는 포지티브 태그와 반대 성별 차단 네거티브 태그를 반환합니다."""
    g = character_gender.strip().lower()
    if not g:
        if any(k in character_desc.lower() for k in ("1boy", "man", "male", "남성", "남자", "대리", "넥타이")):
            g = "male"
        elif any(k in character_desc.lower() for k in ("1girl", "woman", "female", "여성", "여자", "소녀")):
            g = "female"

    if g == "male":
        pos = "1boy, solo, handsome 30yo Korean man, short neat black hair, realistic modern Korean webtoon male protagonist"
        neg = "1girl, female, woman, girl, long hair, dress, skirt, makeup, cleavage, fantasy armor, sword, magic, monster, demon"
        return pos, neg
    if g == "female":
        pos = "1girl, solo, pretty Korean woman, modern Korean webtoon female protagonist"
        neg = "1boy, male, man, beard, mustache, fantasy armor, sword, monster"
        return pos, neg
    return "", ""


def build_local_webtoon_prompt(
    raw_prompt: str,
    *,
    art_style: str = "korean_webtoon",
    camera_angle: str = "",
    character_desc: str = "",
    character_gender: str = "",
    stage: StageName = "color",
) -> tuple[str, str]:
    """한국어/영어 장면 묘사를 Animagine XL이 소설 내용 그대로 그릴 수 있는 (prompt, extra_negative)로 변환합니다."""
    # Gemini가 이미 상세한 영어 visual_prompt를 써준 경우 그대로 우선 활용!
    cleaned_raw = raw_prompt.strip()
    is_rich_english = (
        len(cleaned_raw) >= 40
        and "scene:" not in cleaned_raw.lower()
        and (sum(1 for c in cleaned_raw if c.isascii() and c.isalpha()) / max(1, len(cleaned_raw))) > 0.55
    )

    gender_pos, gender_neg = _extract_gender_and_negative(character_desc, character_gender)

    cam_map = {
        "와이드": "wide establishing shot, detailed environment",
        "클로즈업": "dramatic close-up shot, expressive face",
        "로우": "dramatic low angle shot, cinematic perspective",
        "오버": "over-the-shoulder cinematic shot",
    }
    cam_tag = "medium shot, clean webtoon framing"
    for k, v in cam_map.items():
        if k in camera_angle:
            cam_tag = v
            break

    # 현대극 원고일 때 'fantasy' 키워드가 마계/갑옷을 부르지 않도록 현대 웹툰 스타일로 정제
    style_tag = STYLE_PROMPT_MAP.get(art_style, STYLE_PROMPT_MAP["korean_webtoon"])
    if art_style == "action_fantasy" and any(k in raw_prompt for k in ("반지하", "스마트폰", "과장", "TV", "교차로", "트럭", "넥타이", "사무실", "서울")):
        style_tag = "Modern Korean urban thriller webtoon art style, crisp clean ink lineart, cinematic dramatic lighting, realistic contemporary Seoul setting"

    stage_prefix = {
        "conti": "rough blue pencil storyboard sketch, monochrome, ",
        "sketch": "detailed graphite pencil sketch on paper, monochrome, ",
        "lineart": "clean black and white ink lineart, monochrome, white background, ",
        "color": "masterpiece, best quality, newest, ",
    }.get(stage, "masterpiece, best quality, ")

    if is_rich_english:
        parts = [stage_prefix + style_tag, gender_pos, cleaned_raw]
        return ", ".join(p for p in parts if p), gender_neg

    # 오프라인 한국어 문장 → 정밀 장면 태그 추출 (가장 구체적인 문장 내 소품/배경/행동만 추출)
    matched_tags: list[str] = []
    for ko_kw, en_tag in _KO_TO_VISUAL_TAGS:
        if ko_kw in raw_prompt and en_tag not in matched_tags:
            matched_tags.append(en_tag)

    # 사물/배경 중심 컷(TV, 뉴스, 트럭, 액정 등)이 아닌 경우에만 인물 태그 강제 포함
    is_object_only = any(k in raw_prompt for k in ("속보", "방화벽", "월스트리트", "덤프트럭")) and not any(
        k in raw_prompt for k in ("나는", "내 ", "거울", "칫솔", "넥타이", "민수")
    )
    scene_tags = (
        ", ".join(matched_tags[:5])
        if matched_tags
        else "modern Korean apartment interior, tense realistic drama atmosphere, cinematic lighting"
    )
    parts = [stage_prefix + style_tag, cam_tag]
    if not is_object_only and gender_pos:
        parts.append(gender_pos)
    parts.append(scene_tags)
    return ", ".join(p for p in parts if p), gender_neg


def resolve_effective_engine(engine_mode: str, api_key: str) -> str:
    """실제 작화(이미지 생성)에 사용할 엔진을 결정합니다."""
    if engine_mode == "gemini":
        return "gemini"
    if engine_mode in ("local_rtx", "gemini_plan_rtx_draw"):
        return "local_rtx"
    if engine_mode == "local_fast":
        return "local_fast"
    # hybrid
    if api_key.strip():
        return "gemini"
    if check_local_rtx_diffusers_status().get("ready"):
        return "local_rtx"
    return "local_fast"


def generate_panels_batch_local_rtx(
    panels: Sequence[PanelItem],
    output_dir: Path,
    *,
    art_style: str = "korean_webtoon",
    target_size: tuple[int, int] = (720, 1280),
    character_desc: str = "",
    character_gender: str = "",
    character_face_ref: Path | str | None = None,
    ip_adapter_scale: float = 0.60,
    source_image: Path | str | None = None,
    style_refs: Sequence[Path | str] = (),
    local_sd_model: str = "cagliostrolab/animagine-xl-3.1",
    stamp: str = "000000",
    only_stage: StageName | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> list[PanelItem]:
    """RTX 5060 Ti에서 모델을 1회만 로드해 전체 컷(또는 특정 단계만)을 고속 작화합니다."""
    import tempfile

    if not APPLIO_PYTHON.exists() or not LOCAL_SD_WORKER.exists():
        raise RuntimeError("로컬 RTX GPU 워커를 찾을 수 없습니다.")

    output_dir.mkdir(parents=True, exist_ok=True)
    jobs: list[dict] = []
    gen_paths: list[Path] = []
    w, h = target_size
    gen_stage: StageName = only_stage or "color"
    valid_face_ref = str(character_face_ref) if (character_face_ref and Path(character_face_ref).exists()) else ""

    base_neg = (
        "lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, "
        "worst quality, low quality, jpeg artifacts, signature, watermark, blurry, speech bubble"
    )
    for idx, p in enumerate(panels):
        out_p = output_dir / f"p{p.index:02d}_{gen_stage}_{stamp}.png"
        gen_paths.append(out_p)
        prompt, extra_neg = build_local_webtoon_prompt(
            p.visual_prompt or p.scene_desc,
            art_style=art_style,
            camera_angle=p.camera_angle,
            character_desc=character_desc,
            character_gender=character_gender,
            stage=gen_stage,
        )
        full_neg = f"{base_neg}, {extra_neg}" if extra_neg else base_neg
        jobs.append(
            {
                "prompt": prompt,
                "negative_prompt": full_neg,
                "output": str(out_p),
                "width": w,
                "height": h,
                "init_image": str(source_image) if (source_image and Path(source_image).exists()) else "",
                "strength": 0.65,
                "ip_adapter_image": valid_face_ref,
                "ip_adapter_scale": ip_adapter_scale,
                "seed": 1000 + p.index * 37,
            }
        )

    with tempfile.TemporaryDirectory(prefix="rtx_batch_") as td:
        batch_file = Path(td) / "jobs.json"
        batch_file.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        cmd = [
            str(APPLIO_PYTHON),
            str(LOCAL_SD_WORKER),
            "--batch-json",
            str(batch_file),
            "--model",
            local_sd_model,
            "--width",
            str(w),
            "--height",
            str(h),
        ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=NO_WINDOW,
        )
        last_lines: list[str] = []
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            last_lines.append(line)
            if line.startswith("STATUS:") and status_cb:
                status_cb(line[7:])
            elif line.startswith("PROGRESS:"):
                parts = line.split(":", 3)
                if len(parts) == 4:
                    cur_i, tot_i, msg = int(parts[1]), max(1, int(parts[2])), parts[3]
                    if status_cb:
                        status_cb(msg)
                    if progress_cb:
                        progress_cb(int(85 * (cur_i - 1) / tot_i) + 5, 100)
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError("로컬 RTX 웹툰 생성 오류:\n" + "\n".join(last_lines[-20:]))

    # 특정 단계 전용 실행 시 해당 단계만 저장; 전체 실행 시 4단계 픽셀 일치 레이어 파생
    valid_style_refs = [Path(sr) for sr in style_refs if str(sr) and Path(sr).exists()]
    for idx, (p, gen_p) in enumerate(zip(panels, gen_paths)):
        if not gen_p.exists():
            continue
        base_im = Image.open(gen_p).convert("RGB")
        if only_stage is not None:
            if only_stage == "conti":
                make_conti_layout(base_im, base_im.size).save(str(gen_p), format="PNG")
            elif only_stage == "sketch":
                make_rough_sketch(base_im, base_im.size).save(str(gen_p), format="PNG")
            elif only_stage == "lineart":
                make_clean_lineart(base_im, base_im.size).save(str(gen_p), format="PNG")
            elif only_stage == "color" and valid_style_refs:
                apply_moodboard_color_transfer(base_im, valid_style_refs[0], strength=0.40).save(str(gen_p), format="PNG")
            p.set_stage_path(only_stage, str(gen_p))
        else:
            if valid_style_refs:
                base_im = apply_moodboard_color_transfer(base_im, valid_style_refs[0], strength=0.40)
                base_im.save(str(gen_p), format="PNG")

            conti_p = output_dir / f"p{p.index:02d}_conti_{stamp}.png"
            sketch_p = output_dir / f"p{p.index:02d}_sketch_{stamp}.png"
            lineart_p = output_dir / f"p{p.index:02d}_lineart_{stamp}.png"
            make_conti_layout(base_im, base_im.size).save(str(conti_p), format="PNG")
            make_rough_sketch(base_im, base_im.size).save(str(sketch_p), format="PNG")
            make_clean_lineart(base_im, base_im.size).save(str(lineart_p), format="PNG")

            p.set_stage_path("conti", str(conti_p))
            p.set_stage_path("sketch", str(sketch_p))
            p.set_stage_path("lineart", str(lineart_p))
            p.set_stage_path("color", str(gen_p))
        if progress_cb:
            progress_cb(85 + int(15 * ((idx + 1) / max(1, len(panels)))), 100)
    return list(panels)


def generate_stage_artwork(
    stage: StageName,
    prompt: str,
    output_path: Path | str,
    *,
    art_style: str = "korean_webtoon",
    target_size: tuple[int, int] = (720, 1280),
    engine_mode: str = "hybrid",
    api_key: str = "",
    title: str = "",
    scene_desc: str = "",
    camera_angle: str = "미디엄 샷",
    source_image: Path | str | None = None,
    prev_stage_image: Path | str | None = None,
    character_refs: Sequence[Path | str] = (),
    style_refs: Sequence[Path | str] = (),
    directing_notes: str = "",
    local_sd_model: str = "stabilityai/sdxl-turbo",
    status_cb: Callable[[str], None] | None = None,
) -> Path:
    """선택된 엔진(Gemini / 로컬 RTX / 로컬 고속)으로 특정 공정 단계 이미지를 생성합니다."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    style_desc = STYLE_PROMPT_MAP.get(art_style, STYLE_PROMPT_MAP["korean_webtoon"])
    stage_desc = STAGE_PROMPT_MAP.get(stage, STAGE_PROMPT_MAP["color"])
    w, h = target_size
    ratio_hint = "vertical 9:16 webtoon aspect ratio" if h > w else ("widescreen 16:9 cinematic ratio" if w > h else "square 1:1 ratio")
    valid_style_refs = [Path(sr) for sr in style_refs if str(sr) and Path(sr).exists()][:2]
    mood_hint = (
        " Match the color palette, lighting mood, and brush/line aesthetic of the attached style moodboard reference image(s) without copying their literal subjects."
        if valid_style_refs
        else ""
    )
    dir_hint = f" Directing mood: {directing_notes.strip()}." if directing_notes.strip() else ""
    full_prompt = (
        f"{stage_desc}. Style: {style_desc}.{mood_hint}{dir_hint} Aspect: {ratio_hint}. "
        f"Subject & Scene: {prompt}. "
        "Important: Keep character identity consistent with reference images. Do NOT render any text, letters, or speech bubbles."
    )

    effective = resolve_effective_engine(engine_mode, api_key)

    # 1) Gemini API 경로
    if effective == "gemini":
        if status_cb:
            status_cb(f"Gemini AI로 [{stage}] 단계 그림을 생성하는 중...")
        refs: list[Path | str] = []
        if source_image and Path(source_image).exists():
            refs.append(source_image)
        if prev_stage_image and Path(prev_stage_image).exists():
            refs.append(prev_stage_image)
        for cr in character_refs[:2]:
            if Path(cr).exists():
                refs.append(cr)
        refs.extend(valid_style_refs)
        return _generate_image_gemini(
            full_prompt,
            out,
            api_key=api_key,
            ref_image_paths=refs,
            target_size=target_size,
        )

    # 2) 로컬 RTX 5060 Ti Diffusers 경로 (+ IP-Adapter 캐릭터 얼굴 고정)
    if effective == "local_rtx":
        if status_cb:
            status_cb(f"로컬 RTX 5060 Ti GPU로 [{stage}] 단계 웹툰 그림을 생성하는 중...")
        init_img = prev_stage_image or source_image
        face_ref = next((cr for cr in character_refs if str(cr) and Path(cr).exists()), None)
        rtx_prompt, _extra_neg = build_local_webtoon_prompt(
            prompt,
            art_style=art_style,
            camera_angle=camera_angle,
            stage=stage,
        )
        return _generate_image_local_rtx(
            rtx_prompt,
            out,
            target_size=target_size,
            model_id=local_sd_model,
            init_image=init_img,
            strength=0.45 if prev_stage_image else 0.65,
            ip_adapter_image=face_ref,
        )

    # 3) 로컬 고속 웹툰 스타일러 (사진→웹툰 4단계 변환 또는 스토리보드 시안 즉시 렌더링)
    if status_cb:
        status_cb(f"로컬 고속 엔진으로 [{stage}] 단계 이미지를 생성하는 중...")
    ref_src = source_image if (source_image and Path(source_image).exists()) else None
    if ref_src:
        base_img = Image.open(ref_src).convert("RGB")
        if stage == "conti":
            result_img = make_conti_layout(base_img, target_size)
        elif stage == "sketch":
            result_img = make_rough_sketch(base_img, target_size)
        elif stage == "lineart":
            result_img = make_clean_lineart(base_img, target_size)
        else:
            result_img = make_webtoon_color(base_img, target_size, art_style=art_style)
            if valid_style_refs:
                result_img = apply_moodboard_color_transfer(result_img, valid_style_refs[0])
    else:
        result_img = render_storyboard_card(
            stage,
            title or "장면",
            scene_desc or prompt,
            camera_angle,
            target_size,
            art_style=art_style,
        )
        if stage == "color" and valid_style_refs:
            result_img = apply_moodboard_color_transfer(result_img, valid_style_refs[0], strength=0.45)
    result_img.save(str(out), format="PNG")
    return out
