"""ScoreData를 A4 오선보(높은음자리표+낮은음자리표) PNG 이미지 및 PDF/MusicXML로 그려내는 렌더러."""

from __future__ import annotations

import io
import math
import os
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image, ImageDraw, ImageFont

from apps.score_player.score_model import ScoreData, ScoreNote

# 반음(0..11) -> (온음계 스텝 0..6, 임시표 # 여부)
_SEMITONE_TO_DIATONIC: tuple[tuple[int, bool], ...] = (
    (0, False),  # C
    (0, True),   # C#
    (1, False),  # D
    (1, True),   # D#
    (2, False),  # E
    (3, False),  # F
    (3, True),   # F#
    (4, False),  # G
    (4, True),   # G#
    (5, False),  # A
    (5, True),   # A#
    (6, False),  # B
)


def _midi_to_diatonic(midi_pitch: int) -> tuple[int, bool]:
    """MIDI 음높이를 (C4=28 기준 온음계 번호, # 여부)로 변환합니다."""
    octave = (midi_pitch // 12) - 1
    semi = midi_pitch % 12
    step, is_sharp = _SEMITONE_TO_DIATONIC[semi]
    return (octave * 7 + step, is_sharp)


def _load_ui_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = ("malgunbd.ttf", "arialbd.ttf") if bold else ("malgun.ttf", "arial.ttf")
    for name in candidates:
        p = windir / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except OSError:
                pass
    return ImageFont.load_default()


def render_score_to_sheet_pngs(
    score: ScoreData,
    *,
    difficulty_label: str = "",
    measures_per_system: int = 4,
    systems_per_page: int = 4,
) -> list[bytes]:
    """ScoreData를 A4 비율(1400x1980) 오선보(높은음자리표+낮은음자리표) PNG 페이지 목록으로 그립니다."""
    page_w, page_h = 1400, 1980
    margin_x = 90
    top_first_page = 210
    top_other_page = 120
    staff_line_gap = 16  # 오선 간격(px) -> 반 스텝 = 8px
    half_step = staff_line_gap / 2.0
    treble_bass_gap = 96
    system_height = 410

    beat_sec = 60.0 / max(40.0, score.bpm)
    measure_sec = beat_sec * 4.0  # 4/4 박자 기준
    total_measures = max(4, int(math.ceil(max(score.total_duration_sec, 0.1) / measure_sec)))
    measures_per_page = measures_per_system * systems_per_page
    num_pages = max(1, int(math.ceil(total_measures / measures_per_page)))

    # 모든 활성 트랙의 음표를 오른손(>=60 또는 track 0) / 왼손(<60 또는 track 1+)으로 분류
    treble_notes: list[ScoreNote] = []
    bass_notes: list[ScoreNote] = []
    active = score.active_tracks() or score.tracks
    for idx, tr in enumerate(active):
        for n in tr.notes:
            if len(active) == 1:
                if n.pitch >= 60:
                    treble_notes.append(n)
                else:
                    bass_notes.append(n)
            elif idx == 0:
                treble_notes.append(n)
            else:
                bass_notes.append(n)

    font_title = _load_ui_font(40, bold=True)
    font_sub = _load_ui_font(22, bold=False)
    font_clef = _load_ui_font(30, bold=True)
    font_small = _load_ui_font(18, bold=False)
    font_acc = _load_ui_font(22, bold=True)

    # 기준 온음계 번호: Treble 바닥선 E4 = 4*7+2 = 30, Bass 바닥선 G2 = 2*7+4 = 18
    TREBLE_BOTTOM_DIA = 30
    BASS_BOTTOM_DIA = 18

    pages_png: list[bytes] = []

    for page_idx in range(num_pages):
        img = Image.new("RGB", (page_w, page_h), (255, 255, 255))
        draw = ImageDraw.Draw(img)

        if page_idx == 0:
            title_text = score.title
            bbox = draw.textbbox((0, 0), title_text, font=font_title)
            tw = bbox[2] - bbox[0]
            draw.text(((page_w - tw) / 2, 52), title_text, fill=(15, 23, 42), font=font_title)

            sub_parts = [f"♩ = {score.bpm:.0f} BPM", "4/4 박자"]
            if difficulty_label:
                sub_parts.insert(0, f"난이도: {difficulty_label}")
            sub_text = "   |   ".join(sub_parts)
            sb = draw.textbbox((0, 0), sub_text, font=font_sub)
            draw.text(((page_w - (sb[2] - sb[0])) / 2, 118), sub_text, fill=(71, 85, 105), font=font_sub)

        # 페이지 번호
        pg_txt = f"- {page_idx + 1} / {num_pages} -"
        pb = draw.textbbox((0, 0), pg_txt, font=font_small)
        draw.text(((page_w - (pb[2] - pb[0])) / 2, page_h - 54), pg_txt, fill=(100, 116, 139), font=font_small)

        start_y = top_first_page if page_idx == 0 else top_other_page
        staff_left = margin_x
        staff_right = page_w - margin_x
        clef_pad = 78
        usable_w = staff_right - staff_left - clef_pad
        measure_w = usable_w / measures_per_system

        for sys_idx in range(systems_per_page):
            first_m = page_idx * measures_per_page + sys_idx * measures_per_system
            if first_m >= total_measures:
                break
            m_count = min(measures_per_system, total_measures - first_m)

            treble_top = start_y + sys_idx * system_height
            treble_bottom = treble_top + 4 * staff_line_gap
            bass_top = treble_bottom + treble_bass_gap
            bass_bottom = bass_top + 4 * staff_line_gap

            # 좌측 대괄호 + 마디 번호
            draw.line([(staff_left, treble_top), (staff_left, bass_bottom)], fill=(15, 23, 42), width=3)
            draw.text((staff_left, treble_top - 28), f"{first_m + 1}", fill=(100, 116, 139), font=font_small)

            # 높은음자리표 / 낮은음자리표 오선 5줄
            for i in range(5):
                ty = treble_top + i * staff_line_gap
                by = bass_top + i * staff_line_gap
                draw.line([(staff_left, ty), (staff_right, ty)], fill=(30, 41, 59), width=2)
                draw.line([(staff_left, by), (staff_right, by)], fill=(30, 41, 59), width=2)

            # 음자리표 표시(G / F) 및 4/4 박자표
            draw.text((staff_left + 12, treble_top + 12), "G", fill=(15, 23, 42), font=font_clef)
            draw.text((staff_left + 14, bass_top + 12), "F", fill=(15, 23, 42), font=font_clef)
            if page_idx == 0 and sys_idx == 0:
                draw.text((staff_left + 44, treble_top + 4), "4", fill=(15, 23, 42), font=font_sub)
                draw.text((staff_left + 44, treble_top + 32), "4", fill=(15, 23, 42), font=font_sub)
                draw.text((staff_left + 44, bass_top + 4), "4", fill=(15, 23, 42), font=font_sub)
                draw.text((staff_left + 44, bass_top + 32), "4", fill=(15, 23, 42), font=font_sub)

            # 마디 세로줄
            for m_off in range(1, m_count + 1):
                bx = staff_left + clef_pad + m_off * measure_w
                w_bar = 4 if (first_m + m_off == total_measures) else 2
                draw.line([(bx, treble_top), (bx, bass_bottom)], fill=(15, 23, 42), width=w_bar)

            # 이 시스템 시간 범위에 속하는 음표 그리기
            sys_t0 = first_m * measure_sec
            sys_t1 = (first_m + m_count) * measure_sec

            def _draw_notes_on_staff(notes_list: list[ScoreNote], bottom_y: float, bottom_dia: int) -> None:
                for n in notes_list:
                    if not (sys_t0 <= n.start_sec < sys_t1):
                        continue
                    rel_m = (n.start_sec - sys_t0) / measure_sec
                    x = staff_left + clef_pad + rel_m * measure_w + 14
                    x = min(staff_right - 14, max(staff_left + clef_pad + 10, x))

                    dia, is_sharp = _midi_to_diatonic(n.pitch)
                    step_from_bottom = max(-6, min(14, dia - bottom_dia))
                    ny = bottom_y - step_from_bottom * half_step

                    # 덧줄(Ledger lines)
                    if step_from_bottom < 0:
                        for ls in range(-2, step_from_bottom - 1, -2):
                            ly = bottom_y - ls * half_step
                            draw.line([(x - 13, ly), (x + 13, ly)], fill=(30, 41, 59), width=2)
                    elif step_from_bottom > 8:
                        for ls in range(10, step_from_bottom + 1, 2):
                            ly = bottom_y - ls * half_step
                            draw.line([(x - 13, ly), (x + 13, ly)], fill=(30, 41, 59), width=2)

                    # 임시표(#)
                    if is_sharp:
                        draw.text((x - 22, ny - 13), "#", fill=(15, 23, 42), font=font_acc)

                    # 음가 판단 (박 단위)
                    beats = n.duration_sec / beat_sec
                    is_hollow = beats >= 1.75
                    is_whole = beats >= 3.5

                    rx, ry = 8.5, 6.2
                    if is_hollow:
                        draw.ellipse([x - rx, ny - ry, x + rx, ny + ry], fill=(255, 255, 255), outline=(15, 23, 42), width=2)
                    else:
                        draw.ellipse([x - rx, ny - ry, x + rx, ny + ry], fill=(15, 23, 42), outline=(15, 23, 42))

                    # 음표 기둥(Stem) & 꼬리(Flag)
                    if not is_whole:
                        stem_up = step_from_bottom < 4
                        stem_len = 42
                        if stem_up:
                            sx = x + rx - 1
                            draw.line([(sx, ny), (sx, ny - stem_len)], fill=(15, 23, 42), width=2)
                            if beats < 0.75:
                                draw.line([(sx, ny - stem_len), (sx + 10, ny - stem_len + 12)], fill=(15, 23, 42), width=2)
                            if beats < 0.4:
                                draw.line([(sx, ny - stem_len + 8), (sx + 10, ny - stem_len + 20)], fill=(15, 23, 42), width=2)
                        else:
                            sx = x - rx + 1
                            draw.line([(sx, ny), (sx, ny + stem_len)], fill=(15, 23, 42), width=2)
                            if beats < 0.75:
                                draw.line([(sx, ny + stem_len), (sx + 10, ny + stem_len - 12)], fill=(15, 23, 42), width=2)
                            if beats < 0.4:
                                draw.line([(sx, ny + stem_len - 8), (sx + 10, ny + stem_len - 20)], fill=(15, 23, 42), width=2)

            _draw_notes_on_staff(treble_notes, treble_bottom, TREBLE_BOTTOM_DIA)
            _draw_notes_on_staff(bass_notes, bass_bottom, BASS_BOTTOM_DIA)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        pages_png.append(buf.getvalue())

    return pages_png


def save_sheet_pngs_to_pdf(png_pages: list[bytes], output_pdf: Path | str) -> Path:
    """렌더링된 오선보 PNG 페이지들을 인쇄 가능한 A4 PDF 파일로 저장합니다."""
    if not png_pages:
        raise ValueError("저장할 악보 페이지가 없습니다.")
    out = Path(output_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    try:
        for png in png_pages:
            page = doc.new_page(width=595.0, height=842.0)  # A4
            page.insert_image(fitz.Rect(0, 0, 595.0, 842.0), stream=png, keep_proportion=True)
        doc.save(out, deflate=True, garbage=3)
    finally:
        doc.close()
    return out
