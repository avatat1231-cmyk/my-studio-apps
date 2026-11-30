"""SRT 및 VTT 자막 생성 모듈."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class SubtitleCue:
    """단일 자막 큐."""

    index: int
    start_sec: float
    end_sec: float
    text: str

    @staticmethod
    def _format_time(seconds: float, separator: str = ",") -> str:
        total_ms = int(round(seconds * 1000))
        hrs, rem = divmod(total_ms, 3600000)
        mins, rem = divmod(rem, 60000)
        secs, ms = divmod(rem, 1000)
        return f"{hrs:02d}:{mins:02d}:{secs:02d}{separator}{ms:03d}"

    def to_srt_block(self) -> str:
        s_time = self._format_time(self.start_sec, separator=",")
        e_time = self._format_time(self.end_sec, separator=",")
        return f"{self.index}\n{s_time} --> {e_time}\n{self.text}\n"

    def to_vtt_block(self) -> str:
        s_time = self._format_time(self.start_sec, separator=".")
        e_time = self._format_time(self.end_sec, separator=".")
        return f"{s_time} --> {e_time}\n{self.text}\n"


def generate_srt(cues: list[SubtitleCue], output_path: Path) -> Path:
    """SRT 자막 파일을 생성합니다."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(cue.to_srt_block() for cue in cues)
    output_path.write_text(content.strip() + "\n", encoding="utf-8")
    return output_path


def generate_vtt(cues: list[SubtitleCue], output_path: Path) -> Path:
    """WebVTT 자막 파일을 생성합니다."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    blocks = ["WEBVTT\n"]
    for cue in cues:
        blocks.append(cue.to_vtt_block())
    output_path.write_text("\n".join(blocks).strip() + "\n", encoding="utf-8")
    return output_path


def generate_cues_json(cues: list[SubtitleCue], output_path: Path) -> Path:
    """웹/미리보기 플레이어용 JSON 큐 데이터를 생성합니다."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    data = [
        {
            "index": c.index,
            "start": round(c.start_sec, 3),
            "end": round(c.end_sec, 3),
            "text": c.text,
        }
        for c in cues
    ]
    output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path
