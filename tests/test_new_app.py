"""scripts/new_app.py 테스트."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.new_app import create_app_files, validate_app_name


class NewAppTests(unittest.TestCase):
    def test_validate_app_name_rejects_invalid_names(self) -> None:
        for invalid in ("123app", "my-app", "MyApp", "한글앱", "import"):
            with self.assertRaises(ValueError):
                validate_app_name(invalid)

    def test_create_app_files_cli_and_duplicate_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            created = create_app_files("sample_tool", root=root)
            self.assertEqual(len(created), 3)
            self.assertTrue((root / "apps" / "sample_tool.py").exists())
            self.assertTrue((root / "tests" / "test_sample_tool.py").exists())
            self.assertTrue((root / "scripts" / "run_sample_tool.bat").exists())

            with self.assertRaises(FileExistsError):
                create_app_files("sample_tool", root=root)

    def test_create_app_files_gui_without_bat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            created = create_app_files("mini_window", root=root, gui=True, with_bat=False)
            self.assertEqual(len(created), 2)
            app_code = (root / "apps" / "mini_window.py").read_text(encoding="utf-8")
            self.assertIn("tkinter", app_code)


if __name__ == "__main__":
    unittest.main()

