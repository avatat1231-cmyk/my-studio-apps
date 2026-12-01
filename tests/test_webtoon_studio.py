"""Webtoon Studio (apps.webtoon_studio) 단위 테스트."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageDraw

from apps.webtoon_studio.ai_engine import generate_stage_artwork, plan_webtoon_project
from apps.webtoon_studio.icon import build_ico_bytes
from apps.webtoon_studio.models import STAGE_ORDER, SfxItem, SpeechBubble, WebtoonProject
from apps.webtoon_studio.stylizer import (
    apply_webtoon_effects,
    export_slides_16_9,
    export_vertical_scroll_png,
    export_webtoon_pdf,
    make_clean_lineart,
    make_conti_layout,
    make_rough_sketch,
    make_webtoon_color,
    render_panel_with_overlays,
)


def _make_sample_photo(path: Path) -> Path:
    img = Image.new("RGB", (640, 480), (140, 185, 235))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 300, 640, 480], fill=(90, 150, 95))
    draw.ellipse([240, 110, 400, 270], fill=(245, 205, 175), outline=(45, 35, 30), width=4)
    draw.rectangle([220, 270, 420, 450], fill=(60, 85, 160), outline=(30, 35, 55), width=4)
    img.save(str(path), format="PNG")
    return path


class WebtoonStudioTests(unittest.TestCase):
    def test_icon_and_project_roundtrip(self) -> None:
        ico = build_ico_bytes((16, 32))
        self.assertTrue(ico.startswith(b"\x00\x00\x01\x00\x02\x00"))

        novel = (
            '비 내리는 종로 거리에 구보가 멈춰 섰다. "오늘도 어디로 가야 할지 모르겠군."\n'
            '전차 창밖으로 스쳐 가는 사람들의 얼굴을 바라보았다. "행복이란 대체 무엇일까?"'
        )
        proj = plan_webtoon_project(
            novel,
            input_mode="novel",
            art_style="literature_watercolor",
            aspect_preset="webtoon_vertical",
            panel_count=4,
            engine_mode="local_fast",
        )
        self.assertGreaterEqual(len(proj.panels), 2)
        self.assertTrue(any(b.text for p in proj.panels for b in p.bubbles))

        with tempfile.TemporaryDirectory() as td:
            saved = proj.save(Path(td) / "demo.wtproj.json")
            loaded = WebtoonProject.load(saved)
            self.assertEqual(loaded.title, proj.title)
            self.assertEqual(len(loaded.panels), len(proj.panels))
            self.assertEqual(loaded.art_style, "literature_watercolor")

    def test_photo_to_webtoon_four_stages_and_effects(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            photo = _make_sample_photo(root / "sample.png")
            src_img = Image.open(photo)

            for fn in (make_conti_layout, make_rough_sketch, make_clean_lineart, make_webtoon_color):
                res = fn(src_img, (360, 640))
                self.assertEqual(res.size, (360, 640))
                self.assertGreater(float(np.std(np.array(res))), 1.0)

            colored = make_webtoon_color(src_img, (360, 640), art_style="korean_webtoon")
            for eff in ("speed_lines", "vignette", "sunset_warm", "night_dramatic", "halftone"):
                out = apply_webtoon_effects(colored, eff)
                self.assertEqual(out.size, (360, 640))

            # 화풍 무드보드 색감 이식 테스트
            from apps.webtoon_studio.stylizer import apply_moodboard_color_transfer

            mood_img = Image.new("RGB", (200, 200), (240, 150, 80))
            mood_path = root / "mood.png"
            mood_img.save(str(mood_path), format="PNG")
            transferred = apply_moodboard_color_transfer(colored, mood_path, strength=0.6)
            self.assertEqual(transferred.size, (360, 640))

    def test_full_local_pipeline_bubbles_sfx_and_exports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            photo = _make_sample_photo(root / "photo.png")
            proj = plan_webtoon_project(
                "조선시대 시인이 달빛 아래에서 편지를 쓰는 장면",
                input_mode="concept",
                art_style="traditional_ink",
                aspect_preset="youtube_16_9",
                panel_count=2,
                engine_mode="local_fast",
            )
            proj.source_image_path = str(photo)

            for p in proj.panels:
                for st in STAGE_ORDER:
                    out_p = root / f"p{p.index}_{st}.png"
                    generate_stage_artwork(
                        st,
                        p.visual_prompt,
                        out_p,
                        art_style=proj.art_style,
                        target_size=(640, 360),
                        engine_mode="local_fast",
                        title=p.title,
                        scene_desc=p.scene_desc,
                        source_image=photo if p.index == 1 else None,
                    )
                    self.assertTrue(out_p.exists())
                    p.set_stage_path(st, str(out_p))
                p.effect_preset = "vignette"
                p.bubbles = [SpeechBubble(text="달빛이 참 밝구나.", style="normal", x_pct=0.5, y_pct=0.2)]
                p.sfx_items = [SfxItem(text="스르륵", x_pct=0.8, y_pct=0.8)]

            rendered = render_panel_with_overlays(proj.panels[0], target_size=(640, 360))
            self.assertEqual(rendered.size, (640, 360))

            # 1) 세로 스크롤 합본 PNG
            scroll_png = export_vertical_scroll_png(proj.panels, root / "scroll.png", target_width=600, target_size=(640, 360))
            self.assertTrue(scroll_png.exists())
            self.assertGreater(Image.open(scroll_png).height, 600)

            # 2) 16:9 유튜브 슬라이드 세트
            slides = export_slides_16_9(proj.panels, root / "slides", slide_size=(1280, 720), target_size=(640, 360))
            self.assertEqual(len(slides), 2)
            self.assertEqual(Image.open(slides[0]).size, (1280, 720))

            # 3) PDF 문서 내보내기
            pdf_path = export_webtoon_pdf(proj.panels, root / "webtoon.pdf", target_size=(640, 360))
            self.assertTrue(pdf_path.exists())
            doc = pymupdf.open(str(pdf_path))
            self.assertEqual(len(doc), 2)
            doc.close()

    def test_pipeline_timeline_progress_and_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = plan_webtoon_project(
                "주인공이 빗속을 걷다 오래된 편지를 줍는다. 그리고 편지를 열어본다.",
                input_mode="novel",
                art_style="korean_webtoon",
                aspect_preset="webtoon_vertical",
                panel_count=2,
                engine_mode="local_fast",
            )
            # 스토리 기획 완료 상태 → 다음 추천은 디자인 또는 콘티
            steps = proj.compute_pipeline_progress()
            self.assertEqual(steps[0]["status"], "done")
            self.assertEqual(steps[2]["status"], "pending")

            # 캐릭터 시트 + 컷 1 콘티만 완료 → 콘티 진행 중(1/2컷), 다음 추천은 콘티 컷 2
            char_img = _make_sample_photo(root / "char.png")
            bg_img = _make_sample_photo(root / "bg.png")
            proj.characters[0].image_path = str(char_img)
            proj.backgrounds[0].image_path = str(bg_img)
            p1_conti = _make_sample_photo(root / "p1_conti.png")
            proj.panels[0].conti_path = str(p1_conti)

            steps2 = proj.compute_pipeline_progress()
            self.assertEqual(steps2[1]["status"], "done")
            self.assertEqual(steps2[2]["status"], "in_progress")
            rec = proj.recommend_next_step()
            self.assertEqual(rec["step"]["key"], "conti")
            self.assertEqual(rec["step"]["first_pending_panel"], 1)

            # 체크포인트 중간 저장 및 복원 검증
            ckpt = proj.save_checkpoint(root / "ckpts", "conti", note="컷 1 콘티 완료")
            self.assertTrue(ckpt.exists())
            restored = WebtoonProject.load(ckpt)
            self.assertEqual(len(restored.timeline), 1)
            self.assertEqual(restored.timeline[0].step_key, "conti")
            self.assertEqual(restored.timeline[0].snapshot_path, str(ckpt))

    def test_story_document_readers_md_hwpx_docx_and_hwp_decoder(self) -> None:
        import zipfile

        from apps.webtoon_studio.doc_reader import _decode_hwp_para_text, load_story_document

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1) Markdown (.md)
            md_path = root / "novel.md"
            md_path.write_text("# 제1장\n\n> **비 내리는 밤**, 주인공이 *편지*를 열었다.", encoding="utf-8")
            md_txt = load_story_document(md_path)
            self.assertIn("제1장", md_txt)
            self.assertIn("비 내리는 밤, 주인공이 편지를 열었다.", md_txt)

            # 2) HWPX (.hwpx)
            hwpx_path = root / "sample.hwpx"
            sec_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
                'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">'
                "<hp:p><hp:run><hp:t>구보는 전차에 올랐다.</hp:t></hp:run></hp:p>"
                "<hp:p><hp:run><hp:t>행복이란 무엇인가?</hp:t></hp:run></hp:p>"
                "</hs:sec>"
            )
            with zipfile.ZipFile(hwpx_path, "w") as zf:
                zf.writestr("Contents/section0.xml", sec_xml.encode("utf-8"))
            hwpx_txt = load_story_document(hwpx_path)
            self.assertIn("구보는 전차에 올랐다.", hwpx_txt)
            self.assertIn("행복이란 무엇인가?", hwpx_txt)

            # 3) DOCX (.docx)
            docx_path = root / "sample.docx"
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>소설가의 일</w:t></w:r></w:p></w:body></w:document>"
            )
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
            self.assertEqual(load_story_document(docx_path), "소설가의 일")

            # 4) HWP 5.0 PARA_TEXT 바이너리 디코더 검증
            raw_hwp = "사랑손님과 어머니".encode("utf-16le")
            self.assertEqual(_decode_hwp_para_text(raw_hwp), "사랑손님과 어머니")

            # 5) PDF (.pdf) 텍스트 추출 검증
            pdf_path = root / "novel.pdf"
            doc = pymupdf.open()
            p1 = doc.new_page()
            p1.insert_text((72, 72), "Chapter 1: Morning in Seoul")
            p2 = doc.new_page()
            p2.insert_text((72, 72), "Chapter 2: The Red Warning")
            doc.save(str(pdf_path))
            doc.close()
            pdf_txt = load_story_document(pdf_path)
            self.assertIn("Morning in Seoul", pdf_txt)
            self.assertIn("The Red Warning", pdf_txt)

    def test_section_partitioning_and_split_vertical_export(self) -> None:
        from apps.webtoon_studio.stylizer import export_vertical_scroll_by_sections

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = plan_webtoon_project(
                "\n".join(f"장면 {i}의 이야기입니다." for i in range(1, 25)),
                input_mode="novel",
                art_style="korean_webtoon",
                aspect_preset="webtoon_vertical",
                panel_count=24,
                engine_mode="local_fast",
            )
            secs4 = proj.get_sections(4)
            self.assertEqual(len(secs4), 4)
            self.assertEqual(sum(len(s["panels"]) for s in secs4), 24)
            self.assertEqual(len(secs4[0]["panels"]), 6)

            secs6 = proj.get_sections(6)
            self.assertEqual(len(secs6), 6)
            self.assertEqual(len(secs6[0]["panels"]), 4)

            saved = export_vertical_scroll_by_sections(secs4, root / "out", title="테스트웹툰", target_width=400, target_size=(360, 640))
            self.assertEqual(len(saved), 4)
            for p in saved:
                self.assertTrue(p.exists())

    def test_metadata_stripping_gender_lock_and_modern_scene_prompt(self) -> None:
        from apps.webtoon_studio.ai_engine import build_local_webtoon_prompt
        from apps.webtoon_studio.doc_reader import strip_novel_metadata_header

        raw = (
            "# [Arc 01] Ep 01\n"
            "작품명: 초지능 AI가 사주를 봐줌\n"
            "회차: 제 1 화\n"
            "장르: 현대 판타지\n"
            "글자수: 5879자\n"
            "---\n"
            "오전 6시 20분, 반지하 방에서 눈을 떴다."
        )
        body = strip_novel_metadata_header(raw)
        self.assertTrue(body.startswith("오전 6시 20분"))
        self.assertNotIn("작품명:", body)

        prompt, neg = build_local_webtoon_prompt(
            "화장실 세면대 거울 앞에서 칫솔을 입에 물고 양치질한다.",
            art_style="action_fantasy",
            character_gender="male",
        )
        self.assertIn("1boy", prompt)
        self.assertIn("toothbrush", prompt)
        self.assertIn("bathroom", prompt)
        self.assertIn("1girl", neg)
        self.assertIn("fantasy armor", neg)

    def test_80s_manga_pdf_layout_and_auto_character_extraction(self) -> None:
        from apps.webtoon_studio.ai_engine import extract_characters_from_korean_novel

        sample_novel = (
            "[최동훈 과장]: \"강 대리, 오늘 8시 10분까지 로비로 튀어와.\"\n"
            "너의 이름은 강민수. 병오 일주 양인격.\n"
            "프로젝트 오라클이 스마트폰에 경고를 띄웠다."
        )
        chars = extract_characters_from_korean_novel(sample_novel)
        names = [c.name for c in chars]
        self.assertIn("강민수", names)
        self.assertIn("최동훈", names)
        self.assertIn("오라클", names)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = plan_webtoon_project(
                "\n".join(f"장면 {i}입니다." for i in range(1, 7)),
                input_mode="novel",
                art_style="korean_webtoon",
                aspect_preset="manga_print_80s",
                panel_count=6,
                engine_mode="local_fast",
            )
            pdf_80s = export_webtoon_pdf(
                proj.panels,
                root / "manga80s.pdf",
                target_size=proj.target_size(),
                manga_80s_layout=True,
                title="80년대 만화책 테스트",
            )
            self.assertTrue(pdf_80s.exists())
            doc = pymupdf.open(str(pdf_80s))
            # 6컷 -> 페이지당 4컷 조판이므로 정확히 2페이지 A4
            self.assertEqual(len(doc), 2)
            doc.close()

            # 컬러 / 흑백 그레이스케일 / 순수 흑백 잉크 출력 및 특정 단계(선화) 전용 렌더링 검증
            from apps.webtoon_studio.stylizer import apply_color_mode

            sample_color = _make_sample_photo(root / "c.png")
            im_c = Image.open(sample_color)
            im_gray = apply_color_mode(im_c, "grayscale")
            arr_g = np.array(im_gray)
            self.assertTrue(np.array_equal(arr_g[:, :, 0], arr_g[:, :, 1]))
            self.assertTrue(np.array_equal(arr_g[:, :, 1], arr_g[:, :, 2]))

            im_bw = apply_color_mode(im_c, "bw_ink")
            uniq_vals = set(np.unique(np.array(im_bw)).tolist())
            self.assertTrue(uniq_vals.issubset({0, 255}))

            proj.panels[0].lineart_path = str(sample_color)
            bw_panel = render_panel_with_overlays(
                proj.panels[0],
                target_size=(360, 480),
                stage_override="lineart",
                color_mode="grayscale",
            )
            arr_bp = np.array(bw_panel)
            self.assertTrue(np.array_equal(arr_bp[:, :, 0], arr_bp[:, :, 2]))

    def test_series_bible_multi_episode_inheritance_and_omnibus_pdf(self) -> None:
        from apps.webtoon_studio.series import (
            create_next_episode,
            create_series_from_project,
            export_series_omnibus_pdf,
            list_series_episodes,
            sync_project_to_bible,
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            char_sheet = _make_sample_photo(root / "minsoo_sheet.png")
            ep1 = plan_webtoon_project(
                "오전 6시 20분, 강민수 대리가 반지하 방에서 눈을 떴다.",
                input_mode="novel",
                art_style="korean_webtoon",
                aspect_preset="manga_print_80s",
                panel_count=2,
                engine_mode="local_fast",
            )
            ep1.characters[0].name = "강민수"
            ep1.characters[0].gender = "male"
            ep1.characters[0].image_path = str(char_sheet)

            bible, sdir, saved_ep1, ep1_path = create_series_from_project(
                "초지능 AI가 사주를 봐줌",
                ep1,
                root_dir=root / "series",
            )
            self.assertEqual(bible.series_title, "초지능 AI가 사주를 봐줌")
            self.assertTrue(ep1_path.exists())

            # 제2화 자동 생성 -> 제1화의 마스터 캐릭터 시트(얼굴 고정 포함)·규격·화풍 100% 상속 검증
            ep2, ep2_path = create_next_episode(sdir)
            self.assertEqual(ep2.episode_number, 2)
            self.assertEqual(ep2.aspect_preset, "manga_print_80s")
            self.assertEqual(ep2.characters[0].name, "강민수")
            self.assertEqual(ep2.characters[0].image_path, str(char_sheet))

            # 제2화에 새 인물 추가 후 마스터 동기화 -> 제3화에서 자동 상속 검증
            from apps.webtoon_studio.models import CharacterSheet

            ep2.characters.append(CharacterSheet(name="서연우", role="조연", gender="female"))
            ep2.panels = ep1.panels
            ep2.save(ep2_path)
            sync_project_to_bible(ep2, sdir)

            ep3, _ep3_path = create_next_episode(sdir)
            self.assertIn("서연우", [c.name for c in ep3.characters])

            eps = list_series_episodes(sdir)
            self.assertEqual(len(eps), 3)

            # 제1화 + 제2화 단행본 합본 PDF 내보내기 (총 4컷 -> 80년대 4컷/페이지 = 1페이지 A4)
            omni_pdf = export_series_omnibus_pdf(
                [ep1_path, ep2_path],
                root / "omnibus_vol1.pdf",
                title="초지능 AI가 사주를 봐줌 1권",
                manga_80s_layout=True,
                color_mode="grayscale",
            )
            self.assertTrue(omni_pdf.exists())
            doc = pymupdf.open(str(omni_pdf))
            self.assertEqual(len(doc), 1)
            doc.close()

    def test_historical_ming_era_detection_and_modern_blocking(self) -> None:
        from apps.webtoon_studio.ai_engine import (
            build_local_webtoon_prompt,
            clean_novel_text,
            detect_story_era,
            extract_characters_from_korean_novel,
        )

        raw = (
            "K.〈설홍전〉현대어역\n"
            "대명 희종황제 시절, 금능 땅에 설회분이라하는 사람이 있어 옥포동 죽림촌에 한간 초옥을 지어 글공부를 일삼아 지냈다.\n"
            "부인이 처사를 위로하며 쌍용사 삼불 앞에 빌어 보사이다 하니, 노승이 나와 합장 배례하였다.\n"
            "1) 선영향화先坐香火 : 조상들의 묘소를 돌보며 제사를 모심.\n"
            "II〈설홍전〉현대어역 31\n"
        )
        cleaned = clean_novel_text(raw)
        self.assertNotIn("현대어역 31", cleaned)
        self.assertNotIn("조상들의 묘소를 돌보며", cleaned)

        era = detect_story_era(cleaned)
        self.assertEqual(era["key"], "historical_ming")

        chars = extract_characters_from_korean_novel(cleaned)
        names = [c.name for c in chars]
        self.assertIn("설회분", names)
        self.assertIn("Ming dynasty", chars[0].appearance)
        self.assertNotIn("necktie", chars[0].appearance.lower())

        prompt, neg = build_local_webtoon_prompt(
            cleaned,
            art_style="korean_webtoon",
            character_desc=chars[0].appearance,
            character_gender="male",
            era_setting=era["key"],
            context_text=cleaned,
        )
        self.assertIn("Ming dynasty", prompt)
        self.assertNotIn("modern Korean apartment", prompt)
        for modern_kw in ("suit", "necktie", "smartphone", "skyscraper", "car"):
            self.assertIn(modern_kw, neg)

    def test_long_novel_auto_episode_splitting_and_series_creation(self) -> None:
        from apps.webtoon_studio.series import (
            create_series_from_long_novel,
            list_series_episodes,
            split_novel_text_into_episodes,
        )

        # 약 11,000자 분량의 명나라 고전 장편 모의 원고
        para = (
            "대명 희종황제 시절 금능 땅에 설회분 처사가 부인과 함께 초옥에서 지내며 "
            "쌍용사 노승을 찾아가 축원하니 밤꿈에 신선이 학을 타고 내려와 말씀하기를 귀한 자식을 얻으리라 하였다.\n\n"
        )
        long_text = para * 110  # ~11,000자

        eps = split_novel_text_into_episodes(long_text, chars_per_episode=3500, max_panels_per_episode=30)
        self.assertGreaterEqual(len(eps), 3)
        self.assertTrue(all(6 <= e["recommended_panels"] <= 30 for e in eps))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bible, sdir, ep_paths, summary = create_series_from_long_novel(
                "설홍전",
                long_text,
                art_style="traditional_ink",
                aspect_preset="manga_print_80s",
                era_setting="auto",
                chars_per_episode=3500,
                max_panels_per_episode=20,
                root_dir=root / "series",
            )
            self.assertEqual(bible.era_setting, "historical_ming")
            self.assertEqual(summary["era_key"], "historical_ming")
            self.assertGreaterEqual(len(ep_paths), 3)

            listed = list_series_episodes(sdir)
            self.assertEqual(len(listed), len(ep_paths))
            ep1 = WebtoonProject.load(ep_paths[0])
            self.assertEqual(ep1.era_setting, "historical_ming")
            self.assertGreaterEqual(len(ep1.panels), 6)
            self.assertIn("Ming dynasty", ep1.panels[0].visual_prompt)

    def test_recent_files_and_folders_tracking(self) -> None:
        from unittest.mock import patch

        from apps.webtoon_studio.ai_engine import record_recent_entry

        settings = {"recent_files": [], "recent_folders": []}
        with patch("apps.webtoon_studio.ai_engine.save_studio_settings"):
            record_recent_entry(settings, file_path=r"C:\work\series_a\ep_001.wtproj.json")
            record_recent_entry(settings, file_path=r"C:\work\series_b\ep_002.wtproj.json")
            record_recent_entry(settings, file_path=r"C:\work\series_a\ep_001.wtproj.json")

        self.assertEqual(len(settings["recent_files"]), 2)
        self.assertTrue(settings["recent_files"][0].endswith("ep_001.wtproj.json"))
        self.assertEqual(len(settings["recent_folders"]), 2)
        self.assertTrue(settings["recent_folders"][0].endswith("series_a"))


if __name__ == "__main__":
    unittest.main()
