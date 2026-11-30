"""단순한 UI의 Windows MP3 플레이어 앱."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from apps.mp3_player.icon import ensure_icon
from apps.mp3_player.player_engine import AudioBackend, AudioEngineError, WinMMPlayer
from apps.mp3_player.playlist import PlaylistManager, format_ms
from shared.runtime import ensure_utf8_console, project_root

POLL_INTERVAL_MS = 350
SEEK_STEP_MS = 5000


class Mp3PlayerApp:
    """단순한 단일 창 MP3 플레이어 GUI."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        backend: AudioBackend | None = None,
        playlist: PlaylistManager | None = None,
        session_file: Path | None = None,
    ) -> None:
        self.root = root
        self.backend: AudioBackend = backend or WinMMPlayer()
        self.playlist = playlist or PlaylistManager()
        self.session_file = session_file or (project_root() / ".mp3_player_session.json")
        self.playlists_dir = project_root() / "playlists"

        self._play_state = "stopped"  # "playing" | "paused" | "stopped"
        self._duration_ms = 0
        self._position_ms = 0
        self._dragging_seek = False
        self._poll_job: str | None = None

        self._configure_window()
        self._build_ui()
        self._bind_shortcuts()
        self._restore_session()
        self._schedule_poll()

    def _configure_window(self) -> None:
        self.root.title("간단 MP3 플레이어")
        self.root.geometry("520x560")
        self.root.minsize(480, 460)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        try:
            self.root.iconbitmap(default=str(ensure_icon()))
        except tk.TclError:
            pass

        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=1)

        # 1. 현재 곡 제목 + 진행 슬라이더
        now_frame = ttk.Frame(outer)
        now_frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        now_frame.columnconfigure(0, weight=1)

        self.title_var = tk.StringVar(value="재생할 곡을 추가하세요")
        ttk.Label(
            now_frame,
            textvariable=self.title_var,
            font=("Malgun Gothic", 11, "bold"),
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))

        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek_scale = ttk.Scale(
            now_frame,
            from_=0.0,
            to=100.0,
            orient="horizontal",
            variable=self.seek_var,
            takefocus=0,
        )
        self.seek_scale.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.seek_scale.bind("<ButtonPress-1>", self._on_seek_press)
        self.seek_scale.bind("<ButtonRelease-1>", self._on_seek_release)

        self.time_var = tk.StringVar(value="00:00 / 00:00")
        ttk.Label(now_frame, textvariable=self.time_var, width=13, anchor="e").grid(
            row=1, column=1, sticky="e"
        )

        # 2. 재생 컨트롤 + 무작위 + 볼륨
        ctrl_frame = ttk.Frame(outer)
        ctrl_frame.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        self.prev_btn = ttk.Button(ctrl_frame, text="⏮ 이전", width=7, command=self.prev_track, takefocus=0)
        self.prev_btn.pack(side="left", padx=(0, 4))

        self.play_btn = ttk.Button(
            ctrl_frame, text="▶ 재생", width=10, command=self.toggle_play_pause, takefocus=0
        )
        self.play_btn.pack(side="left", padx=(0, 4))

        self.stop_btn = ttk.Button(ctrl_frame, text="⏹ 정지", width=7, command=self.stop, takefocus=0)
        self.stop_btn.pack(side="left", padx=(0, 4))

        self.next_btn = ttk.Button(ctrl_frame, text="⏭ 다음", width=7, command=self.next_track, takefocus=0)
        self.next_btn.pack(side="left", padx=(0, 8))

        self.shuffle_var = tk.BooleanVar(value=False)
        self.shuffle_btn = ttk.Checkbutton(
            ctrl_frame,
            text="🔀 무작위",
            variable=self.shuffle_var,
            command=self.toggle_shuffle,
            takefocus=0,
        )
        self.shuffle_btn.pack(side="left", padx=(0, 8))

        vol_box = ttk.Frame(ctrl_frame)
        vol_box.pack(side="right")
        ttk.Label(vol_box, text="🔊").pack(side="left")
        self.volume_var = tk.IntVar(value=80)
        self.volume_scale = ttk.Scale(
            vol_box,
            from_=0,
            to=100,
            orient="horizontal",
            length=78,
            command=self._on_volume_change,
            takefocus=0,
        )
        self.volume_scale.set(80)
        self.volume_scale.pack(side="left")

        # 3. 재생목록 리스트
        list_frame = ttk.Frame(outer)
        list_frame.grid(row=2, column=0, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        self.listbox = tk.Listbox(
            list_frame,
            selectmode="extended",
            activestyle="none",
            font=("Malgun Gothic", 10),
            exportselection=False,
        )
        self.listbox.grid(row=0, column=0, sticky="nsew")
        self.listbox.bind("<Double-Button-1>", self._on_double_click)
        self.listbox.bind("<Delete>", lambda _e: self.remove_selected())

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=scrollbar.set)

        # 4. 목록 관리 버튼 + 상태바
        manage_frame = ttk.Frame(outer)
        manage_frame.grid(row=3, column=0, sticky="ew", pady=(10, 4))

        buttons = [
            ("+ 파일", self.add_files, 7),
            ("+ 폴더", self.add_folder, 7),
            ("- 삭제", self.remove_selected, 7),
            ("비우기", self.clear_playlist, 7),
            ("목록 저장", self.save_playlist, 9),
            ("목록 열기", self.load_playlist, 9),
        ]
        for idx, (label, cmd, btn_width) in enumerate(buttons):
            manage_frame.columnconfigure(idx, weight=1)
            btn = ttk.Button(
                manage_frame, text=label, width=btn_width, command=cmd, takefocus=0
            )
            btn.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 4, 0))

        self.status_var = tk.StringVar(value="준비됨")
        ttk.Label(outer, textvariable=self.status_var, foreground="#555555", anchor="w").grid(
            row=4, column=0, sticky="ew", pady=(4, 0)
        )

    def _bind_shortcuts(self) -> None:
        self.root.bind("<space>", self._handle_space)
        self.root.bind("<Left>", lambda _e: self._seek_relative(-SEEK_STEP_MS))
        self.root.bind("<Right>", lambda _e: self._seek_relative(SEEK_STEP_MS))
        self.root.bind("<Control-Left>", lambda _e: self.prev_track())
        self.root.bind("<Control-Right>", lambda _e: self.next_track())
        self.root.bind("<Control-o>", lambda _e: self.add_files())
        self.root.bind("<Control-s>", lambda _e: self.save_playlist())
        self.root.bind("<Control-l>", lambda _e: self.load_playlist())

    def _handle_space(self, _event: tk.Event[tk.Misc]) -> str:
        self.toggle_play_pause()
        return "break"

    def _restore_session(self) -> None:
        settings = self.playlist.load_session(self.session_file)
        self.shuffle_var.set(bool(settings["shuffle"]))
        volume = int(settings["volume"])
        self.volume_var.set(volume)
        self.volume_scale.set(volume)
        self.backend.set_volume(volume)
        self._refresh_listbox()
        current = self.playlist.current_track()
        if current is not None:
            self.title_var.set(current.stem)
        self._update_summary_status()

    def _refresh_listbox(self) -> None:
        self.listbox.delete(0, "end")
        for idx, path in enumerate(self.playlist.tracks):
            prefix = "▶ " if idx == self.playlist.current_index else f"{idx + 1:02d}. "
            self.listbox.insert("end", f"{prefix}{path.name}")
        if self.playlist.current_index is not None:
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(self.playlist.current_index)
            self.listbox.see(self.playlist.current_index)

    def _play_index(self, index: int, *, record_history: bool = True) -> None:
        try:
            track = self.playlist.select(index, record_history=record_history)
            self.backend.load(track)
            self.backend.set_volume(self.volume_var.get())
            self.backend.play()
        except (IndexError, AudioEngineError) as exc:
            self._play_state = "stopped"
            self.play_btn.configure(text="▶ 재생")
            self._set_status(f"재생 실패: {exc}")
            return

        status = self.backend.get_status()
        self._play_state = "playing"
        self._duration_ms = status.length_ms
        self._position_ms = 0
        self.play_btn.configure(text="⏸ 일시정지")
        self.title_var.set(track.stem)
        self._update_time_widgets()
        self._refresh_listbox()
        self._set_status(f"재생 중: {track.name}")

    def toggle_play_pause(self) -> None:
        if not self.playlist.tracks:
            self.add_files()
            return

        if self._play_state == "playing":
            try:
                self.backend.pause()
            except AudioEngineError as exc:
                self._set_status(f"일시정지 오류: {exc}")
                return
            self._play_state = "paused"
            self.play_btn.configure(text="▶ 재생")
            self._set_status("일시정지됨")
            return

        if self._play_state == "paused":
            try:
                self.backend.resume()
            except AudioEngineError as exc:
                self._set_status(f"재개 오류: {exc}")
                return
            self._play_state = "playing"
            self.play_btn.configure(text="⏸ 일시정지")
            current = self.playlist.current_track()
            self._set_status(f"재생 중: {current.name}" if current else "재생 중")
            return

        # stopped 상태: 선택된 곡 또는 첫 곡 재생
        selected = self.listbox.curselection()
        if selected:
            target_idx = int(selected[0])
        elif self.playlist.current_index is not None:
            target_idx = self.playlist.current_index
        else:
            target_idx = 0
        self._play_index(target_idx, record_history=False)

    def stop(self) -> None:
        try:
            self.backend.stop()
        except AudioEngineError:
            pass
        self._play_state = "stopped"
        self._position_ms = 0
        self.play_btn.configure(text="▶ 재생")
        self._update_time_widgets()
        self._set_status("정지됨")

    def next_track(self) -> None:
        if not self.playlist.tracks:
            return
        track = self.playlist.next_track()
        if track is not None and self.playlist.current_index is not None:
            self._play_index(self.playlist.current_index, record_history=False)

    def prev_track(self) -> None:
        if not self.playlist.tracks:
            return
        track = self.playlist.prev_track()
        if track is not None and self.playlist.current_index is not None:
            self._play_index(self.playlist.current_index, record_history=False)

    def toggle_shuffle(self) -> None:
        enabled = bool(self.shuffle_var.get())
        self.playlist.set_shuffle(enabled)
        self._update_summary_status()

    def add_files(self) -> None:
        paths = filedialog.askopenfilenames(
            parent=self.root,
            title="MP3 파일 선택",
            filetypes=[("MP3 파일", "*.mp3"), ("모든 파일", "*.*")],
        )
        if not paths:
            return
        added = self.playlist.add_files(Path(p) for p in paths)
        self._refresh_listbox()
        self._set_status(f"{added}곡 추가됨 (총 {len(self.playlist.tracks)}곡)")

    def add_folder(self) -> None:
        folder = filedialog.askdirectory(parent=self.root, title="MP3가 들어 있는 폴더 선택")
        if not folder:
            return
        added = self.playlist.add_folder(Path(folder))
        self._refresh_listbox()
        self._set_status(f"폴더에서 {added}곡 추가됨 (총 {len(self.playlist.tracks)}곡)")

    def remove_selected(self) -> None:
        selected = [int(i) for i in self.listbox.curselection()]
        if not selected:
            return
        current_removed = self.playlist.remove_indices(selected)
        if current_removed:
            self.backend.close()
            self._play_state = "stopped"
            self._duration_ms = 0
            self._position_ms = 0
            self.play_btn.configure(text="▶ 재생")
            self.title_var.set("재생할 곡을 추가하세요")
            self._update_time_widgets()
        self._refresh_listbox()
        self._update_summary_status()

    def clear_playlist(self) -> None:
        if not self.playlist.tracks:
            return
        self.backend.close()
        self.playlist.clear()
        self._play_state = "stopped"
        self._duration_ms = 0
        self._position_ms = 0
        self.play_btn.configure(text="▶ 재생")
        self.title_var.set("재생할 곡을 추가하세요")
        self._update_time_widgets()
        self._refresh_listbox()
        self._set_status("재생목록을 비웠습니다")

    def save_playlist(self) -> None:
        if not self.playlist.tracks:
            messagebox.showinfo("알림", "저장할 재생목록이 비어 있습니다.", parent=self.root)
            return
        self.playlists_dir.mkdir(parents=True, exist_ok=True)
        file_path = filedialog.asksaveasfilename(
            parent=self.root,
            title="재생목록 저장",
            initialdir=str(self.playlists_dir),
            defaultextension=".m3u8",
            filetypes=[
                ("M3U8 재생목록", "*.m3u8"),
                ("M3U 재생목록", "*.m3u"),
                ("JSON 재생목록", "*.json"),
            ],
        )
        if not file_path:
            return
        target = Path(file_path)
        self.playlist.save_playlist(target)
        self._set_status(f"재생목록 저장 완료: {target.name}")

    def load_playlist(self) -> None:
        initial = self.playlists_dir if self.playlists_dir.exists() else project_root()
        file_path = filedialog.askopenfilename(
            parent=self.root,
            title="재생목록 열기",
            initialdir=str(initial),
            filetypes=[
                ("재생목록 파일", "*.m3u8 *.m3u *.json"),
                ("모든 파일", "*.*"),
            ],
        )
        if not file_path:
            return
        try:
            added, missing = self.playlist.load_playlist(Path(file_path), replace=True)
        except (OSError, ValueError) as exc:
            messagebox.showerror("불러오기 오류", str(exc), parent=self.root)
            return

        self.backend.close()
        self._play_state = "stopped"
        self._duration_ms = 0
        self._position_ms = 0
        self.play_btn.configure(text="▶ 재생")
        self.title_var.set("재생할 곡을 선택하세요" if added else "재생할 곡을 추가하세요")
        self._update_time_widgets()
        self._refresh_listbox()

        if missing:
            self._set_status(f"{added}곡 불러옴 (찾을 수 없는 파일 {missing}개 제외)")
        else:
            self._set_status(f"{added}곡 불러옴")

    def _on_double_click(self, _event: tk.Event[tk.Misc]) -> None:
        selected = self.listbox.curselection()
        if selected:
            self._play_index(int(selected[0]))

    def _on_volume_change(self, value: str) -> None:
        vol = int(float(value))
        self.volume_var.set(vol)
        try:
            self.backend.set_volume(vol)
        except AudioEngineError:
            pass

    def _on_seek_press(self, _event: tk.Event[tk.Misc]) -> None:
        self._dragging_seek = True

    def _on_seek_release(self, _event: tk.Event[tk.Misc]) -> None:
        self._dragging_seek = False
        if self._duration_ms <= 0 or self.playlist.current_index is None:
            self.seek_var.set(0.0)
            return
        ratio = max(0.0, min(100.0, float(self.seek_var.get()))) / 100.0
        target_ms = int(self._duration_ms * ratio)
        self._seek_to(target_ms)

    def _seek_relative(self, delta_ms: int) -> None:
        if self._duration_ms <= 0 or self._play_state == "stopped":
            return
        self._seek_to(self._position_ms + delta_ms)

    def _seek_to(self, target_ms: int) -> None:
        clamped = max(0, min(self._duration_ms, target_ms))
        try:
            self.backend.seek(clamped, resume_playing=(self._play_state == "playing"))
        except AudioEngineError as exc:
            self._set_status(f"이동 실패: {exc}")
            return
        self._position_ms = clamped
        self._update_time_widgets()

    def _poll_playback(self) -> None:
        if self._play_state == "playing":
            try:
                status = self.backend.get_status()
            except AudioEngineError:
                status = None

            if status is not None:
                if status.length_ms > 0:
                    self._duration_ms = status.length_ms
                if status.mode == "stopped":
                    self.next_track()
                elif not self._dragging_seek:
                    self._position_ms = status.position_ms
                    self._update_time_widgets()
        self._schedule_poll()

    def _schedule_poll(self) -> None:
        self._poll_job = self.root.after(POLL_INTERVAL_MS, self._poll_playback)

    def _update_time_widgets(self) -> None:
        self.time_var.set(f"{format_ms(self._position_ms)} / {format_ms(self._duration_ms)}")
        if not self._dragging_seek:
            percent = (self._position_ms / self._duration_ms * 100.0) if self._duration_ms > 0 else 0.0
            self.seek_var.set(max(0.0, min(100.0, percent)))

    def _update_summary_status(self) -> None:
        shuffle_text = "무작위 켜짐" if self.playlist.shuffle else "순차 재생"
        self._set_status(f"총 {len(self.playlist.tracks)}곡 | {shuffle_text}")

    def _set_status(self, message: str) -> None:
        self.status_var.set(message)

    def on_close(self) -> None:
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
        try:
            self.playlist.save_session(self.session_file, volume=self.volume_var.get())
        except OSError:
            pass
        self.backend.close()
        self.root.destroy()


def main() -> int:
    ensure_utf8_console()
    root = tk.Tk()
    Mp3PlayerApp(root)
    root.mainloop()
    return 0

