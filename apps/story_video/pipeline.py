"""스토리 텍스트를 오디오북 음성, AI 삽화/모션, 자막, HTML 플레이어 및 MP4 비디오로 변환하는 파이프라인."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from apps.story_video.html_player import generate_html_player
from apps.story_video.image_generator import AiImageGenerator
from apps.story_video.subtitle_generator import (
    SubtitleCue,
    generate_cues_json,
    generate_srt,
    generate_vtt,
)
from apps.story_video.text_parser import StoryAnalysis, parse_story
from apps.story_video.tts_engine import (
    TtsEngine,
    WindowsWinRTTts,
    create_tts_engine,
    get_wav_duration,
    merge_wav_files,
)
from apps.story_video.video_renderer import find_ffmpeg, render_audiobook_video
from apps.story_video.visual_styles import (
    build_blended_style_prompt,
    generate_scene_prompt,
    plan_story_scenes,
)


@dataclass
class PipelineResult:
    """변환 파이프라인 실행 결과."""

    title: str
    analysis: StoryAnalysis
    output_dir: Path
    audio_path: Path
    srt_path: Path
    vtt_path: Path
    html_path: Path
    mp4_path: Path | None
    artwork_path: Path | None
    total_duration_seconds: float
    scenes: list[dict] | None = None
    scene_images: list[Path] | None = None


ProgressCallback = Callable[[str, float], None]


class StoryAudiobookPipeline:
    """장문 소설 오디오북 파이프라인 관리자."""

    def __init__(
        self,
        tts_engine: TtsEngine | None = None,
        image_generator: AiImageGenerator | None = None,
    ) -> None:
        self.tts = tts_engine or WindowsWinRTTts()
        self.image_gen = image_generator or AiImageGenerator()

    def process(
        self,
        text: str,
        title: str = "소설 오디오북",
        output_dir: Path | None = None,
        *,
        voice_key: str = "male_injoon",
        video_mode: str = "ken_burns",  # "ken_burns" (방식 1) 또는 "ai_video" (방식 2)
        selected_styles: list[str] | None = None,
        api_key: str | None = None,
        render_video: bool = True,
        on_progress: ProgressCallback | None = None,
    ) -> PipelineResult:
        """원문 텍스트 전체를 분석하고 오디오북 미디어 세트를 생성합니다."""

        # 선택된 목소리(남성/여성) 엔진 적용
        self.tts = create_tts_engine(voice_key)

        def _update(msg: str, pct: float) -> None:
            if on_progress:
                on_progress(msg, round(pct, 2))

        out = output_dir or (Path.cwd() / "output" / title)
        out.mkdir(parents=True, exist_ok=True)
        seg_dir = out / "segments"
        seg_dir.mkdir(parents=True, exist_ok=True)

        # 1. 텍스트 분석 및 문장 분할
        _update("원문 텍스트 분석 및 문장 분할 중...", 0.05)
        analysis = parse_story(text, title=title)
        if not analysis.segments:
            raise ValueError("변환할 유효한 텍스트가 없습니다.")

        manifest_path = out / "story_manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "title": analysis.title,
                    "characters": analysis.total_characters,
                    "words": analysis.total_words,
                    "paragraphs": analysis.paragraph_count,
                    "segments": analysis.segment_count,
                    "estimated_duration": analysis.estimated_duration_formatted,
                    "voice_key": voice_key,
                    "video_mode": video_mode,
                    "selected_styles": selected_styles or ["cinematic"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        # 2. 문장별 음성(WAV) 일괄 배치 합성
        segment_wavs: list[Path] = []
        to_synthesize: list[tuple[str, Path]] = []

        for i, seg in enumerate(analysis.segments, start=1):
            seg_wav = seg_dir / f"seg_{i:04d}.wav"
            segment_wavs.append(seg_wav)
            if not seg_wav.is_file() or seg_wav.stat().st_size < 100:
                to_synthesize.append((seg.text, seg_wav))

        if to_synthesize:
            _update(f"음성 일괄 합성 시작 (미합성 {len(to_synthesize)}개 문장)...", 0.08)

            def on_batch_progress(cur: int, tot: int, txt: str) -> None:
                _update(
                    f"음성 합성 중: [{cur}/{tot}] {txt[:20]}...",
                    0.08 + 0.60 * (cur / tot),
                )

            if hasattr(self.tts, "synthesize_batch"):
                self.tts.synthesize_batch(to_synthesize, on_progress=on_batch_progress)
            else:
                for idx, (txt, wav_p) in enumerate(to_synthesize, start=1):
                    on_batch_progress(idx, len(to_synthesize), txt)
                    self.tts.synthesize(txt, wav_p)

        # 3. 자막 타임라인 계산
        cues: list[SubtitleCue] = []
        current_time = 0.0
        for i, (seg, seg_wav) in enumerate(zip(analysis.segments, segment_wavs), start=1):
            dur = get_wav_duration(seg_wav)
            start_t = current_time
            end_t = current_time + dur
            cues.append(
                SubtitleCue(
                    index=i,
                    start_sec=start_t,
                    end_sec=end_t,
                    text=seg.text,
                )
            )
            current_time = end_t

        # 4. 전체 오디오 병합
        _update("전체 음성 파일 병합 중...", 0.70)
        full_audio_path = out / f"{title}_audio.wav"
        total_duration = merge_wav_files(segment_wavs, full_audio_path)

        # 5. 소설 내용 기반 지능형 장면(Scene) 분할 및 멀티 AI 삽화 생성
        _update("소설 흐름 분석 및 장면 분할 계획 중...", 0.73)
        cues_dicts = [
            {
                "index": c.index,
                "start": c.start_sec,
                "end": c.end_sec,
                "text": c.text,
                "paragraph_index": seg.paragraph_index,
            }
            for c, seg in zip(cues, analysis.segments)
        ]
        scenes = plan_story_scenes(cues_dicts, target_scene_duration=70.0)
        scenes_json_path = out / "scenes.json"
        scenes_json_path.write_text(
            json.dumps(scenes, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        styles = selected_styles or ["ink_wash"]
        blended_prompt = build_blended_style_prompt(styles)
        if api_key:
            self.image_gen.api_key = api_key

        scene_images_dir = out / "scenes"
        scene_images_dir.mkdir(parents=True, exist_ok=True)

        def on_img_progress(cur: int, tot: int, txt: str) -> None:
            _update(txt, 0.74 + 0.13 * (cur / max(1, tot)))

        _update(f"소설 전개에 맞춘 AI 삽화 생성 중 (총 {len(scenes)}개 장면)...", 0.74)
        scene_images = self.image_gen.generate_scene_images(
            scenes=scenes,
            output_dir=scene_images_dir,
            blended_style=blended_prompt,
            title=title,
            on_progress=on_img_progress,
        )

        artwork_path = scene_images[0] if scene_images else None
        # 하위 호환성을 위해 대표 이미지 복사
        if artwork_path and artwork_path.is_file():
            main_art = out / f"{title}_artwork.png"
            if not main_art.exists() or main_art.stat().st_size != artwork_path.stat().st_size:
                try:
                    import shutil
                    shutil.copyfile(artwork_path, main_art)
                    artwork_path = main_art
                except Exception:
                    pass

        # 6. 자막 생성 (.srt, .vtt, cues.json)
        _update("자막 및 큐 데이터 생성 중...", 0.88)
        srt_path = generate_srt(cues, out / f"{title}_subtitles.srt")
        vtt_path = generate_vtt(cues, out / f"{title}_subtitles.vtt")
        generate_cues_json(cues, out / "cues.json")

        # 7. 독립 실행형 HTML5 플레이어 생성
        _update("HTML5 인터랙티브 플레이어 생성 중...", 0.90)
        html_path = generate_html_player(
            title=title,
            cues=cues,
            audio_rel_path=full_audio_path.name,
            output_html=out / f"{title}_player.html",
        )

        # 8. 비디오 렌더링 (MP4) - 장면별 전환 및 자막 버닝
        mp4_path: Path | None = None
        if render_video:
            if find_ffmpeg():
                _update("FFmpeg MP4 비디오 렌더링 중 (장면별 이미지 전환 및 자막 합성)...", 0.93)
                target_mp4 = out / f"{title}_audiobook.mp4"
                try:
                    mp4_path = render_audiobook_video(
                        audio_path=full_audio_path,
                        srt_path=srt_path,
                        output_mp4=target_mp4,
                        image_path=artwork_path,
                        scene_images=scene_images,
                        scenes=scenes,
                        video_mode=video_mode,
                        title=title,
                    )
                except Exception as exc:
                    print(f"비디오 렌더링 경고 (오디오북 미디어는 정상 생성됨): {exc}")
            else:
                print("FFmpeg를 찾을 수 없어 비디오 렌더링을 건너뜁니다.")

        _update("오디오북 제작 완료!", 1.0)

        return PipelineResult(
            title=title,
            analysis=analysis,
            output_dir=out,
            audio_path=full_audio_path,
            srt_path=srt_path,
            vtt_path=vtt_path,
            html_path=html_path,
            mp4_path=mp4_path,
            artwork_path=artwork_path,
            total_duration_seconds=round(total_duration, 2),
            scenes=scenes,
            scene_images=scene_images,
        )
