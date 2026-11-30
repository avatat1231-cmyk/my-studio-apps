"""MP3 플레이어 재생목록 및 앱 동작 테스트."""

from __future__ import annotations

import random
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from apps.mp3_player.app import Mp3PlayerApp
from apps.mp3_player.icon import build_ico_bytes, ensure_icon
from apps.mp3_player.player_engine import PlaybackStatus
from apps.mp3_player.playlist import PlaylistManager, format_ms
from scripts.create_shortcut import create_mp3_shortcut


class FakeAudioBackend:
    """실제 오디오 장치 없이 Mp3PlayerApp을 검증하기 위한 테스트용 백엔드."""

    def __init__(self, duration_ms: int = 120_000) -> None:
        self.duration_ms = duration_ms
        self.loaded_path: Path | None = None
        self.mode = "closed"
        self.position_ms = 0
        self.volume = 80
        self.closed_count = 0

    def load(self, path: Path) -> None:
        self.loaded_path = path
        self.mode = "stopped"
        self.position_ms = 0

    def play(self, from_ms: int | None = None) -> None:
        self.mode = "playing"
        if from_ms is not None:
            self.position_ms = from_ms

    def pause(self) -> None:
        self.mode = "paused"

    def resume(self) -> None:
        self.mode = "playing"

    def stop(self) -> None:
        self.mode = "stopped"
        self.position_ms = 0

    def seek(self, position_ms: int, *, resume_playing: bool) -> None:
        self.position_ms = position_ms
        self.mode = "playing" if resume_playing else "paused"

    def close(self) -> None:
        self.mode = "closed"
        self.closed_count += 1

    def set_volume(self, percent: int) -> None:
        self.volume = percent

    def get_status(self) -> PlaybackStatus:
        return PlaybackStatus(
            mode=self.mode,
            position_ms=self.position_ms,
            length_ms=self.duration_ms if self.loaded_path else 0,
        )


class PlaylistManagerTests(unittest.TestCase):
    def test_format_ms(self) -> None:
        self.assertEqual(format_ms(0), "00:00")
        self.assertEqual(format_ms(65_000), "01:05")
        self.assertEqual(format_ms(3_661_000), "01:01:01")

    def test_add_files_and_folder_filters_mp3_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "a.mp3"
            b = root / "sub" / "b.MP3"
            txt = root / "notes.txt"
            a.write_bytes(b"")
            b.parent.mkdir()
            b.write_bytes(b"")
            txt.write_text("ignore", encoding="utf-8")

            pm = PlaylistManager()
            self.assertEqual(pm.add_files([a, a, txt]), 1)
            self.assertEqual(pm.add_folder(root), 1)
            self.assertEqual(pm.tracks, [a, b])

    def test_sequential_and_shuffle_navigation(self) -> None:
        pm = PlaylistManager(rng=random.Random(42))
        tracks = [Path(f"song_{i}.mp3") for i in range(4)]
        pm.add_files(tracks)

        # 순차 재생 및 순환
        self.assertEqual(pm.next_track(), tracks[0])
        self.assertEqual(pm.next_track(), tracks[1])
        self.assertEqual(pm.prev_track(), tracks[0])
        self.assertEqual(pm.prev_track(), tracks[3])

        # 무작위 재생: 현재 곡을 제외하고 중복 없이 한 바퀴 순회 후 이전 곡 되돌아가기
        pm.select(0, record_history=False)
        pm.set_shuffle(True)
        visited = [pm.next_track() for _ in range(3)]
        self.assertEqual(len(set(visited)), 3)
        self.assertNotIn(tracks[0], visited)
        self.assertEqual(pm.prev_track(), visited[1])

    def test_save_and_load_m3u8_and_json_and_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            s1 = root / "one.mp3"
            s2 = root / "two.mp3"
            missing = root / "missing.mp3"
            s1.write_bytes(b"")
            s2.write_bytes(b"")

            pm = PlaylistManager()
            pm.add_files([s1, s2])
            pm.select(1, record_history=False)
            pm.set_shuffle(True)

            m3u8 = root / "list.m3u8"
            pm.save_playlist(m3u8)
            # 없는 파일 1줄 추가해서 누락 카운트 검증
            m3u8.write_text(m3u8.read_text(encoding="utf-8") + f"{missing}\n", encoding="utf-8")

            reloaded = PlaylistManager()
            added, missing_count = reloaded.load_playlist(m3u8)
            self.assertEqual(added, 2)
            self.assertEqual(missing_count, 1)

            json_pl = root / "list.json"
            reloaded.save_playlist(json_pl)
            added_json, missing_json = reloaded.load_playlist(json_pl)
            self.assertEqual((added_json, missing_json), (2, 0))

            session_file = root / "session.json"
            pm.save_session(session_file, volume=65)
            restored = PlaylistManager()
            settings = restored.load_session(session_file)
            self.assertEqual(settings, {"volume": 65, "shuffle": True})
            self.assertEqual(restored.current_index, 1)


class Mp3PlayerAppTests(unittest.TestCase):
    def test_playback_skip_shuffle_and_close_with_fake_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root_dir = Path(tmp)
            songs = []
            for name in ("alpha.mp3", "beta.mp3", "gamma.mp3"):
                p = root_dir / name
                p.write_bytes(b"")
                songs.append(p)

            tk_root = tk.Tk()
            tk_root.withdraw()
            backend = FakeAudioBackend()
            session_file = root_dir / "session.json"
            app = Mp3PlayerApp(tk_root, backend=backend, session_file=session_file)

            app.playlist.add_files(songs)
            app._refresh_listbox()

            # 재생 -> 일시정지 -> 재개
            app.toggle_play_pause()
            self.assertEqual(backend.mode, "playing")
            self.assertEqual(backend.loaded_path, songs[0])

            app.toggle_play_pause()
            self.assertEqual(backend.mode, "paused")

            app.toggle_play_pause()
            self.assertEqual(backend.mode, "playing")

            # 다음 곡 / 이전 곡 건너뛰기
            app.next_track()
            self.assertEqual(backend.loaded_path, songs[1])
            app.prev_track()
            self.assertEqual(backend.loaded_path, songs[0])

            # 무작위 토글 및 정지
            app.shuffle_var.set(True)
            app.toggle_shuffle()
            self.assertTrue(app.playlist.shuffle)
            app.stop()
            self.assertEqual(backend.mode, "stopped")

            # 종료 시 세션 저장 및 백엔드 정리
            app.on_close()
            self.assertTrue(session_file.exists())
            self.assertGreaterEqual(backend.closed_count, 1)

    def test_all_manage_buttons_fit_inside_default_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tk_root = tk.Tk()
            tk_root.withdraw()
            app = Mp3PlayerApp(
                tk_root,
                backend=FakeAudioBackend(),
                session_file=Path(tmp) / "session.json",
            )
            tk_root.update_idletasks()
            self.assertLessEqual(tk_root.winfo_reqwidth(), tk_root.winfo_width())
            app.on_close()


class IconAndShortcutTests(unittest.TestCase):
    def test_build_ico_bytes_has_valid_header_and_four_frames(self) -> None:
        raw = build_ico_bytes()
        # ICO 헤더: reserved=0, type=1, count=4
        self.assertEqual(raw[:6], b"\x00\x00\x01\x00\x04\x00")
        with tempfile.TemporaryDirectory() as tmp:
            ico_path = ensure_icon(Path(tmp) / "test.ico")
            self.assertTrue(ico_path.is_file())
            self.assertGreater(ico_path.stat().st_size, 1000)

    def test_create_mp3_shortcut_creates_lnk_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "shortcuts"
            lnk = create_mp3_shortcut(dest)
            self.assertTrue(lnk.is_file())
            self.assertEqual(lnk.suffix.lower(), ".lnk")


if __name__ == "__main__":
    unittest.main()

