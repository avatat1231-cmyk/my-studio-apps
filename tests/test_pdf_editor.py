"""PDF 편집기(apps.pdf_editor) 핵심 엔진·변환·캡처·OCR·아이콘 단위 테스트."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from apps.pdf_editor.converter import images_to_pdf, pdf_to_images, pdf_to_word
from apps.pdf_editor.engine import PdfDocument, format_page_ranges, parse_page_ranges
from apps.pdf_editor.icon import build_ico_bytes
from apps.pdf_editor.ocr import format_ocr_text, make_searchable_pdf, ocr_pdf_pages


class PageRangeTests(unittest.TestCase):
    def test_parse_page_ranges(self) -> None:
        self.assertEqual(parse_page_ranges("1-3, 5, 8-9", 10), [0, 1, 2, 4, 7, 8])
        self.assertEqual(parse_page_ranges("3-1, 2", 5), [0, 1, 2])
        self.assertEqual(format_page_ranges([0, 1, 2, 4, 7, 8]), "1-3, 5, 8-9")
        with self.assertRaises(ValueError):
            parse_page_ranges("0-2", 5)
        with self.assertRaises(ValueError):
            parse_page_ranges("1-6", 5)


class PdfEngineTests(unittest.TestCase):
    def test_page_ops_and_undo_redo(self) -> None:
        doc = PdfDocument.new_blank()
        try:
            doc.insert_text(0, (72, 100), "Page One 한글 테스트", fontsize=14)
            doc.insert_blank_page(1)
            doc.insert_text(1, (72, 100), "Page Two", fontsize=14)
            self.assertEqual(doc.page_count, 2)

            doc.move_page(0, 1)
            self.assertIn("Page Two", doc.raw[0].get_text())
            self.assertIn("Page One", doc.raw[1].get_text())

            self.assertTrue(doc.undo())
            self.assertIn("Page One", doc.raw[0].get_text())

            self.assertTrue(doc.redo())
            self.assertIn("Page Two", doc.raw[0].get_text())

            doc.rotate_page(0, 90)
            self.assertEqual(doc.raw[0].rotation, 90)

            dup_idx = doc.duplicate_page(0)
            self.assertEqual(dup_idx, 1)
            self.assertEqual(doc.page_count, 3)

            doc.delete_page(2)
            self.assertEqual(doc.page_count, 2)

            # 다중 페이지 일괄 회전 및 삭제 + 단일 Undo 검증
            doc.insert_blank_page(2)
            doc.rotate_pages([0, 2], 90)
            self.assertEqual(doc.raw[0].rotation, 180)
            self.assertEqual(doc.raw[2].rotation, 90)
            doc.delete_pages([0, 2])
            self.assertEqual(doc.page_count, 1)
            self.assertTrue(doc.undo())
            self.assertEqual(doc.page_count, 3)

            # 문자 단위 좌표 추출 검증
            chars = doc.get_text_chars(0)
            self.assertTrue(chars)
            self.assertTrue(doc.page_has_selectable_text(0))
        finally:
            doc.close()

    def test_text_replace_annotations_and_snapshot(self) -> None:
        doc = PdfDocument.new_blank()
        try:
            doc.insert_text(0, (72, 100), "Original Text", fontsize=14)
            hits = doc.search_text("Original")
            self.assertIn(0, hits)

            blocks = doc.get_text_blocks(0)
            self.assertTrue(blocks)
            doc.replace_text_in_rect(0, blocks[0].bbox, "Updated 텍스트", fontsize=14)
            self.assertIn("Updated", doc.raw[0].get_text())

            # 주석/도형/펜/지우개
            doc.add_markup(0, (70, 90, 200, 115), kind="highlight")
            doc.add_markup(0, (70, 120, 200, 135), kind="underline")
            doc.add_markup(0, (70, 140, 200, 155), kind="strikeout")
            doc.add_sticky_note(0, (250, 100), "검토 필요")
            doc.add_shape(0, "rect", (60, 180), (180, 240))
            doc.add_shape(0, "oval", (200, 180), (300, 240))
            doc.add_shape(0, "arrow", (60, 260), (200, 300))
            doc.add_ink(0, [[(60, 320), (120, 340), (180, 320)]])
            annots_before = len(list(doc.raw[0].annots()))
            self.assertGreaterEqual(annots_before, 8)
            self.assertTrue(doc.delete_annot_at(0, (120, 210)))
            self.assertEqual(len(list(doc.raw[0].annots())), annots_before - 1)

            # 영역 스크린샷 (고해상도 PNG)
            png = doc.capture_region_png(0, (50, 50, 250, 150), dpi=200)
            img = Image.open(io.BytesIO(png))
            self.assertGreater(img.width, 400)
            self.assertGreater(img.height, 200)

            # 단일 페이지 PNG / JPG 그림 저장 검증
            with tempfile.TemporaryDirectory() as img_td:
                out_png = doc.save_page_as_image(0, Path(img_td) / "p1.png", fmt="png", dpi=150)
                out_jpg = doc.save_page_as_image(0, Path(img_td) / "p1.jpg", fmt="jpg", dpi=150)
                self.assertTrue(out_png.exists())
                self.assertTrue(out_jpg.exists())
                with Image.open(out_png) as im_p, Image.open(out_jpg) as im_j:
                    self.assertEqual(im_p.format, "PNG")
                    self.assertEqual(im_j.format, "JPEG")
        finally:
            doc.close()

    def test_recent_files_persistence(self) -> None:
        from apps.pdf_editor.app import (
            clear_recent_files,
            load_recent_files,
            record_recent_file,
            remove_recent_file,
        )

        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "settings.ini"
            f1 = Path(td) / "first.pdf"
            f2 = Path(td) / "second.pdf"
            self.assertEqual(load_recent_files(cfg), [])
            record_recent_file(f1, cfg)
            record_recent_file(f2, cfg)
            record_recent_file(f1, cfg)  # 중복 시 맨 앞으로 이동
            items = load_recent_files(cfg)
            self.assertEqual(len(items), 2)
            self.assertTrue(items[0].endswith("first.pdf"))
            remove_recent_file(f1, cfg)
            self.assertEqual(len(load_recent_files(cfg)), 1)
            clear_recent_files(cfg)
            self.assertEqual(load_recent_files(cfg), [])

    def test_merge_split_watermark_security_and_converters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = root / "a.pdf"
            p2 = root / "b.pdf"

            d1 = PdfDocument.new_blank()
            d1.insert_text(0, (72, 100), "Document A", fontsize=16)
            d1.save(p1)
            d1.close()

            d2 = PdfDocument.new_blank()
            d2.insert_text(0, (72, 100), "Document B", fontsize=16)
            d2.save(p2)
            d2.close()

            merged_path = root / "merged.pdf"
            PdfDocument.merge_files([p1, p2], merged_path)
            dm = PdfDocument.open(merged_path)
            try:
                self.assertEqual(dm.page_count, 2)
                dm.add_watermark("CONFIDENTIAL", opacity=0.3)

                # 분할 저장
                split_files = dm.split_all_pages(root / "split")
                self.assertEqual(len(split_files), 2)

                # 암호화 저장 및 재오픈
                sec_path = root / "secured.pdf"
                dm.save(sec_path, user_password="secret", owner_password="owner")
            finally:
                dm.close()

            with self.assertRaises(PermissionError):
                PdfDocument.open(sec_path)
            d_open = PdfDocument.open(sec_path, password="secret")
            try:
                self.assertEqual(d_open.page_count, 2)
                dec_path = root / "decrypted.pdf"
                d_open.save(dec_path, remove_encryption=True)
            finally:
                d_open.close()

            d_dec = PdfDocument.open(dec_path)
            try:
                self.assertFalse(d_dec.is_encrypted)
            finally:
                d_dec.close()

            # PDF <-> 이미지 변환
            imgs = pdf_to_images(merged_path, root / "imgs", fmt="png", dpi=120)
            self.assertEqual(len(imgs), 2)
            rebuilt = images_to_pdf(imgs, root / "from_imgs.pdf")
            self.assertTrue(rebuilt.exists())

            # PDF -> Word(.docx) 변환
            docx_out = pdf_to_word(p1, root / "a.docx")
            self.assertTrue(docx_out.exists())
            self.assertGreater(docx_out.stat().st_size, 0)

    def test_ocr_and_searchable_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 텍스트를 이미지로 구워서 스캔본 PDF처럼 생성
            src = PdfDocument.new_blank()
            src.insert_text(0, (80, 140), "HELLO PDF OCR 2026", fontsize=28)
            raw_pdf = root / "raw.pdf"
            src.save(raw_pdf)
            src.close()

            imgs = pdf_to_images(raw_pdf, root / "scan_img", fmt="png", dpi=180)
            scan_pdf = images_to_pdf(imgs, root / "scanned.pdf")

            res = ocr_pdf_pages(scan_pdf, dpi=180)
            formatted = format_ocr_text(res)
            self.assertIn("2026", formatted)

            searchable = make_searchable_pdf(scan_pdf, root / "searchable.pdf", dpi=180)
            self.assertTrue(searchable.exists())
            d_s = PdfDocument.open(searchable)
            try:
                self.assertIn("2026", d_s.raw[0].get_text())
            finally:
                d_s.close()

            # 열린 문서에 직접 OCR 텍스트 레이어 입히기(인플레이스) 검증
            d_scan = PdfDocument.open(scan_pdf)
            try:
                self.assertFalse(d_scan.page_has_selectable_text(0))
                added = d_scan.apply_ocr_text_layer([0], dpi=180)
                self.assertGreater(added, 0)
                self.assertTrue(d_scan.page_has_selectable_text(0))
                self.assertIn("2026", d_scan.raw[0].get_text())
            finally:
                d_scan.close()

    def test_icon_bytes(self) -> None:
        data = build_ico_bytes((16, 32))
        self.assertTrue(data.startswith(b"\x00\x00\x01\x00\x02\x00"))

    def test_print_document_to_pdf_printer(self) -> None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtPrintSupport import QPrinter
        from PySide6.QtWidgets import QApplication

        from apps.pdf_editor.printer import (
            AcrobatPrintDialog,
            load_pinned_printer,
            print_document_to_printer,
            render_print_preview_pixmap,
            resolve_print_pages,
            save_pinned_printer,
        )

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)

        # 고정 프린터 저장/불러오기 왕복 검증 (임시 설정 파일 사용)
        with tempfile.TemporaryDirectory() as cfg_td:
            cfg = Path(cfg_td) / "settings.ini"
            self.assertEqual(load_pinned_printer(cfg), "")
            save_pinned_printer("My Office Printer", cfg)
            self.assertEqual(load_pinned_printer(cfg), "My Office Printer")
            save_pinned_printer("", cfg)
            self.assertEqual(load_pinned_printer(cfg), "")

        doc = PdfDocument.new_blank()
        try:
            doc.insert_text(0, (72, 100), "Print Test Page 1", fontsize=16)
            doc.insert_blank_page(1)
            doc.insert_text(1, (72, 100), "Print Test Page 2", fontsize=16)

            # 미리보기 생성(확대/축소 비율 포함) 및 다중 선택 페이지 인쇄 대화상자 초기화 확인
            pix = render_print_preview_pixmap(
                doc, 0, orientation_mode="landscape", scale_mode="custom", custom_scale_pct=75.0, grayscale=True
            )
            self.assertFalse(pix.isNull())
            dlg = AcrobatPrintDialog(doc, current_page=1, selected_pages=[0, 1])
            self.assertIsNotNone(dlg.preview_label.pixmap())
            self.assertTrue(dlg.radio_custom.isChecked())
            self.assertEqual(dlg.range_input.text(), "1-2")
            dlg._apply_scale_preset(125)
            self.assertEqual(dlg.scale_combo.currentData(), "custom")
            self.assertEqual(dlg.scale_pct_spin.value(), 125)
            dlg.close()

            # Win32 GDI 배율 계산 및 DEVMODEW 요약 단위 검증
            from apps.pdf_editor.win_printer import compute_draw_rect, summarize_devmode

            _, _, w100, h100 = compute_draw_rect(595, 842, 1000, 1414, 2480, 3508, 300, 300, scale_mode="actual")
            _, _, w50, h50 = compute_draw_rect(
                595, 842, 1000, 1414, 2480, 3508, 300, 300, scale_mode="custom", custom_scale_pct=50.0
            )
            self.assertAlmostEqual(w50, w100 * 0.5, delta=1.0)
            self.assertAlmostEqual(h50, h100 * 0.5, delta=1.0)
            self.assertFalse(summarize_devmode(b"short")["valid"])

            with tempfile.TemporaryDirectory() as td:
                out_pdf = Path(td) / "printed.pdf"
                printer = QPrinter(QPrinter.PrinterMode.HighResolution)
                printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
                printer.setOutputFileName(str(out_pdf))

                printer.setPrintRange(QPrinter.PrintRange.CurrentPage)
                self.assertEqual(resolve_print_pages(printer, 2, 1), [1])
                printer.setPrintRange(QPrinter.PrintRange.AllPages)
                pages = resolve_print_pages(printer, 2, 0)
                self.assertEqual(pages, [0, 1])

                printed = print_document_to_printer(
                    doc, printer, pages, dpi=150, scale_mode="custom", custom_scale_pct=85.0, grayscale=True
                )
                self.assertEqual(printed, 2)
                self.assertTrue(out_pdf.exists())
                self.assertGreater(out_pdf.stat().st_size, 0)
        finally:
            doc.close()

    def test_view_layout_modes_and_fit_page(self) -> None:
        from apps.pdf_editor.app import PdfEditorWindow
        from apps.pdf_editor.canvas import compute_spread_pages, step_spread_page

        # 1) 한쪽 보기
        self.assertEqual(compute_spread_pages(0, 5, "single"), [0])
        self.assertEqual(step_spread_page(0, 5, "single", 1), 1)

        # 2) 두쪽 보기 (1쪽|2쪽, 3쪽|4쪽, 5쪽|빈)
        self.assertEqual(compute_spread_pages(0, 5, "two_up"), [0, 1])
        self.assertEqual(compute_spread_pages(1, 5, "two_up"), [0, 1])
        self.assertEqual(compute_spread_pages(2, 5, "two_up"), [2, 3])
        self.assertEqual(compute_spread_pages(4, 5, "two_up"), [4, None])
        self.assertEqual(step_spread_page(0, 5, "two_up", 1), 2)
        self.assertEqual(step_spread_page(2, 5, "two_up", -1), 0)

        # 3) 맞쪽 보기 (책 제본: 표지 1쪽은 오른쪽 [None, 0], 이후 2쪽|3쪽 -> [1, 2], 4쪽|5쪽 -> [3, 4])
        self.assertEqual(compute_spread_pages(0, 5, "facing"), [None, 0])
        self.assertEqual(compute_spread_pages(1, 5, "facing"), [1, 2])
        self.assertEqual(compute_spread_pages(2, 5, "facing"), [1, 2])
        self.assertEqual(compute_spread_pages(3, 5, "facing"), [3, 4])
        self.assertEqual(step_spread_page(0, 5, "facing", 1), 1)
        self.assertEqual(step_spread_page(1, 5, "facing", 1), 3)
        self.assertEqual(step_spread_page(1, 5, "facing", -1), 0)

        # 4) GUI 오프스크린에서 쪽 맞춤 / 두쪽 / 맞쪽 전환 검증
        import os
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication

        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            cfg_p = Path(td) / "settings.ini"
            with patch("apps.pdf_editor.app._recent_settings_path", return_value=cfg_p):
                win = PdfEditorWindow()
                pdf_p = Path(td) / "book.pdf"
                d = PdfDocument.new_blank()
                for i in range(4):
                    if i > 0:
                        d.insert_blank_page(i)
                    d.insert_text(i, (72, 100), f"Page {i + 1}", fontsize=18)
                d.save(pdf_p)
                d.close()

                win.open_pdf(pdf_p)
                try:
                    win._set_view_layout("two_up")
                    self.assertFalse(win.canvas_right.isHidden())
                    self.assertEqual(win.canvas._page_index, 0)
                    self.assertEqual(win.canvas_right._page_index, 1)

                    win._set_view_layout("facing")
                    self.assertTrue(win.canvas._is_blank_spacer)
                    self.assertEqual(win.canvas_right._page_index, 0)

                    win._step_page(1)
                    self.assertFalse(win.canvas._is_blank_spacer)
                    self.assertEqual(win.canvas._page_index, 1)
                    self.assertEqual(win.canvas_right._page_index, 2)

                    win._fit_page()
                    self.assertGreater(win.zoom, 0.2)
                    win._fit_width()
                    self.assertGreater(win.zoom, 0.2)
                finally:
                    if win.doc is not None:
                        win.doc.close()
                    win.close()

    def test_system_fonts_and_old_hangul_conversion(self) -> None:
        from apps.pdf_editor.engine import list_system_fonts

        fonts = list_system_fonts()
        self.assertGreater(len(fonts), 0)
        old_fonts = [f for f in fonts if f.get("old_hangul")]
        self.assertGreater(len(old_fonts), 0)
        picked_font = Path(str(old_fonts[0]["path"]))

        doc = PdfDocument.new_blank()
        try:
            # 중세국어(아래아) 포함 텍스트 삽입 후 선택 글꼴로 일괄/부분 변환 검증
            sample = "나랏말\u110a\u119e미"
            doc.insert_text(0, (72, 120), sample, fontsize=18)
            doc.insert_text(0, (72, 260), "일반 현대국어 줄", fontsize=14)

            cnt_region = doc.convert_font_in_pages(
                picked_font,
                page_indices=[0],
                rect=(50, 90, 300, 150),
                only_old_hangul=True,
            )
            self.assertEqual(cnt_region, 1)
            self.assertIn("나랏말", doc.raw[0].get_text())

            cnt_all = doc.convert_font_in_pages(picked_font, page_indices=[0], only_old_hangul=False)
            self.assertGreaterEqual(cnt_all, 2)
        finally:
            doc.close()


if __name__ == "__main__":
    unittest.main()
