"""제목·작곡가·가수로 온라인 악보(MIDI/MusicXML/IMSLP) 및 내장 클래식 코퍼스를 검색·불러오기 하는 모듈."""

from __future__ import annotations

import json
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from apps.score_player.score_model import ScoreData, load_midi_file, score_from_music21

# 한글 작곡가·가수·장르명 → 영문 검색 키워드 자동 매핑 (클래식 + 대중가요/팝송)
_KO_TO_EN_KEYWORDS: dict[str, str] = {
    # 클래식
    "바흐": "bach",
    "바하": "bach",
    "모차르트": "mozart",
    "베토벤": "beethoven",
    "쇼팽": "chopin",
    "슈베르트": "schubert",
    "하이든": "haydn",
    "헨델": "handel",
    "슈만": "schumann",
    "비발디": "vivaldi",
    "드뷔시": "debussy",
    "차이코프스키": "tchaikovsky",
    "브람스": "brahms",
    "리스트": "liszt",
    "라흐마니노프": "rachmaninoff",
    "파헬벨": "pachelbel",
    "캐논": "canon",
    "월광": "moonlight",
    "엘리제": "elise",
    "터키행진곡": "turkish march",
    "작은별": "twinkle",
    "아리랑": "arirang",
    # 대중가요 (K-Pop / 발라드 / 피아노 뉴에이지)
    "아이유": "IU",
    "방탄소년단": "BTS",
    "뉴진스": "NewJeans",
    "블랙핑크": "Blackpink",
    "트와이스": "TWICE",
    "에스파": "aespa",
    "데이식스": "DAY6",
    "악뮤": "AKMU",
    "임영웅": "Lim Young Woong",
    "성시경": "Sung Si Kyung",
    "김광석": "Kim Kwang Seok",
    "조용필": "Cho Yong Pil",
    "이문세": "Lee Moon Sae",
    "이루마": "Yiruma",
    "유키구라모토": "Yuhki Kuramoto",
    "지브리": "Ghibli",
    "히사이시조": "Joe Hisaishi",
    # 팝송 / 록 / 영화 OST
    "비틀즈": "Beatles",
    "퀸": "Queen",
    "콜드플레이": "Coldplay",
    "에드시런": "Ed Sheeran",
    "테일러스위프트": "Taylor Swift",
    "아델": "Adele",
    "브루노마스": "Bruno Mars",
    "마이클잭슨": "Michael Jackson",
    "아바": "ABBA",
    "마룬5": "Maroon 5",
    "엘튼존": "Elton John",
    "빌리조엘": "Billy Joel",
    "디즈니": "Disney",
    "겨울왕국": "Frozen",
    "타이타닉": "Titanic",
    "라라랜드": "La La Land",
    "피아노": "piano",
    "바이올린": "violin",
    "첼로": "cello",
    "플루트": "flute",
}


@dataclass(frozen=True)
class OnlineScoreResult:
    """온라인/코퍼스 악보 검색 결과 단일 항목."""

    title: str
    subtitle: str
    source: str  # "corpus" | "bitmidi" | "imslp"
    action_type: str  # "direct_load" | "open_web"
    locator: str  # corpus path, download URL, or web URL


def normalize_search_query(query: str) -> str:
    """한글 작곡가·곡명 키워드가 포함되면 영문 검색어도 함께 매핑합니다."""
    q = query.strip()
    for ko, en in _KO_TO_EN_KEYWORDS.items():
        if ko in q:
            return q.replace(ko, en)
    return q


def _http_get_json(url: str, timeout: float = 6.0) -> Any:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "ScoreStudio/1.0 (+https://github.com/)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def search_music21_corpus(query: str, limit: int = 12) -> list[OnlineScoreResult]:
    """music21 내장 클래식/민요 코퍼스에서 제목·작곡가로 검색합니다 (즉시 연주 가능)."""
    import music21

    q_en = normalize_search_query(query).strip()
    if not q_en:
        return []

    results: list[OnlineScoreResult] = []
    seen: set[str] = set()
    tokens = [t for t in q_en.split() if len(t) >= 2]
    search_terms = [q_en] + tokens if len(tokens) > 1 else [q_en]

    for term in search_terms:
        try:
            matches = music21.corpus.search(term)
        except Exception:
            continue
        for entry in matches:
            src_path = str(entry.sourcePath)
            if src_path in seen:
                continue
            seen.add(src_path)
            md = entry.metadata
            title = (md.title if md and md.title else Path(src_path).stem) or Path(src_path).stem
            composer = (md.composer if md and md.composer else "") or Path(src_path).parent.name
            results.append(
                OnlineScoreResult(
                    title=str(title),
                    subtitle=f"작곡가/분류: {composer} · 내장 명곡 코퍼스 (즉시 연주)",
                    source="corpus",
                    action_type="direct_load",
                    locator=src_path,
                )
            )
            if len(results) >= limit:
                return results
    return results


def search_bitmidi(query: str, limit: int = 12) -> list[OnlineScoreResult]:
    """BitMidi 온라인 무료 MIDI 검색 API에서 곡을 검색합니다 (클릭 시 바로 다운로드·연주)."""
    q_en = normalize_search_query(query).strip()
    if not q_en:
        return []
    params = urllib.parse.urlencode({"q": q_en, "page": 0})
    url = f"https://bitmidi.com/api/midi/search?{params}"
    data = _http_get_json(url, timeout=6.0)
    items = data.get("result", {}).get("results", []) if isinstance(data, dict) else []
    results: list[OnlineScoreResult] = []
    for item in items[:limit]:
        name = str(item.get("name") or "").strip()
        dl_path = str(item.get("downloadUrl") or "").strip()
        if not name or not dl_path:
            continue
        full_url = dl_path if dl_path.startswith("http") else f"https://bitmidi.com{dl_path}"
        plays = item.get("plays")
        sub = f"BitMidi 무료 MIDI (재생 {plays:,}회 · 바로 불러와 연주)" if isinstance(plays, int) else "BitMidi 무료 MIDI"
        results.append(
            OnlineScoreResult(
                title=name,
                subtitle=sub,
                source="bitmidi",
                action_type="direct_load",
                locator=full_url,
            )
        )
    return results


def search_imslp(query: str, limit: int = 8) -> list[OnlineScoreResult]:
    """IMSLP 무료 클래식 악보 백과사전에서 악보 페이지를 검색합니다."""
    q_en = normalize_search_query(query).strip()
    if not q_en:
        return []
    params = urllib.parse.urlencode(
        {"action": "opensearch", "search": q_en, "limit": limit, "format": "json"}
    )
    url = f"https://imslp.org/api.php?{params}"
    data = _http_get_json(url, timeout=6.0)
    if not isinstance(data, list) or len(data) < 4:
        return []
    titles, _descs, urls = data[1], data[2], data[3]
    results: list[OnlineScoreResult] = []
    for t, u in zip(titles, urls):
        results.append(
            OnlineScoreResult(
                title=str(t),
                subtitle="IMSLP 무료 클래식 PDF 악보 페이지 (브라우저에서 열기)",
                source="imslp",
                action_type="open_web",
                locator=str(u),
            )
        )
    return results


def search_online_scores(query: str) -> tuple[list[OnlineScoreResult], list[str]]:
    """내장 명곡 코퍼스 + BitMidi + IMSLP를 통합 검색하고 (결과 목록, 경고 목록)을 반환합니다."""
    q = query.strip()
    if not q:
        return [], []

    combined: list[OnlineScoreResult] = []
    warnings: list[str] = []

    # 1. BitMidi 온라인 MIDI (가요/팝/OST/클래식 — 바로 연주 가능)
    try:
        combined.extend(search_bitmidi(q, limit=12))
    except Exception as exc:
        warnings.append(f"BitMidi 검색 연결 지연: {exc}")

    # 2. music21 내장 클래식/민요 코퍼스 (오프라인에서도 즉시 연주 가능)
    try:
        combined.extend(search_music21_corpus(q, limit=12))
    except Exception as exc:
        warnings.append(f"내장 코퍼스 검색 오류: {exc}")

    # 3. IMSLP 무료 클래식 악보 페이지
    try:
        combined.extend(search_imslp(q, limit=6))
    except Exception as exc:
        warnings.append(f"IMSLP 검색 연결 지연: {exc}")

    return combined, warnings


def load_online_score_result(item: OnlineScoreResult) -> ScoreData:
    """직접 불러오기 가능한 검색 결과(corpus / bitmidi)를 ScoreData로 로드합니다."""
    if item.source == "corpus":
        import music21

        parsed = music21.corpus.parse(item.locator)
        score = score_from_music21(parsed, default_title=item.title)
        score.title = item.title
        return score

    if item.source == "bitmidi":
        req = urllib.request.Request(
            item.locator,
            headers={"User-Agent": "ScoreStudio/1.0 (+https://github.com/)"},
        )
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            midi_bytes = resp.read()
        with tempfile.TemporaryDirectory(prefix="score_bitmidi_") as td:
            tmp_mid = Path(td) / "downloaded.mid"
            tmp_mid.write_bytes(midi_bytes)
            score = load_midi_file(tmp_mid)
            score.title = item.title
            score.source_path = None
            return score

    raise ValueError("이 항목은 웹 브라우저에서 열어 PDF 악보를 다운로드해야 합니다.")


def build_external_search_urls(query: str) -> dict[str, str]:
    """대중가요·팝송·클래식 악보를 브라우저에서 빠르게 찾을 수 있는 외부 검색 URL을 생성합니다."""
    q = urllib.parse.quote(query.strip())
    q_en = urllib.parse.quote(normalize_search_query(query))
    return {
        "mapia": f"https://www.mapianist.com/search?query={q}",
        "akbobada": f"https://www.akbobada.com/searchAll.html?searchKeyword={q}",
        "musescore": f"https://musescore.com/sheetmusic?text={q_en}",
        "youtube_sheet": f"https://www.youtube.com/results?search_query={q}+%ED%94%BC%EC%95%84%EB%85%B8+%EC%95%85%EB%B3%B4",
        "imslp": f"https://imslp.org/index.php?search={q_en}",
        "google_pdf": f"https://www.google.com/search?q={q}+%EC%95%85%EB%B3%B4+filetype%3Apdf",
    }
