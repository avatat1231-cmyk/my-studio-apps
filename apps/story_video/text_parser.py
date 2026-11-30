"""소설 및 장문 텍스트를 원문 그대로 문단/문장 단위로 분할 및 분석하는 모듈."""

from __future__ import annotations

import re
from dataclasses import dataclass

# 한국어 일반 낭독 속도: 분당 약 320~350자 (초당 약 5.5자)
CHARS_PER_SECOND = 5.5


@dataclass(frozen=True)
class StorySegment:
    """분할된 이야기의 단일 문장/장면 단위."""

    index: int
    text: str
    paragraph_index: int
    is_dialog: bool = False
    estimated_duration: float = 0.0


@dataclass(frozen=True)
class StoryAnalysis:
    """텍스트 전체 분석 결과."""

    title: str
    total_characters: int
    total_words: int
    paragraph_count: int
    segment_count: int
    estimated_duration_seconds: float
    segments: list[StorySegment]

    @property
    def estimated_duration_formatted(self) -> str:
        mins = int(self.estimated_duration_seconds // 60)
        secs = int(self.estimated_duration_seconds % 60)
        return f"{mins:02d}:{secs:02d}"


_SENTENCE_SPLIT_REGEX = re.compile(
    r'(?<=[.!?…~])\s+(?=(?:[^"\'「」]*["\'「」][^"\'「」]*["\'「」])*(?![^"\'「」]*["\'」]))'
)


def _split_into_sentences(paragraph: str) -> list[str]:
    """따옴표 대화를 깨뜨리지 않으면서 문장 부호 뒤에서 문장을 분할합니다."""
    text = paragraph.strip()
    if not text:
        return []

    # 단순 정규식 분할 시 따옴표 내부는 묶어두는 처리
    parts: list[str] = []
    current: list[str] = []
    in_quote: str | None = None

    tokens = re.split(r'([.!?…~]+\s*|["\'「」])', text)
    for token in tokens:
        if not token:
            continue
        if token in ('"', "'", '「', '」'):
            if in_quote == token or (in_quote == '「' and token == '」'):
                in_quote = None
                current.append(token)
                sentence = "".join(current).strip()
                if sentence:
                    parts.append(sentence)
                current = []
                continue
            elif in_quote is None:
                prefix = "".join(current).strip()
                if prefix:
                    parts.append(prefix)
                    current = []
                in_quote = token
            current.append(token)
        elif in_quote is not None:
            current.append(token)
        elif re.match(r'^[.!?…~]+\s*$', token):
            current.append(token)
            sentence = "".join(current).strip()
            if sentence:
                parts.append(sentence)
            current = []
        else:
            current.append(token)

    remainder = "".join(current).strip()
    if remainder:
        parts.append(remainder)

    # 혹시 비정상적으로 길게 뭉친 문장은 쉼표나 접속사로 부드럽게 추가 분할
    refined: list[str] = []
    for s in parts:
        if len(s) > 120 and " " in s:
            sub = _split_long_sentence(s, max_len=90)
            refined.extend(sub)
        else:
            refined.append(s)

    return refined or [text]


def _split_long_sentence(text: str, max_len: int = 90) -> list[str]:
    """한 문장이 너무 길면 쉼표/공백 기준으로 자막용 분할을 수행합니다."""
    words = text.split()
    chunks: list[str] = []
    buf: list[str] = []
    current_len = 0

    for w in words:
        buf.append(w)
        current_len += len(w) + 1
        if current_len >= max_len and (w.endswith(",") or current_len >= max_len + 20):
            chunks.append(" ".join(buf))
            buf = []
            current_len = 0

    if buf:
        chunks.append(" ".join(buf))
    return chunks or [text]


def parse_story(text: str, title: str = "이야기") -> StoryAnalysis:
    """원문 텍스트를 요약 없이 온전히 보존하며 분석 및 세그먼트 분할을 수행합니다."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return StoryAnalysis(
            title=title,
            total_characters=0,
            total_words=0,
            paragraph_count=0,
            segment_count=0,
            estimated_duration_seconds=0.0,
            segments=[],
        )

    # 문단 분할: 빈 줄(\n\n 또는 공백 줄) 기준, 또는 단일 줄바꿈(\n) 기준
    if re.search(r'\n\s*\n', normalized):
        raw_paras = [p.strip() for p in re.split(r'\n\s*\n', normalized) if p.strip()]
    elif "\n" in normalized:
        raw_paras = [p.strip() for p in normalized.split("\n") if p.strip()]
    else:
        raw_paras = [normalized]

    # 장면 구분선 (---, ***, [장면 등)이 포함된 경우 추가 분할 지원
    paragraphs: list[str] = []
    for p in raw_paras:
        sub_paras = re.split(r'(?:^|\n)\s*(?:[-*=_]{3,}|\[장면[^\]]*\])\s*(?:\n|$)', p)
        for sp in sub_paras:
            clean_sp = sp.strip()
            if clean_sp:
                paragraphs.append(clean_sp)
    if not paragraphs:
        paragraphs = [normalized]

    segments: list[StorySegment] = []
    seg_idx = 1
    total_chars = 0
    total_words = 0

    for p_idx, para in enumerate(paragraphs, start=1):
        sentences = _split_into_sentences(para)
        for s in sentences:
            clean_s = s.strip()
            if not clean_s:
                continue
            is_dlg = (clean_s.startswith('"') and clean_s.endswith('"')) or (
                clean_s.startswith('「') and clean_s.endswith('」')
            )
            char_count = len(clean_s)
            est_dur = max(1.5, char_count / CHARS_PER_SECOND)
            segments.append(
                StorySegment(
                    index=seg_idx,
                    text=clean_s,
                    paragraph_index=p_idx,
                    is_dialog=is_dlg,
                    estimated_duration=round(est_dur, 2),
                )
            )
            seg_idx += 1
            total_chars += char_count
            total_words += len(clean_s.split())

    est_total_duration = sum(s.estimated_duration for s in segments)

    return StoryAnalysis(
        title=title,
        total_characters=total_chars,
        total_words=total_words,
        paragraph_count=len(paragraphs),
        segment_count=len(segments),
        estimated_duration_seconds=round(est_total_duration, 1),
        segments=segments,
    )
