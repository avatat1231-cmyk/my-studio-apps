"""악보 데이터 모델(ScoreData/ScoreTrack/ScoreNote) 및 MIDI/MusicXML 입출력."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import mido


@dataclass
class ScoreNote:
    """단일 음표 이벤트 (초 단위 시작 시각 및 길이)."""

    pitch: int  # MIDI pitch 0..127 (60 = C4)
    start_sec: float
    duration_sec: float
    velocity: int = 88


@dataclass
class ScoreTrack:
    """단일 악기 파트(트랙)."""

    name: str
    channel: int  # 0..15 (9번은 타악기 예약)
    program: int = 0  # GM 악기 번호
    volume: float = 0.85  # 0.0..1.0
    muted: bool = False
    solo: bool = False
    notes: list[ScoreNote] = field(default_factory=list)


@dataclass
class ScoreData:
    """전체 악보 모델."""

    title: str = "제목 없는 악보"
    bpm: float = 110.0
    tracks: list[ScoreTrack] = field(default_factory=list)
    source_path: Path | None = None

    @property
    def total_duration_sec(self) -> float:
        end = 0.0
        for tr in self.tracks:
            for n in tr.notes:
                end = max(end, n.start_sec + n.duration_sec)
        return end

    @property
    def total_notes(self) -> int:
        return sum(len(tr.notes) for tr in self.tracks)

    def active_tracks(self) -> list[ScoreTrack]:
        """솔로/음소거 상태를 반영해 실제 소리 날 트랙 목록을 반환합니다."""
        has_solo = any(tr.solo for tr in self.tracks)
        if has_solo:
            return [tr for tr in self.tracks if tr.solo and not tr.muted]
        return [tr for tr in self.tracks if not tr.muted]

    def export_midi(
        self,
        output_path: Path | str,
        *,
        tempo_scale: float = 1.0,
        transpose: int = 0,
    ) -> Path:
        """현재 악기 지정·템포·이조 설정을 반영해 표준 MIDI(.mid) 파일로 저장합니다."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        ticks_per_beat = 480
        eff_bpm = max(30.0, min(300.0, self.bpm * max(0.25, tempo_scale)))
        tempo_us = int(round(60_000_000 / eff_bpm))
        sec_per_tick = (60.0 / eff_bpm) / ticks_per_beat

        mid = mido.MidiFile(ticks_per_beat=ticks_per_beat)
        meta_track = mido.MidiTrack()
        meta_track.append(mido.MetaMessage("set_tempo", tempo=tempo_us, time=0))
        mid.tracks.append(meta_track)

        for idx, tr in enumerate(self.active_tracks()):
            ch = _safe_channel(tr.channel if tr.channel != 9 else idx)
            mtrack = mido.MidiTrack()
            safe_name = tr.name.encode("latin-1", "ignore").decode("latin-1").strip() or f"Track {idx + 1}"
            mtrack.append(mido.MetaMessage("track_name", name=safe_name, time=0))
            mtrack.append(mido.Message("program_change", program=max(0, min(127, tr.program)), channel=ch, time=0))

            events: list[tuple[int, int, mido.Message]] = []
            for note in tr.notes:
                pitch = max(0, min(127, note.pitch + transpose))
                vel = max(1, min(127, int(round(note.velocity * tr.volume))))
                t_on = max(0, int(round((note.start_sec / max(0.25, tempo_scale)) / sec_per_tick)))
                t_off = max(
                    t_on + 1,
                    int(round(((note.start_sec + note.duration_sec) / max(0.25, tempo_scale)) / sec_per_tick)),
                )
                events.append((t_on, 1, mido.Message("note_on", note=pitch, velocity=vel, channel=ch, time=0)))
                events.append((t_off, 0, mido.Message("note_off", note=pitch, velocity=0, channel=ch, time=0)))

            events.sort(key=lambda e: (e[0], e[1]))
            last_tick = 0
            for tick, _order, msg in events:
                msg.time = max(0, tick - last_tick)
                last_tick = tick
                mtrack.append(msg)
            mid.tracks.append(mtrack)

        mid.save(str(out))
        return out


def _safe_channel(idx: int) -> int:
    """타악기 채널(9)을 피해 0..15 사이 멜로디 MIDI 채널을 할당합니다."""
    ch = idx % 15
    return ch if ch < 9 else ch + 1


def load_midi_file(path: Path | str) -> ScoreData:
    """MIDI(.mid/.midi) 파일을 ScoreData로 불러옵니다."""
    src = Path(path)
    mid = mido.MidiFile(str(src))
    ticks_per_beat = mid.ticks_per_beat or 480

    # 1. 전역 템포 맵 구축 (tick -> tempo_us)
    tempo_events: list[tuple[int, int]] = [(0, 500_000)]
    for tr in mid.tracks:
        cur_tick = 0
        for msg in tr:
            cur_tick += msg.time
            if msg.type == "set_tempo":
                tempo_events.append((cur_tick, msg.tempo))
    tempo_events.sort(key=lambda x: x[0])

    first_bpm = 60_000_000 / tempo_events[0][1]

    def tick_to_sec(target_tick: int) -> float:
        sec = 0.0
        prev_tick = 0
        prev_tempo = 500_000
        for t_tick, t_val in tempo_events:
            if t_tick >= target_tick:
                break
            if t_tick > prev_tick:
                sec += (t_tick - prev_tick) * (prev_tempo / 1_000_000.0) / ticks_per_beat
                prev_tick = t_tick
            prev_tempo = t_val
        if target_tick > prev_tick:
            sec += (target_tick - prev_tick) * (prev_tempo / 1_000_000.0) / ticks_per_beat
        return sec

    # 2. 트랙별 음표 및 프로그램 추출
    tracks: list[ScoreTrack] = []
    for t_idx, tr in enumerate(mid.tracks):
        cur_tick = 0
        tr_name = ""
        program = 0
        active_notes: dict[tuple[int, int], tuple[float, int]] = {}
        notes: list[ScoreNote] = []

        for msg in tr:
            cur_tick += msg.time
            if msg.type == "track_name" and msg.name:
                tr_name = msg.name.strip()
            elif msg.type == "program_change":
                program = int(msg.program)
            elif msg.type == "note_on" and msg.velocity > 0:
                key = (msg.channel, msg.note)
                active_notes[key] = (tick_to_sec(cur_tick), int(msg.velocity))
            elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                key = (msg.channel, msg.note)
                started = active_notes.pop(key, None)
                if started is not None:
                    st_sec, vel = started
                    dur = max(0.05, tick_to_sec(cur_tick) - st_sec)
                    notes.append(ScoreNote(pitch=int(msg.note), start_sec=st_sec, duration_sec=dur, velocity=vel))

        if notes:
            notes.sort(key=lambda n: (n.start_sec, n.pitch))
            label = tr_name or f"파트 {len(tracks) + 1}"
            tracks.append(
                ScoreTrack(
                    name=label,
                    channel=_safe_channel(len(tracks)),
                    program=program,
                    notes=notes,
                )
            )

    return ScoreData(
        title=src.stem,
        bpm=round(first_bpm, 1),
        tracks=tracks,
        source_path=src,
    )


def score_from_music21(score, *, default_title: str = "악보", source_path: Path | None = None) -> ScoreData:
    """이미 파싱된 music21 Score 객체를 ScoreData로 변환합니다."""
    # 템포 추출
    bpm = 110.0
    marks = score.metronomeMarkBoundaries()
    if marks and marks[0][2] is not None and marks[0][2].number:
        bpm = float(marks[0][2].number)
    sec_per_quarter = 60.0 / max(30.0, bpm)

    parts = list(score.parts) if hasattr(score, "parts") and score.parts else [score]
    tracks: list[ScoreTrack] = []

    for idx, part in enumerate(parts):
        part_name = getattr(part, "partName", None) or f"파트 {idx + 1}"
        inst = part.getInstrument(returnDefault=False)
        program = 0
        if inst is not None and inst.midiProgram is not None:
            program = max(0, min(127, int(inst.midiProgram)))

        notes: list[ScoreNote] = []
        for elem in part.flatten().notes:
            offset_sec = float(elem.offset) * sec_per_quarter
            dur_sec = max(0.06, float(elem.quarterLength) * sec_per_quarter)
            vel = 88
            if getattr(elem, "volume", None) is not None and elem.volume.velocity is not None:
                vel = max(1, min(127, int(elem.volume.velocity)))
            if elem.isNote:
                notes.append(
                    ScoreNote(
                        pitch=int(elem.pitch.midi),
                        start_sec=offset_sec,
                        duration_sec=dur_sec,
                        velocity=vel,
                    )
                )
            elif elem.isChord:
                for p in elem.pitches:
                    notes.append(
                        ScoreNote(
                            pitch=int(p.midi),
                            start_sec=offset_sec,
                            duration_sec=dur_sec,
                            velocity=vel,
                        )
                    )

        if notes:
            notes.sort(key=lambda n: (n.start_sec, n.pitch))
            tracks.append(
                ScoreTrack(
                    name=str(part_name),
                    channel=_safe_channel(len(tracks)),
                    program=program,
                    notes=notes,
                )
            )

    title = default_title
    if getattr(score, "metadata", None) and score.metadata.title:
        title = str(score.metadata.title)

    return ScoreData(title=title, bpm=round(bpm, 1), tracks=tracks, source_path=source_path)


def load_musicxml_file(path: Path | str) -> ScoreData:
    """MusicXML(.xml/.musicxml/.mxl) 파일을 music21로 파싱해 ScoreData로 변환합니다."""
    import music21

    src = Path(path)
    score = music21.converter.parse(str(src))
    return score_from_music21(score, default_title=src.stem, source_path=src)


def create_sample_score() -> ScoreData:
    """앱에서 즉시 악기별 음색을 테스트할 수 있는 내장 샘플 악보(작은 별 2파트)를 생성합니다."""
    beat = 0.5  # 120 BPM
    melody_seq = [
        (60, 1), (60, 1), (67, 1), (67, 1), (69, 1), (69, 1), (67, 2),
        (65, 1), (65, 1), (64, 1), (64, 1), (62, 1), (62, 1), (60, 2),
    ]
    bass_seq = [
        (48, 2), (55, 2), (53, 2), (55, 2),
        (53, 2), (48, 2), (55, 2), (48, 2),
    ]

    melody_notes: list[ScoreNote] = []
    t = 0.0
    for pitch, beats in melody_seq:
        melody_notes.append(ScoreNote(pitch=pitch, start_sec=t, duration_sec=beats * beat * 0.92, velocity=95))
        t += beats * beat

    bass_notes: list[ScoreNote] = []
    t = 0.0
    for pitch, beats in bass_seq:
        bass_notes.append(ScoreNote(pitch=pitch, start_sec=t, duration_sec=beats * beat * 0.92, velocity=75))
        t += beats * beat

    return ScoreData(
        title="샘플 악보 — 작은 별 (2파트)",
        bpm=120.0,
        tracks=[
            ScoreTrack(name="멜로디 (오른손 / 주선율)", channel=0, program=0, notes=melody_notes),
            ScoreTrack(name="반주 (왼손 / 저음)", channel=1, program=42, notes=bass_notes),
        ],
    )
