"""소설 및 장문 텍스트를 오디오북 영상으로 변환하는 Tkinter GUI 애플리케이션."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from apps.story_video.pipeline import PipelineResult, StoryAudiobookPipeline
from apps.story_video.text_parser import parse_story
from apps.story_video.tts_engine import VOICE_OPTIONS
from apps.story_video.visual_styles import AVAILABLE_STYLES
from shared.runtime import ensure_utf8_console, project_root


class StoryVideoApp:
    """소설 오디오북 영상 변환기 GUI."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.pipeline = StoryAudiobookPipeline()
        self.is_processing = False
        self.last_result: PipelineResult | None = None

        # 화풍 선택 관리 (최대 2개)
        self.selected_styles: list[str] = ["ink_wash"]
        self.style_vars: dict[str, tk.BooleanVar] = {}

        # 목소리(성별) 선택 관리 (기본: 남성 인준)
        self.voice_var = tk.StringVar(value="male_injoon")

        self._configure_window()
        self._build_ui()

    def _configure_window(self) -> None:
        self.root.title("소설 오디오북 영상 변환기")
        self.root.geometry("680x840")
        self.root.minsize(620, 740)

        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(3, weight=1)

        # 1. 상단 제목 및 파일 불러오기
        top_frame = ttk.LabelFrame(outer, text="1. 이야기 제목 및 텍스트 불러오기", padding=10)
        top_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        top_frame.columnconfigure(1, weight=1)

        ttk.Label(top_frame, text="제목:").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=4)
        self.title_var = tk.StringVar(value="나의 소설 이야기")
        self.title_entry = ttk.Entry(top_frame, textvariable=self.title_var)
        self.title_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=4)

        load_btn = ttk.Button(top_frame, text="📂 .txt 파일 열기", command=self._load_text_file)
        load_btn.grid(row=0, column=2, sticky="e", pady=4)

        # 2. 텍스트 통계 요약 바
        self.stats_var = tk.StringVar(value="글자 수: 0자 | 예상 낭독 시간: 약 0분 00초 | 문단: 0개 | 문장: 0개")
        stats_lbl = ttk.Label(
            outer,
            textvariable=self.stats_var,
            font=("Malgun Gothic", 9, "bold"),
            foreground="#0284c7",
            anchor="w",
        )
        stats_lbl.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        # 3. 낭독 목소리(성별) 선택 섹션
        voice_frame = ttk.LabelFrame(outer, text="2. 낭독 목소리(성별) 선택", padding=10)
        voice_frame.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        voice_box = ttk.Frame(voice_frame)
        voice_box.pack(fill="x")
        voice_box.columnconfigure((0, 1), weight=1)

        r_idx = 0
        c_idx = 0
        for v_key, v_info in VOICE_OPTIONS.items():
            r = ttk.Radiobutton(
                voice_box,
                text=v_info["name"],
                value=v_key,
                variable=self.voice_var,
            )
            r.grid(row=r_idx, column=c_idx, sticky="w", padx=(0, 10), pady=2)
            c_idx += 1
            if c_idx >= 2:
                c_idx = 0
                r_idx += 1

        # 4. 텍스트 입력 에디터
        text_frame = ttk.LabelFrame(outer, text="3. 소설 원문 내용 (여기에 직접 붙여넣거나 입력 가능)", padding=8)
        text_frame.grid(row=3, column=0, sticky="nsew", pady=(0, 6))
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)

        self.text_widget = tk.Text(
            text_frame,
            wrap="word",
            font=("Malgun Gothic", 10),
            padx=10,
            pady=10,
        )
        self.text_widget.grid(row=0, column=0, sticky="nsew")
        self.text_widget.bind("<KeyRelease>", lambda _e: self._update_stats())

        scrollbar = ttk.Scrollbar(text_frame, orient="vertical", command=self.text_widget.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.text_widget.configure(yscrollcommand=scrollbar.set)

        # 5. 내용 기반 영상 비주얼 구현 방식 & 화풍 선택 섹션
        visual_frame = ttk.LabelFrame(outer, text="4. 내용 기반 비주얼 영상 모드 및 화풍 설정", padding=10)
        visual_frame.grid(row=4, column=0, sticky="ew", pady=(0, 6))
        visual_frame.columnconfigure(0, weight=1)

        # 4-A. 방식 선택 (방식 1 vs 방식 2)
        mode_box = ttk.Frame(visual_frame)
        mode_box.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        ttk.Label(mode_box, text="영상 모드:", font=("Malgun Gothic", 9, "bold")).pack(side="left", padx=(0, 10))
        self.video_mode_var = tk.StringVar(value="ken_burns")
        r1 = ttk.Radiobutton(
            mode_box,
            text="방식 1: AI 삽화 + 시네마틱 모션 (Ken Burns 줌/패닝) [추천]",
            value="ken_burns",
            variable=self.video_mode_var,
            command=self._on_mode_change,
        )
        r1.pack(side="left", padx=(0, 12))

        r2 = ttk.Radiobutton(
            mode_box,
            text="방식 2: AI 비디오 클립 결합",
            value="ai_video",
            variable=self.video_mode_var,
            command=self._on_mode_change,
        )
        r2.pack(side="left")

        # 4-B. 방식 1 전용: 화풍 선택 버튼들 (최대 2개 선택 가능)
        self.style_frame = ttk.Frame(visual_frame)
        self.style_frame.grid(row=1, column=0, sticky="ew", pady=(4, 4))
        self.style_frame.columnconfigure((0, 1, 2), weight=1)

        ttk.Label(
            self.style_frame,
            text="화풍 선택 (최대 2개 선택 가능 - 1개 단일 또는 2개 혼합 블렌딩):",
            font=("Malgun Gothic", 9, "bold"),
            foreground="#334155",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))

        row_idx = 1
        col_idx = 0
        for key, s in AVAILABLE_STYLES.items():
            var = tk.BooleanVar(value=(key in self.selected_styles))
            self.style_vars[key] = var
            chk = ttk.Checkbutton(
                self.style_frame,
                text=s.display_name,
                variable=var,
                command=lambda k=key: self._on_style_toggle(k),
            )
            chk.grid(row=row_idx, column=col_idx, sticky="w", padx=(0, 8), pady=2)
            col_idx += 1
            if col_idx >= 3:
                col_idx = 0
                row_idx += 1

        self.style_status_var = tk.StringVar()
        self._update_style_label()
        ttk.Label(
            self.style_frame,
            textvariable=self.style_status_var,
            font=("Malgun Gothic", 9),
            foreground="#2563eb",
        ).grid(row=row_idx + 1, column=0, columnspan=3, sticky="w", pady=(6, 2))

        # 4-C. 외부 AI 이미지 API 키 입력 (선택 사항)
        api_box = ttk.Frame(visual_frame)
        api_box.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        api_box.columnconfigure(1, weight=1)

        ttk.Label(api_box, text="AI API 키 (선택):").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.api_key_var = tk.StringVar(value=os.environ.get("GEMINI_API_KEY", ""))
        api_entry = ttk.Entry(api_box, textvariable=self.api_key_var)
        api_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        ttk.Label(
            api_box,
            text="* 미입력 시 고품질 무료 공개 AI 자동 적용",
            font=("Malgun Gothic", 8),
            foreground="#64748b",
        ).grid(row=0, column=2, sticky="e")

        # 5. 실행 및 진행 상태 바
        action_frame = ttk.Frame(outer)
        action_frame.grid(row=5, column=0, sticky="ew", pady=(4, 8))
        action_frame.columnconfigure(0, weight=1)

        self.start_btn = ttk.Button(
            action_frame,
            text="▶ 오디오북 & 영상 제작 시작",
            command=self._start_conversion,
        )
        self.start_btn.grid(row=0, column=0, sticky="ew", ipady=6)

        self.progress_bar = ttk.Progressbar(action_frame, mode="determinate")
        self.progress_bar.grid(row=1, column=0, sticky="ew", pady=(8, 4))

        self.status_var = tk.StringVar(value="준비 완료. 소설 텍스트, 목소리, 화풍을 선택하고 시작 버튼을 누르세요.")
        self.status_lbl = ttk.Label(
            action_frame,
            textvariable=self.status_var,
            font=("Malgun Gothic", 9),
            foreground="#475569",
            anchor="w",
        )
        self.status_lbl.grid(row=2, column=0, sticky="ew")

        # 6. 결과 링크 버튼 바
        res_frame = ttk.LabelFrame(outer, text="5. 생성된 결과물 열기", padding=10)
        res_frame.grid(row=6, column=0, sticky="ew")
        res_frame.columnconfigure((0, 1, 2), weight=1)

        self.open_html_btn = ttk.Button(
            res_frame,
            text="🌐 웹 플레이어로 보기",
            command=self._open_html_preview,
            state="disabled",
        )
        self.open_html_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        self.open_mp4_btn = ttk.Button(
            res_frame,
            text="🎬 MP4 영상 재생",
            command=self._open_mp4_video,
            state="disabled",
        )
        self.open_mp4_btn.grid(row=0, column=1, sticky="ew", padx=(2, 4))

        self.open_folder_btn = ttk.Button(
            res_frame,
            text="📁 저장 폴더 열기",
            command=self._open_output_folder,
            state="disabled",
        )
        self.open_folder_btn.grid(row=0, column=2, sticky="ew", padx=(4, 0))

    def _on_mode_change(self) -> None:
        mode = self.video_mode_var.get()
        if mode == "ken_burns":
            for child in self.style_frame.winfo_children():
                if isinstance(child, ttk.Checkbutton):
                    child.configure(state="normal")
        else:
            for child in self.style_frame.winfo_children():
                if isinstance(child, ttk.Checkbutton):
                    child.configure(state="disabled")

    def _on_style_toggle(self, toggled_key: str) -> None:
        is_checked = self.style_vars[toggled_key].get()
        if is_checked:
            if toggled_key not in self.selected_styles:
                if len(self.selected_styles) >= 2:
                    # 2개를 초과하여 누를 경우 가장 오래된 선택을 해제하고 새 화풍 적용
                    oldest = self.selected_styles.pop(0)
                    self.style_vars[oldest].set(False)
                self.selected_styles.append(toggled_key)
        else:
            if toggled_key in self.selected_styles:
                self.selected_styles.remove(toggled_key)

        self._update_style_label()

    def _update_style_label(self) -> None:
        if not self.selected_styles:
            self.style_status_var.set("선택 화풍: (선택 없음 - 기본 시네마틱 화풍 적용)")
            return

        names = [AVAILABLE_STYLES[k].display_name for k in self.selected_styles if k in AVAILABLE_STYLES]
        if len(names) == 1:
            self.style_status_var.set(f"선택 화풍 (단일 적용): [{names[0]}]")
        else:
            self.style_status_var.set(f"선택 화풍 (2개 조화 혼합): [{names[0]}] + [{names[1]}] 블렌딩 적용!")

    def _load_text_file(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="텍스트 파일 열기",
            filetypes=[("텍스트 파일", "*.txt"), ("모든 파일", "*.*")],
        )
        if not path:
            return
        try:
            content = Path(path).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = Path(path).read_text(encoding="cp949", errors="replace")

        self.text_widget.delete("1.0", "end")
        self.text_widget.insert("1.0", content)
        p_name = Path(path).stem
        if not self.title_var.get() or self.title_var.get() == "나의 소설 이야기":
            self.title_var.set(p_name)
        self._update_stats()

    def _update_stats(self) -> None:
        text = self.text_widget.get("1.0", "end-1c").strip()
        analysis = parse_story(text, title=self.title_var.get().strip() or "이야기")
        self.stats_var.set(
            f"글자 수: {analysis.total_characters:,}자 | "
            f"예상 낭독 시간: 약 {analysis.estimated_duration_formatted} | "
            f"문단: {analysis.paragraph_count}개 | 문장: {analysis.segment_count}개"
        )

    def _start_conversion(self) -> None:
        if self.is_processing:
            return
        text = self.text_widget.get("1.0", "end-1c").strip()
        if not text:
            messagebox.showwarning("입력 필요", "변환할 텍스트 내용을 먼저 입력해 주세요.", parent=self.root)
            return

        title = self.title_var.get().strip() or "소설_오디오북"
        out_dir = project_root() / "output" / title
        chosen_styles = list(self.selected_styles) if self.selected_styles else ["cinematic"]
        chosen_mode = self.video_mode_var.get()
        chosen_voice = self.voice_var.get()
        chosen_api_key = self.api_key_var.get().strip() or None

        self.is_processing = True
        self.start_btn.configure(state="disabled")
        self.open_html_btn.configure(state="disabled")
        self.open_mp4_btn.configure(state="disabled")
        self.open_folder_btn.configure(state="disabled")
        self.progress_bar["value"] = 0

        def run_thread() -> None:
            try:
                result = self.pipeline.process(
                    text=text,
                    title=title,
                    output_dir=out_dir,
                    voice_key=chosen_voice,
                    video_mode=chosen_mode,
                    selected_styles=chosen_styles,
                    api_key=chosen_api_key,
                    render_video=True,
                    on_progress=lambda msg, pct: self.root.after(0, self._on_progress, msg, pct),
                )
                self.root.after(0, self._on_success, result)
            except Exception as exc:
                self.root.after(0, self._on_error, str(exc))

        threading.Thread(target=run_thread, daemon=True).start()

    def _on_progress(self, message: str, percent: float) -> None:
        self.status_var.set(message)
        self.progress_bar["value"] = percent * 100

    def _on_success(self, result: PipelineResult) -> None:
        self.is_processing = False
        self.last_result = result
        self.start_btn.configure(state="normal")
        self.open_html_btn.configure(state="normal")
        if result.mp4_path and result.mp4_path.exists():
            self.open_mp4_btn.configure(state="normal")
        self.open_folder_btn.configure(state="normal")

        msg = f"'{result.title}' 비주얼 영상 제작이 완료되었습니다!\n(총 재생 시간: {result.total_duration_seconds:.1f}초)"
        self.status_var.set("제작 완료! 아래 버튼으로 결과물을 확인하세요.")
        messagebox.showinfo("제작 완료", msg, parent=self.root)

    def _on_error(self, error_msg: str) -> None:
        self.is_processing = False
        self.start_btn.configure(state="normal")
        self.status_var.set(f"오류 발생: {error_msg}")
        messagebox.showerror("오류 발생", f"영상 제작 중 오류가 발생했습니다:\n{error_msg}", parent=self.root)

    def _open_html_preview(self) -> None:
        if self.last_result and self.last_result.html_path.exists():
            os.startfile(str(self.last_result.html_path))

    def _open_mp4_video(self) -> None:
        if self.last_result and self.last_result.mp4_path and self.last_result.mp4_path.exists():
            os.startfile(str(self.last_result.mp4_path))

    def _open_output_folder(self) -> None:
        if self.last_result and self.last_result.output_dir.exists():
            os.startfile(str(self.last_result.output_dir))


def main() -> int:
    ensure_utf8_console()
    root = tk.Tk()
    StoryVideoApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
