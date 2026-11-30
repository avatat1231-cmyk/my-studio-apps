"""화풍(Style) 정의 및 소설 장면에 맞춘 AI 시각 프롬프트 생성 모듈."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class VisualStyle:
    """화풍 정보."""

    key: str
    display_name: str
    description: str
    english_style: str


AVAILABLE_STYLES: dict[str, VisualStyle] = {
    "ink_wash": VisualStyle(
        key="ink_wash",
        display_name="한국 전통 수묵 담채화",
        description="먹선과 한지 질감이 살아있는 은은한 전통 한국화풍",
        english_style=(
            "traditional Korean ink wash painting style, sumuk-hwa fine art, "
            "delicate black brushstrokes, textured antique hanji paper background, "
            "subtle muted earth watercolor washes, poetic Joseon dynasty aesthetic, masterpiece"
        ),
    ),
    "ghibli": VisualStyle(
        key="ghibli",
        display_name="지브리 애니메이션",
        description="따뜻한 감성과 풍부한 색감의 지브리 수채화 애니메이션 화풍",
        english_style=(
            "Studio Ghibli animation aesthetic, Hayao Miyazaki animated film style, "
            "hand-painted watercolor background, warm lush lighting, nostalgic cozy atmosphere, "
            "exquisite nature detail, masterpiece anime scenery"
        ),
    ),
    "cinematic": VisualStyle(
        key="cinematic",
        display_name="실사 시네마틱",
        description="영화 같은 4K 극사실주의 시네마틱 사진 화풍",
        english_style=(
            "cinematic historical drama film still, 35mm photography, 8k resolution, "
            "dramatic chiaroscuro lighting, authentic period costume texture, "
            "shallow depth of field, atmospheric, photorealistic masterpiece"
        ),
    ),
    "watercolor": VisualStyle(
        key="watercolor",
        display_name="동화책 수채화",
        description="몽환적이고 부드러운 유럽 동화책 일러스트 화풍",
        english_style=(
            "storybook fairytale illustration, soft pastel watercolor washes, whimsical cozy atmosphere, "
            "gentle pencil contours, warm magical children's book art, beautiful details"
        ),
    ),
    "webtoon": VisualStyle(
        key="webtoon",
        display_name="웹툰/만화 스타일",
        description="선명한 펜선과 생동감 넘치는 K-웹툰 그래픽 노블 화풍",
        english_style=(
            "modern Korean webtoon manhwa illustration, crisp dynamic ink lineart, "
            "vivid rich colors, expressive graphic novel panel, high production quality"
        ),
    ),
    "fantasy_art": VisualStyle(
        key="fantasy_art",
        display_name="판타지 디지털아트",
        description="신비로운 조명과 웅장한 디테일의 콘셉트 아트 화풍",
        english_style=(
            "epic fantasy concept art, ethereal mystical lighting, hyper-detailed digital painting, "
            "grand cinematic scale, atmospheric glow, trending on ArtStation"
        ),
    ),
}


def build_blended_style_prompt(selected_keys: Sequence[str]) -> str:
    """선택된 1~2개의 화풍을 완벽한 영문 프롬프트로 블렌딩합니다.
    
    해외 AI 확산 모델(Stable Diffusion, Flux, Imagen 등)이 완벽히 이해할 수 있도록
    순수 영문 스타일 키워드로만 조합합니다.
    """
    valid = [AVAILABLE_STYLES[k] for k in selected_keys if k in AVAILABLE_STYLES]
    if not valid:
        return AVAILABLE_STYLES["ink_wash"].english_style

    if len(valid) == 1:
        return valid[0].english_style

    s1, s2 = valid[0], valid[1]
    return (
        f"A harmonious fusion of ({s1.english_style}) and ({s2.english_style}), "
        f"visually coherent, beautifully composed, award-winning illustration"
    )


@dataclass
class StoryScene:
    """소설의 한 장면(비주얼 씬) 정보."""

    index: int
    start_sec: float
    end_sec: float
    text_excerpt: str
    visual_description_en: str

    @property
    def duration_sec(self) -> float:
        return max(1.0, round(self.end_sec - self.start_sec, 2))


def plan_story_scenes(
    cues: list[dict],
    target_scene_duration: float = 70.0,
    min_scene_duration: float = 25.0,
    max_scenes: int = 10,
) -> list[dict]:
    """소설 큐(자막 구간) 목록을 이야기 문단/장면 단위로 분할하여 비주얼 씬 목록으로 계획합니다.
    
    오디오북 영상에서 시각적으로 가장 안정적이고 영화 같은 감상을 위해,
    약 1분~1분 20초 간격(총 6~10개 장면)의 핵심 국면 전환 단위로 최적화 분할합니다.
    """
    if not cues:
        return []

    has_paragraph_indices = any("paragraph_index" in c for c in cues)

    scenes: list[dict] = []
    current_cue_indices: list[int] = []
    current_texts: list[str] = []
    scene_start = cues[0]["start"]
    current_para = cues[0].get("paragraph_index", 1)
    total_cues = len(cues)

    for i, cue in enumerate(cues):
        current_cue_indices.append(i)
        current_texts.append(cue["text"])
        current_duration = cue["end"] - scene_start
        cue_para = cue.get("paragraph_index", current_para)

        is_last = (i == total_cues - 1)
        next_para = cues[i + 1].get("paragraph_index", cue_para) if not is_last else None

        should_split = False
        if is_last:
            should_split = True
        elif has_paragraph_indices and next_para != cue_para:
            if current_duration >= min_scene_duration:
                should_split = True
        elif current_duration >= target_scene_duration:
            should_split = True

        if should_split:
            if is_last and current_duration < min_scene_duration and scenes:
                scenes[-1]["end_sec"] = cue["end"]
                scenes[-1]["text_excerpt"] += " " + " ".join(current_texts)
                scenes[-1]["cue_indices"].extend(current_cue_indices)
                break

            scenes.append({
                "index": len(scenes) + 1,
                "start_sec": round(scene_start, 2),
                "end_sec": round(cue["end"], 2),
                "text_excerpt": " ".join(current_texts),
                "cue_indices": list(current_cue_indices),
            })
            if not is_last:
                scene_start = cues[i + 1]["start"]
                current_para = next_para
                current_cue_indices = []
                current_texts = []

    return scenes


# 한국 고전/현대 소설의 핵심 시각 요소를 추출하기 위한 키워드 딕셔너리
_ERA_KEYWORDS = [
    (["조선", "한양", "종로", "신선", "도사", "양반", "선비", "갓", "도포", "주막", "포도청", "사또", "과거", "상투"],
     "ancient Joseon dynasty Korea, traditional Korean setting, hanok tiled houses, straw-thatched roofs, historic Joseon era"),
    (["동백", "감자", "점순", "점순이", "닭", "울타리", "시골", "산골", "소작", "마름"],
     "1930s Korean countryside village, rustic rural farm, yellow camellia flowers, dirt path, straw fence, traditional Korean peasant clothing"),
    (["미래", "우주", "로봇", "사이버", "뇌", "컴퓨터", "인공지능", "연구소"],
     "futuristic sci-fi research lab, glowing holographic screens, advanced cybernetic technology, cinematic sci-fi scene"),
]

_CHARACTER_ACTIONS = [
    (["벽", "바라보고", "앉았", "수행", "단식", "곡식"],
     "an austere Korean ascetic meditator sitting calmly facing a wall, deep peaceful spiritual meditation, quiet dim room"),
    (["산", "두루", "달리", "수백 리", "축지법", "바위", "절벽", "걸음"],
     "a mystical Korean Taoist hermit leaping swiftly across rocky mountain cliffs, misty pine mountain peaks, robes fluttering in the wind"),
    (["술", "주막", "취해", "거리", "길거리", "노닐", "잔"],
     "a traditional Korean tavern, wooden tables, guests drinking rice wine from pottery bowls, bustling warm village pub"),
    (["노인", "백발", "수염", "지팡이"],
     "a wise elderly Korean sage with a long flowing white beard, wearing traditional white hemp robes and holding a wooden staff"),
    (["선비", "책", "글", "붓", "먹", "종이"],
     "a refined Korean scholar in white durumagi and black gat hat, writing with calligraphy brush in a traditional scholar's study room"),
    (["사람들", "구경", "모여", "시장", "저잣거리"],
     "a bustling traditional Korean market street in historic Hanyang, townspeople in colorful hanbok gathered, merchants and lively atmosphere"),
    (["구름", "하늘", "바람", "안개", "풍경"],
     "scenic Korean landscape with rolling misty peaks, ancient twisted pine trees, dramatic clouds, serene nature"),
]


def extract_scene_visual_prompt_rules(text_excerpt: str) -> str:
    """자연어 규칙 기반으로 한국어 소설 텍스트에서 구체적인 영문 비주얼 프롬프트를 추출합니다."""
    era_desc = "traditional historical Korea, Joseon period atmosphere"
    for keywords, desc in _ERA_KEYWORDS:
        if any(kw in text_excerpt for kw in keywords):
            era_desc = desc
            break

    actions: list[str] = []
    for keywords, desc in _CHARACTER_ACTIONS:
        if any(kw in text_excerpt for kw in keywords):
            actions.append(desc)
            if len(actions) >= 2:
                break

    if not actions:
        actions.append("a narrative scene depicting an intriguing traditional Korean story, detailed authentic environment")

    action_str = ", ".join(actions)
    return f"{era_desc}, {action_str}"


def extract_scene_visual_prompt_gemini(
    text_excerpt: str,
    api_key: str,
    title: str = "소설",
) -> str | None:
    """Gemini API를 사용하여 소설 문맥에 정확히 부합하는 1~2문장의 영문 이미지 프롬프트를 생성합니다."""
    if not api_key:
        return None

    system_instruction = (
        "You are an expert film art director. The user will provide a Korean novel excerpt. "
        "Analyze the characters, historical era (e.g. Joseon Korea if traditional), setting, lighting, and action. "
        "Output ONLY a single vivid English visual prompt (around 25-45 words) describing the scene for an image generator. "
        "Do not include camera or style instructions (style is handled separately). "
        "Do not output quotes or extra words."
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    payload = json.dumps({
        "systemInstruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"parts": [{"text": f"Story: {title}\nExcerpt: {text_excerpt[:500]}"}]}],
        "generationConfig": {
            "temperature": 0.4,
            "maxOutputTokens": 100,
        },
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            candidate = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            return candidate
    except Exception as exc:
        print(f"Gemini 프롬프트 추출 실패 (규칙 모드로 대체): {exc}")
        return None


def generate_scene_prompt(
    text_excerpt: str,
    blended_style: str,
    api_key: str | None = None,
    title: str = "소설",
) -> str:
    """소설 장면 텍스트와 화풍을 결합하여 완성된 AI 이미지 생성용 영문 프롬프트를 반환합니다."""
    visual_desc: str | None = None
    if api_key:
        visual_desc = extract_scene_visual_prompt_gemini(text_excerpt, api_key, title)

    if not visual_desc:
        visual_desc = extract_scene_visual_prompt_rules(text_excerpt)

    # 순수 영문 프롬프트 구성
    return f"{visual_desc}. Style: {blended_style}"


# 하위 호환성을 위한 별칭
extract_scene_prompt = generate_scene_prompt


