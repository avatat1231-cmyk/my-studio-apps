"""초지능 AI 오라클 판독 결과 A4 PDF 생성기."""

from __future__ import annotations

import html
import io
from typing import Any

import fitz


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _build_report_html(payload: dict[str, Any]) -> str:
    name = str(payload.get("name") or "질문자").strip() or "질문자"
    ai_mode = str(payload.get("ai_mode") or "offline")
    calc: dict[str, Any] = payload.get("calculations") or {}
    reading = str(payload.get("reading") or "").strip()

    parts: list[str] = [
        "<style>",
        "body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.55; color: #111827; }",
        "h1 { font-size: 17pt; color: #7f1d1d; border-bottom: 2px solid #b45309; padding-bottom: 6px; margin-bottom: 8px; }",
        "h2 { font-size: 12.5pt; color: #92400e; margin-top: 14px; margin-bottom: 5px; }",
        ".meta { font-size: 9.5pt; color: #4b5563; margin-bottom: 12px; }",
        "table { width: 100%; border-collapse: collapse; margin: 8px 0; font-size: 9.5pt; }",
        "th, td { border: 1px solid #cbd5e1; padding: 5px 7px; text-align: center; }",
        "th { background-color: #f8fafc; font-weight: bold; }",
        ".box { border: 1px solid #d1d5db; background-color: #f9fafb; padding: 8px 10px; margin: 6px 0; }",
        ".reading { white-space: pre-wrap; font-size: 10pt; line-height: 1.6; border-top: 1px solid #e5e7eb; padding-top: 8px; }",
        "</style>",
        f"<h1>초지능 AI 오라클 판독 결과서</h1>",
        f"<div class='meta'><strong>대상자:</strong> {_esc(name)} &nbsp;|&nbsp; <strong>분석 모드:</strong> {_esc(ai_mode)}</div>",
    ]

    if "saju" in calc:
        s = calc["saju"]
        parts.append(f"<h2>사주팔자 (명리학) — 띠: {_esc(s.get('zodiac_animal'))} · 일간: {_esc(s.get('day_master'))}</h2>")
        parts.append("<table><tr>")
        for p in s.get("pillars", []):
            parts.append(f"<th>{_esc(p.get('name'))}</th>")
        parts.append("</tr><tr>")
        for p in s.get("pillars", []):
            parts.append(
                f"<td><strong>{_esc(p.get('hanja'))}</strong><br/>{_esc(p.get('hangul'))} "
                f"({_esc(p.get('stem_ohaeng'))}/{_esc(p.get('branch_ohaeng'))})<br/>{_esc(p.get('ten_god'))}</td>"
            )
        parts.append("</tr></table>")
        parts.append(
            f"<div class='box'>성향: {_esc(s.get('strength'))} | 추천 용신: {_esc(s.get('yongshin_hint'))} | "
            f"대운: {_esc(s.get('daewoon_direction'))}</div>"
        )

    if "daily" in calc:
        d = calc["daily"]
        kws = ", ".join(f"#{k}" for k in d.get("active_keywords", []))
        cauts = " / ".join(d.get("caution_patterns", []))
        parts.append(
            f"<h2>오늘의 운세 ({_esc(d.get('date'))} · 일진 {_esc(d.get('today_pillar'))} · {d.get('score')}점)</h2>"
            f"<div class='box'><strong>기운:</strong> {_esc(d.get('daily_ten_god'))} ({_esc(d.get('branch_relation'))})<br/>"
            f"<strong>핵심 키워드:</strong> {_esc(kws)}<br/>"
            f"<strong>조심할 패턴:</strong> {_esc(cauts)}<br/>"
            f"<strong>실천 팁:</strong> {_esc(d.get('action_tip'))}</div>"
        )

    if "tojeong" in calc:
        t = calc["tojeong"]
        parts.append(
            f"<h2>토정비결 ({_esc(t.get('target_year'))}년 · 괘 {_esc(t.get('gua_code'))} · {_esc(t.get('overall_tier'))})</h2>"
            f"<div class='box'>{_esc(t.get('upper_theme'))}</div>"
        )
        m_items = [f"{m['month']}월({m.get('label', '')}): {m.get('summary', '')}" for m in t.get("monthly_flow", [])]
        if m_items:
            parts.append("<div class='box'>" + "<br/>".join(_esc(x) for x in m_items) + "</div>")

    for key, title_fn in (
        ("astrology", lambda a: f"서양 점성술 — {a.get('sun_sign')} ({a.get('element')}, 상승궁 {a.get('estimated_ascendant')})"),
        ("ziwei", lambda z: f"자미두수 — 명궁 {z.get('ming_palace')} · {z.get('bureau')} · 주성 {z.get('ming_star')}"),
        ("numerology", lambda n: f"수비학 — 생명수 {n.get('life_path_number')} · 개인년수 {n.get('personal_year')}"),
        ("iching", lambda ic: f"주역 64괘 — {ic.get('hexagram_name')} : {ic.get('meaning')}"),
        ("oracle", lambda oc: f"오라클 카드 [{oc.get('card_title')}] — {oc.get('message')}"),
    ):
        if key in calc:
            parts.append(f"<div class='box'><strong>{_esc(title_fn(calc[key]))}</strong></div>")

    if "tarot" in calc:
        cards = " | ".join(
            f"{c.get('position')}: {c.get('name')}({c.get('orientation')})"
            for c in calc["tarot"].get("cards", [])
        )
        parts.append(f"<div class='box'><strong>타로 카드:</strong> {_esc(cards)}</div>")

    if "runes" in calc:
        runes = " | ".join(
            f"{r.get('position')}: {r.get('name')}({r.get('orientation')})"
            for r in calc["runes"].get("runes", [])
        )
        parts.append(f"<div class='box'><strong>룬 문자:</strong> {_esc(runes)}</div>")

    if reading:
        parts.append("<h2>초지능 AI 종합 해석</h2>")
        parts.append(f"<div class='reading'>{_esc(reading)}</div>")

    return "\n".join(parts)


def build_oracle_result_pdf(payload: dict[str, Any]) -> bytes:
    """판독 결과 딕셔너리를 A4 PDF 바이트로 변환합니다."""
    html_str = _build_report_html(payload)
    story = fitz.Story(html_str)
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (36, 36, -36, -36)

    while True:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev, fitz.Identity)
        writer.end_page()
        if not more:
            break
    writer.close()
    return buf.getvalue()
