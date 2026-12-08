"""초지능 AI 오라클 통합 엔진 — 4대 운세 계산 + Gemini AI(텍스트/비전) 종합 풀이."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import requests

from apps.oracle_web.fortune_calc import (
    analyze_physiognomy_offline,
    analyze_spiritual_offline,
    calc_daily_fortune,
    calc_numerology,
    calc_saju_palja,
    calc_tojeong_bigyeol,
    calc_western_astrology,
    calc_ziwei_doushu,
    cast_iching_hexagram,
    draw_oracle_card,
    draw_runes,
    draw_tarot,
    lunar_to_solar,
)

APP_DIR = Path(__file__).resolve().parent
if getattr(sys, "frozen", False):
    SETTINGS_PATH = Path(sys.executable).resolve().parent / "oracle_settings.json"
else:
    SETTINGS_PATH = APP_DIR / "settings.json"
FALLBACK_SETTINGS_PATH = APP_DIR.parent / "webtoon_studio" / "settings.json"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3-flash-preview",
    "gemini-flash-latest",
    "gemini-3.1-flash-lite-preview",
]

METHOD_CATALOG = {
    # 1. 생년월일시·숫자 기반
    "saju": {"category": "birth", "label": "사주팔자 (명리학)"},
    "tojeong": {"category": "birth", "label": "토정비결 (신수)"},
    "astrology": {"category": "birth", "label": "서양 점성술 (별자리)"},
    "ziwei": {"category": "birth", "label": "자미두수 (12궁)"},
    "numerology": {"category": "birth", "label": "수비학 (뉴머롤로지)"},
    "daily": {"category": "birth", "label": "오늘의 운세 (일진·키워드·주의패턴)"},
    # 2. 도구·우연성 기반
    "tarot": {"category": "tools", "label": "타로 카드 (78장)"},
    "iching": {"category": "tools", "label": "주역 (64괘 동전점)"},
    "runes": {"category": "tools", "label": "룬 문자 (룬스톤)"},
    "oracle": {"category": "tools", "label": "오라클 카드"},
    # 3. 외형·신체 기반
    "face": {"category": "appearance", "label": "관상 (얼굴 사진/특징)"},
    "palm": {"category": "appearance", "label": "수상 (손금 사진/특징)"},
    "foot_bone": {"category": "appearance", "label": "족상 · 골상"},
    # 4. 영적 직관·해몽·환경
    "shinjeom": {"category": "spiritual", "label": "초지능 AI 신점"},
    "dream": {"category": "spiritual", "label": "꿈 해몽"},
    "fengshui": {"category": "spiritual", "label": "풍수지리 (방위·사진)"},
}


def load_settings() -> dict[str, Any]:
    """설정 로드 (자체 settings.json -> 환경변수 -> 기존 앱 설정 순으로 키 탐색)."""
    data: dict[str, Any] = {"gemini_api_key": "", "model": DEFAULT_MODEL}
    if SETTINGS_PATH.exists():
        try:
            loaded = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass

    if not data.get("gemini_api_key"):
        env_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_key:
            data["gemini_api_key"] = env_key
        elif FALLBACK_SETTINGS_PATH.exists():
            try:
                fb = json.loads(FALLBACK_SETTINGS_PATH.read_text(encoding="utf-8"))
                if isinstance(fb, dict) and fb.get("gemini_api_key"):
                    data["gemini_api_key"] = str(fb["gemini_api_key"]).strip()
            except Exception:
                pass
    return data


def save_settings(api_key: str, model: str = DEFAULT_MODEL) -> dict[str, Any]:
    """사용자 설정 저장 (빈 API 키 전달 시 기존 키 유지, 마스킹 정보만 반환)."""
    effective_key = api_key.strip() or str(load_settings().get("gemini_api_key") or "").strip()
    payload = {"gemini_api_key": effective_key, "model": (model or DEFAULT_MODEL).strip()}
    SETTINGS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"saved": True, "has_api_key": bool(payload["gemini_api_key"]), "model": payload["model"]}


def _compute_selected_methods(payload: dict[str, Any]) -> dict[str, Any]:
    """요청된 메서드 목록에 따라 4대 영역 계산 실행."""
    methods = payload.get("methods") or ["saju"]
    if isinstance(methods, str):
        methods = [methods]

    year = int(payload.get("year") or 1990)
    month = int(payload.get("month") or 1)
    day = int(payload.get("day") or 1)
    hour = int(payload.get("hour") if payload.get("hour") is not None else 12)
    minute = int(payload.get("minute") if payload.get("minute") is not None else 0)
    calendar_type = str(payload.get("calendar_type") or "solar")
    gender = str(payload.get("gender") or "unknown")
    name = str(payload.get("name") or "")
    target_year = payload.get("target_year")
    target_year_int = int(target_year) if target_year else None

    question = str(payload.get("question") or "").strip()
    notes = str(payload.get("notes") or "").strip()
    seed = payload.get("seed")
    has_image = bool(payload.get("image_base64"))

    results: dict[str, Any] = {}
    for m in methods:
        if m == "saju":
            results["saju"] = calc_saju_palja(year, month, day, hour, minute, calendar_type, gender)
        elif m == "tojeong":
            results["tojeong"] = calc_tojeong_bigyeol(year, month, day, target_year_int)
        elif m == "astrology":
            sy, sm, sd = lunar_to_solar(year, month, day) if calendar_type == "lunar" else (year, month, day)
            results["astrology"] = calc_western_astrology(sy, sm, sd, hour, minute)
        elif m == "ziwei":
            results["ziwei"] = calc_ziwei_doushu(year, month, day, hour, gender)
        elif m == "numerology":
            results["numerology"] = calc_numerology(year, month, day, name)
        elif m == "daily":
            results["daily"] = calc_daily_fortune(year, month, day, calendar_type)
        elif m == "tarot":
            results["tarot"] = draw_tarot(question=question, count=3, seed=seed)
        elif m == "iching":
            results["iching"] = cast_iching_hexagram(question=question, seed=seed)
        elif m == "runes":
            results["runes"] = draw_runes(question=question, count=3, seed=seed)
        elif m == "oracle":
            results["oracle"] = draw_oracle_card(question=question, seed=seed)
        elif m in ("face", "palm", "foot_bone"):
            results[m] = analyze_physiognomy_offline(m, notes=notes, has_image=has_image)
        elif m in ("shinjeom", "dream", "fengshui"):
            results[m] = analyze_spiritual_offline(m, question=question, notes=notes)

    return results


def _build_offline_synthesis(payload: dict[str, Any], calculations: dict[str, Any]) -> str:
    """Gemini 미사용(오프라인) 시에도 읽기 좋은 초지능 AI 오라클 종합 풀이 생성."""
    name = str(payload.get("name") or "질문자").strip() or "질문자"
    question = str(payload.get("question") or "").strip()
    lines = [
        f"### 초지능 AI 오라클 종합 브리핑 ({name}님)",
        "",
    ]
    if question:
        lines.append(f"- **질문 초점**: {question}")

    if "saju" in calculations:
        s = calculations["saju"]
        lines.append(
            f"- **사주 명리**: 일간 `{s['day_master']}`, {s['strength']}이며 보완할 오행(용신 힌트)은 `{s['yongshin_hint']}`입니다."
        )
    if "tojeong" in calculations:
        t = calculations["tojeong"]
        lines.append(
            f"- **토정비결 ({t['target_year']}년)**: 괘 `{t['gua_code']}` ({t['overall_tier']}) — {t['upper_theme']}"
        )
    if "astrology" in calculations:
        a = calculations["astrology"]
        lines.append(
            f"- **서양 점성술**: 태양 `{a['sun_sign']}` · 원소 `{a['element']}` · 상승궁(추정) `{a['estimated_ascendant']}`"
        )
    if "ziwei" in calculations:
        z = calculations["ziwei"]
        lines.append(
            f"- **자미두수**: 명궁 `{z['ming_palace']}` · 오행국 `{z['bureau']}` · 대표 주성 `{z['ming_star']}`"
        )
    if "numerology" in calculations:
        n = calculations["numerology"]
        lines.append(
            f"- **수비학**: 생명수 `{n['life_path_number']}` ({n['life_path_meaning']}), 올해 개인년수 `{n['personal_year']}`"
        )
    if "daily" in calculations:
        d = calculations["daily"]
        kw_str = ", ".join(d["active_keywords"])
        caut_str = " / ".join(d["caution_patterns"])
        lines.append(
            f"- **오늘의 운세 ({d['date']}, {d['today_pillar']})**: 기운 `{d['daily_ten_god']}` ({d['score']}점) · "
            f"핵심 키워드 [{kw_str}] · 주의 패턴 [{caut_str}]"
        )
    if "tarot" in calculations:
        cards_str = ", ".join(f"{c['position']}: {c['name']}({c['orientation']})" for c in calculations["tarot"]["cards"])
        lines.append(f"- **타로 3카드**: {cards_str}")
    if "iching" in calculations:
        ic = calculations["iching"]
        lines.append(f"- **주역 64괘**: `{ic['hexagram_name']}` — {ic['meaning']}")
    if "runes" in calculations:
        r_str = ", ".join(f"{r['name']}({r['orientation']})" for r in calculations["runes"]["runes"])
        lines.append(f"- **룬 문자**: {r_str}")
    if "oracle" in calculations:
        oc = calculations["oracle"]
        lines.append(f"- **오라클 카드 [{oc['card_title']}]**: {oc['message']}")
    for k in ("face", "palm", "foot_bone"):
        if k in calculations:
            ph = calculations[k]
            lines.append(f"- **{ph['method']}**: {ph['basis']} ({ph['offline_guidance']})")
    for k in ("shinjeom", "dream", "fengshui"):
        if k in calculations:
            sp = calculations[k]
            msg = sp.get("oracle_message") or sp.get("summary") or "공간 기운 점검 원칙을 확인하세요."
            lines.append(f"- **{sp['method']}**: {msg}")

    lines.extend(
        [
            "",
            "> **오라클 핵심 한 줄**: 동서양의 계산과 직관 신호가 공통으로 가리키는 바는 "
            "'조급함을 내려놓고 본인의 고유 리듬과 강점 오행을 신뢰할 때 흐름이 트인다'는 점입니다.",
        ]
    )
    return "\n".join(lines)


def _call_gemini_oracle(
    payload: dict[str, Any],
    calculations: dict[str, Any],
    api_key: str,
    model: str,
) -> str:
    """Gemini REST API 호출 (멀티모달 이미지 지원)."""
    name = str(payload.get("name") or "질문자").strip() or "질문자"
    question = str(payload.get("question") or "전반적인 운세와 지금 나에게 필요한 조언").strip()
    notes = str(payload.get("notes") or "").strip()

    system_instruction = (
        "당신은 소설 '초지능 AI가 사주를 봐 줌' 속 초지능 AI 오라클입니다. "
        "동서양 명리·점성술·타로·주역·상학(관상/손금)·신점·해몽·풍수를 논리적이면서도 따뜻하고 통찰력 있게 통합 해석합니다. "
        "단정적인 미신이나 공포 조장 대신, 구체적인 강점·주의할 시기·실천 가능한 행동 조언을 한국어 마크다운으로 구조화해 제시하세요."
    )

    prompt_text = (
        f"[질문자] {name}\n"
        f"[질문] {question}\n"
        f"[추가 메모] {notes or '없음'}\n\n"
        f"[사전 계산 및 추첨 데이터(JSON)]\n{json.dumps(calculations, ensure_ascii=False, indent=2)}\n\n"
        "위 데이터를 바탕으로:\n"
        "1) 선택한 각 운세 영역별 핵심 해석\n"
        "2) 영역 간 공통으로 나타나는 메시지(교차 검증)\n"
        "3) 지금 당장 실천할 3가지 현실적 조언\n"
        "형식으로 명쾌하게 답변해 주세요. 이미지가 첨부되었다면 관상/손금/족상/풍수 관점에서 실제 시각적 특징도 함께 읽어주세요."
    )

    parts: list[dict[str, Any]] = [{"text": prompt_text}]
    image_b64 = str(payload.get("image_base64") or "").strip()
    if image_b64:
        mime_type = str(payload.get("image_mime") or "image/jpeg").strip()
        if "," in image_b64 and image_b64.startswith("data:"):
            header, image_b64 = image_b64.split(",", 1)
            if ";" in header:
                mime_type = header.split(":", 1)[1].split(";", 1)[0]
        parts.append({"inline_data": {"mime_type": mime_type, "data": image_b64}})

    body = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": 0.8, "maxOutputTokens": 2048},
    }
    candidates_order: list[str] = []
    for cand in [model, *FALLBACK_MODELS]:
        if cand and cand not in candidates_order:
            candidates_order.append(cand)

    last_exc: Exception | None = None
    for cand_model in candidates_order:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=body, timeout=45)
            if resp.status_code in (404, 429, 500, 503):
                last_exc = requests.HTTPError(f"{resp.status_code} ({cand_model})", response=resp)
                continue
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise ValueError("Gemini 응답에 후보 텍스트가 없습니다.")
            text_parts = candidates[0].get("content", {}).get("parts", [])
            return "".join(p.get("text", "") for p in text_parts).strip(), cand_model
        except requests.HTTPError as exc:
            last_exc = exc
            if exc.response is not None and exc.response.status_code in (404, 429, 500, 503):
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("사용 가능한 Gemini 모델을 찾지 못했습니다.")


def run_oracle_reading(payload: dict[str, Any]) -> dict[str, Any]:
    """운세 요청을 처리해 계산 데이터 + AI(또는 오프라인) 종합 해석을 반환."""
    calculations = _compute_selected_methods(payload)
    settings = load_settings()
    use_ai = bool(payload.get("use_ai", True))
    api_key = str(settings.get("gemini_api_key") or "").strip()
    model = str(settings.get("model") or DEFAULT_MODEL).strip()
    if model in ("gemini-3.5-flash", "gemini-2.5-flash"):
        model = DEFAULT_MODEL

    ai_mode = "offline"
    ai_error = None
    if use_ai and api_key:
        try:
            reading_text, used_model = _call_gemini_oracle(payload, calculations, api_key, model)
            ai_mode = f"gemini ({used_model})"
        except Exception as exc:
            err_msg = str(exc)
            if "key=" in err_msg:
                err_msg = err_msg.split("key=", 1)[0] + "key=***"
            ai_error = err_msg
            reading_text = _build_offline_synthesis(payload, calculations)
    else:
        reading_text = _build_offline_synthesis(payload, calculations)

    return {
        "ok": True,
        "ai_mode": ai_mode,
        "ai_error": ai_error,
        "calculations": calculations,
        "reading": reading_text,
    }
