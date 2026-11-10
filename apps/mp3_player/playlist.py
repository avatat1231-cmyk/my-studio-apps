"""재생목록 관리, 무작위 재생(셔플), 저장/불러오기 로직."""

from __future__ import annotations

import json
import random
from collections.abc import Iterable
from pathlib import Path

SUPPORTED_EXTENSIONS = {".mp3"}


def format_ms(ms: int) -> str:
    """밀리초를 MM:SS 형식 문자열로 변환합니다."""
    total_seconds = max(0, ms // 1000)
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


class PlaylistManager:
    """MP3 재생목록과 순차/무작위 재생 순서를 관리합니다."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self.tracks: list[Path] = []
        self.current_index: int | None = None
        self.shuffle: bool = False
        self._history: list[int] = []
        self._shuffle_bag: list[int] = []

    def add_files(self, paths: Iterable[Path]) -> int:
        """MP3 파일을 중복 없이 목록에 추가하고 추가된 개수를 반환합니다."""
        existing = {self._norm_key(p) for p in self.tracks}
        added = 0
        for raw in paths:
            path = Path(raw)
            if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            key = self._norm_key(path)
            if key in existing:
                continue
            existing.add(key)
            self.tracks.append(path)
            self._shuffle_bag.append(len(self.tracks) - 1)
            added += 1
        return added

    def add_folder(self, folder: Path, recursive: bool = True) -> int:
        """폴더 안의 MP3 파일들을 정렬된 순서로 추가합니다."""
        if not folder.is_dir():
            return 0
        pattern = "**/*" if recursive else "*"
        candidates = sorted(
            (p for p in folder.glob(pattern) if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS),
            key=lambda p: str(p).lower(),
        )
        return self.add_files(candidates)

    def remove_indices(self, indices: Iterable[int]) -> bool:
        """선택한 인덱스의 곡을 제거합니다. 현재 재생 중이던 곡이 제거되면 True를 반환합니다."""
        to_remove = {idx for idx in indices if 0 <= idx < len(self.tracks)}
        if not to_remove:
            return False

        current_removed = self.current_index in to_remove
        index_map: dict[int, int] = {}
        new_tracks: list[Path] = []
        for old_idx, track in enumerate(self.tracks):
            if old_idx not in to_remove:
                index_map[old_idx] = len(new_tracks)
                new_tracks.append(track)

        self.tracks = new_tracks
        self._history = [index_map[i] for i in self._history if i in index_map]
        self._shuffle_bag = [index_map[i] for i in self._shuffle_bag if i in index_map]

        if not self.tracks or current_removed:
            self.current_index = None
        elif self.current_index is not None:
            self.current_index = index_map.get(self.current_index)
        return current_removed

    def clear(self) -> None:
        """재생목록을 모두 비웁니다."""
        self.tracks.clear()
        self.current_index = None
        self._history.clear()
        self._shuffle_bag.clear()

    def set_shuffle(self, enabled: bool) -> None:
        """무작위 재생 모드를 설정합니다."""
        self.shuffle = enabled
        self._reset_shuffle_bag()

    def select(self, index: int, *, record_history: bool = True) -> Path:
        """지정한 인덱스의 곡을 현재 곡으로 선택합니다."""
        if not (0 <= index < len(self.tracks)):
            raise IndexError(f"유효하지 않은 곡 인덱스입니다: {index}")
        if record_history and self.current_index is not None and self.current_index != index:
            self._history.append(self.current_index)
        self.current_index = index
        if index in self._shuffle_bag:
            self._shuffle_bag.remove(index)
        return self.tracks[index]

    def current_track(self) -> Path | None:
        """현재 선택된 곡 경로를 반환합니다."""
        if self.current_index is None or not (0 <= self.current_index < len(self.tracks)):
            return None
        return self.tracks[self.current_index]

    def next_track(self) -> Path | None:
        """다음 재생할 곡으로 이동하고 경로를 반환합니다."""
        if not self.tracks:
            self.current_index = None
            return None

        if self.shuffle:
            if not self._shuffle_bag:
                self._reset_shuffle_bag()
            if not self._shuffle_bag:
                # 곡이 1곡뿐인 경우
                self.current_index = 0
                return self.tracks[0]
            pick_pos = self._rng.randrange(len(self._shuffle_bag))
            next_idx = self._shuffle_bag.pop(pick_pos)
            if self.current_index is not None:
                self._history.append(self.current_index)
            self.current_index = next_idx
            return self.tracks[next_idx]

        if self.current_index is None:
            next_idx = 0
        else:
            self._history.append(self.current_index)
            next_idx = (self.current_index + 1) % len(self.tracks)
        self.current_index = next_idx
        return self.tracks[next_idx]

    def prev_track(self) -> Path | None:
        """이전 곡으로 이동하고 경로를 반환합니다."""
        if not self.tracks:
            self.current_index = None
            return None

        if self.shuffle and self._history:
            prev_idx = self._history.pop()
            if 0 <= prev_idx < len(self.tracks):
                self.current_index = prev_idx
                return self.tracks[prev_idx]

        if self.current_index is None:
            prev_idx = 0
        else:
            prev_idx = (self.current_index - 1) % len(self.tracks)
        self.current_index = prev_idx
        return self.tracks[prev_idx]

    def save_playlist(self, target: Path) -> None:
        """재생목록을 파일(.m3u8/.m3u 또는 .json)로 저장합니다."""
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.suffix.lower() == ".json":
            payload = {"version": 1, "tracks": [str(p) for p in self.tracks]}
            target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return

        lines = ["#EXTM3U", *(str(p) for p in self.tracks)]
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def load_playlist(self, source: Path, *, replace: bool = True) -> tuple[int, int]:
        """재생목록 파일을 불러옵니다. (추가된 곡 수, 찾을 수 없는 파일 수)를 반환합니다."""
        if not source.exists():
            raise FileNotFoundError(f"재생목록 파일을 찾을 수 없습니다: {source}")

        if source.suffix.lower() == ".json":
            data = json.loads(source.read_text(encoding="utf-8"))
            raw_entries = [str(item) for item in data.get("tracks", [])]
        else:
            raw_entries = [
                line.strip()
                for line in source.read_text(encoding="utf-8-sig").splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]

        valid_paths: list[Path] = []
        missing_count = 0
        for entry in raw_entries:
            candidate = Path(entry)
            if not candidate.is_absolute():
                candidate = (source.parent / candidate).resolve()
            if candidate.is_file() and candidate.suffix.lower() in SUPPORTED_EXTENSIONS:
                valid_paths.append(candidate)
            else:
                missing_count += 1

        if replace:
            self.clear()
        added = self.add_files(valid_paths)
        return added, missing_count

    def save_session(self, session_file: Path, *, volume: int) -> None:
        """마지막 재생목록과 설정(무작위 여부, 볼륨, 선택 위치)을 저장합니다."""
        session_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "tracks": [str(p) for p in self.tracks],
            "current_index": self.current_index,
            "shuffle": self.shuffle,
            "volume": max(0, min(100, volume)),
        }
        session_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_session(self, session_file: Path) -> dict[str, int | bool]:
        """저장된 마지막 세션을 복원하고 복원된 설정(volume, shuffle)을 반환합니다."""
        defaults: dict[str, int | bool] = {"volume": 80, "shuffle": False}
        if not session_file.exists():
            return defaults

        try:
            data = json.loads(session_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return defaults

        self.clear()
        raw_tracks = [Path(str(p)) for p in data.get("tracks", [])]
        existing_tracks = [p for p in raw_tracks if p.is_file()]
        self.add_files(existing_tracks)

        shuffle = bool(data.get("shuffle", False))
        self.set_shuffle(shuffle)

        saved_idx = data.get("current_index")
        if isinstance(saved_idx, int) and 0 <= saved_idx < len(self.tracks):
            self.select(saved_idx, record_history=False)

        raw_vol = data.get("volume", 80)
        volume = int(raw_vol) if isinstance(raw_vol, (int, float)) else 80
        return {"volume": max(0, min(100, volume)), "shuffle": shuffle}

    def _reset_shuffle_bag(self) -> None:
        self._shuffle_bag = [
            i for i in range(len(self.tracks)) if i != self.current_index
        ]

    @staticmethod
    def _norm_key(path: Path) -> str:
        return str(path.resolve(strict=False)).lower()

