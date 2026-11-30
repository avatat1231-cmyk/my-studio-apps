"""FFmpeg를 사용해 오디오 + AI 삽화/모션 + 자막을 고화질 MP4 오디오북 비디오로 렌더링하는 모듈."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

# Windows에서 콘솔 창 깜빡임을 원천 차단하는 플래그
NO_WINDOW_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def find_ffmpeg() -> str | None:
    """시스템에서 ffmpeg 실행 파일의 경로를 탐색합니다."""
    found = shutil.which("ffmpeg")
    if found:
        return found

    for candidate in [
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages"),
        r"C:\Program Files\ffmpeg\bin",
        r"C:\ffmpeg\bin",
    ]:
        if os.path.isdir(candidate):
            for root, _, files in os.walk(candidate):
                if "ffmpeg.exe" in files:
                    return os.path.join(root, "ffmpeg.exe")

    return None


def render_audiobook_video(
    audio_path: Path,
    srt_path: Path,
    output_mp4: Path,
    *,
    image_path: Path | None = None,
    scene_images: list[Path] | None = None,
    scenes: list[dict] | None = None,
    video_mode: str = "ken_burns",  # "ken_burns" (방식 1) 또는 "ai_video" (방식 2)
    title: str = "오디오북",
    width: int = 1280,
    height: int = 720,
    bg_color: str = "0x0f1117",
    font_name: str = "Malgun Gothic",
    font_size: int = 26,
    on_progress: subprocess.Popen | None = None,
) -> Path:
    """오디오, AI 배경 이미지(단일 또는 다중 씬 전환), 자막을 합성하여 MP4 비디오를 렌더링합니다."""
    ffmpeg_exe = find_ffmpeg()
    if not ffmpeg_exe:
        raise FileNotFoundError(
            "ffmpeg를 찾을 수 없습니다. winget install Gyan.FFmpeg 등을 통해 설치해 주세요."
        )

    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    # Windows 경로 이스케이프: FFmpeg 필터 내의 콜론과 역슬래시 처리
    escaped_srt = str(srt_path.resolve()).replace("\\", "/").replace(":", "\\:")

    # 자막 스타일: 맑은 고딕, 흰색 본문, 부드러운 검정 테두리, 화면 중앙 하단 배치
    sub_style = (
        f"FontName={font_name},"
        f"FontSize={font_size},"
        "PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H000B0D12,"
        "BorderStyle=3,"
        "Outline=2.5,"
        "Shadow=1,"
        "MarginV=60,"
        "Alignment=2"
    )

    valid_scene_images = [p for p in (scene_images or []) if p.is_file() and p.stat().st_size > 1000]

    # 1. 다중 장면(Multi-scene)인 경우:
    # 각 장면의 이미지를 정확한 duration과 부드러운 페이드 전환을 가진 개별 비디오 클립으로 초고속 생성 후 결합
    if valid_scene_images and scenes and len(valid_scene_images) == len(scenes):
        clips_dir = output_mp4.parent / ".clips"
        clips_dir.mkdir(parents=True, exist_ok=True)
        clip_paths: list[Path] = []

        for i, (sc, img_p) in enumerate(zip(scenes, valid_scene_images), start=1):
            dur = max(0.5, round(sc["end_sec"] - sc["start_sec"], 3))
            clip_path = clips_dir / f"clip_{i:03d}.mp4"
            clip_paths.append(clip_path)

            # 이미 클립이 존재하고 크기가 정상적이면 재인코딩 스킵
            if clip_path.is_file() and clip_path.stat().st_size > 5000:
                continue

            escaped_img = str(img_p.resolve()).replace("\\", "/")
            # 씬 전환 효과: 시작 시 0.5초 페이드 인, 종료 시 0.5초 페이드 아웃
            fade_out_st = max(0.0, dur - 0.5)
            vf = (
                f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
                f"fade=t=in:st=0:d=0.5,"
                f"fade=t=out:st={fade_out_st:.3f}:d=0.5,"
                f"format=yuv420p"
            )

            clip_cmd = [
                ffmpeg_exe,
                "-y",
                "-loop",
                "1",
                "-t",
                f"{dur:.3f}",
                "-i",
                escaped_img,
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "23",
                "-nostats",
                "-loglevel",
                "error",
                str(clip_path.resolve()),
            ]
            subprocess.run(clip_cmd, capture_output=True, check=True, creationflags=NO_WINDOW_FLAGS)

        # 씬 클립 목록 파일 생성 (BOM 없는 UTF-8)
        concat_txt = clips_dir / "clips_concat.txt"
        lines = [f"file '{str(p.resolve()).replace('\\', '/')}'\n" for p in clip_paths]
        concat_txt.write_text("".join(lines), encoding="utf-8")

        # 모든 씬 클립 결합 + 오디오 + 자막 필터 적용하여 최종 MP4 생성
        escaped_concat = str(concat_txt.resolve()).replace("\\", "/")
        cmd = [
            ffmpeg_exe,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            escaped_concat,
            "-i",
            str(audio_path.resolve()),
            "-vf",
            f"subtitles='{escaped_srt}':force_style='{sub_style}'",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-nostats",
            "-loglevel",
            "error",
            str(output_mp4.resolve()),
        ]

    # 2. 단일 이미지인 경우
    elif image_path and image_path.is_file():
        cmd = [ffmpeg_exe, "-y"]
        escaped_img = str(image_path.resolve()).replace("\\", "/")
        cmd.extend(["-loop", "1", "-i", escaped_img, "-i", str(audio_path.resolve())])

        filter_str = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
            f"subtitles='{escaped_srt}':force_style='{sub_style}'"
        )

        cmd.extend([
            "-vf",
            filter_str,
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-nostats",
            "-loglevel",
            "error",
            str(output_mp4.resolve()),
        ])

    # 3. 단색 배경 기본 모드
    else:
        cmd = [
            ffmpeg_exe,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={bg_color}:s={width}x{height}:r=24",
            "-i",
            str(audio_path.resolve()),
            "-vf",
            f"subtitles='{escaped_srt}':force_style='{sub_style}'",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-nostats",
            "-loglevel",
            "error",
            str(output_mp4.resolve()),
        ]

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=NO_WINDOW_FLAGS,
    )
    if proc.returncode != 0 or not output_mp4.exists():
        err_tail = proc.stderr[-800:] if proc.stderr else "알 수 없는 렌더링 오류"
        raise RuntimeError(f"FFmpeg 비디오 렌더링 실패:\n{err_tail}")

    return output_mp4

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=NO_WINDOW_FLAGS,
    )
    if proc.returncode != 0 or not output_mp4.exists():
        err_tail = proc.stderr[-800:] if proc.stderr else "알 수 없는 렌더링 오류"
        raise RuntimeError(f"FFmpeg 비디오 렌더링 실패:\n{err_tail}")

    return output_mp4
