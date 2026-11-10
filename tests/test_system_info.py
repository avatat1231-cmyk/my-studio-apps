"""샘플 프로그램(system_info) 기본 테스트."""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout

from apps.system_info import collect_system_info, format_system_info, main


class SystemInfoTests(unittest.TestCase):
    def test_collect_system_info_contains_expected_keys(self) -> None:
        info = collect_system_info()
        for key in ("OS", "Python 버전", "작업 폴더", "디스크 여유/전체"):
            self.assertIn(key, info)
            self.assertTrue(info[key])

    def test_format_system_info_renders_all_entries(self) -> None:
        sample = {"OS": "Windows", "Python": "3.12"}
        output = format_system_info(sample)
        self.assertIn("Windows", output)
        self.assertIn("3.12", output)

    def test_main_cli_exits_zero(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main([])
        self.assertEqual(code, 0)
        self.assertIn("현재 컴퓨터 환경 정보", buf.getvalue())


if __name__ == "__main__":
    unittest.main()

