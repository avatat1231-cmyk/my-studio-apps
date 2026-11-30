"""General MIDI (GM) 클래식·현대 악기 카탈로그 및 한글/카테고리 매핑."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class InstrumentInfo:
    program: int  # 0..127 (GM Program number)
    name_ko: str
    name_en: str
    category: str
    timbre_family: str  # piano | strings | woodwind | brass | guitar | eguitar | organ | synth

    @property
    def display_label(self) -> str:
        return f"[{self.category}] {self.name_ko} ({self.name_en})"


# 클래식 + 현대(통기타/전자기타/베이스/신디사이저/일렉피아노/전통악기) 대표 GM 악기 목록
GM_INSTRUMENTS: tuple[InstrumentInfo, ...] = (
    # 1. 피아노 / 건반
    InstrumentInfo(0, "그랜드 피아노", "Acoustic Grand Piano", "피아노/건반", "piano"),
    InstrumentInfo(1, "브라이트 피아노", "Bright Acoustic Piano", "피아노/건반", "piano"),
    InstrumentInfo(2, "일렉트릭 그랜드 피아노", "Electric Grand Piano", "피아노/건반", "piano"),
    InstrumentInfo(3, "홍키통크 피아노", "Honky-tonk Piano", "피아노/건반", "piano"),
    InstrumentInfo(4, "로즈 일렉트릭 피아노", "Electric Piano 1 (Rhodes)", "피아노/건반", "piano"),
    InstrumentInfo(5, "코러스 일렉트릭 피아노 (DX)", "Electric Piano 2 (FM/DX)", "피아노/건반", "piano"),
    InstrumentInfo(6, "하프시코드", "Harpsichord", "피아노/건반", "piano"),
    InstrumentInfo(7, "클라비넷 (펑크 건반)", "Clavinet", "피아노/건반", "piano"),
    InstrumentInfo(8, "첼레스타", "Celesta", "피아노/건반", "piano"),
    InstrumentInfo(9, "글로켄슈필", "Glockenspiel", "피아노/건반", "piano"),
    InstrumentInfo(10, "오르골 (뮤직박스)", "Music Box", "피아노/건반", "piano"),
    InstrumentInfo(11, "비브라폰", "Vibraphone", "피아노/건반", "piano"),
    InstrumentInfo(12, "마림바", "Marimba", "피아노/건반", "piano"),
    InstrumentInfo(13, "실로폰", "Xylophone", "피아노/건반", "piano"),
    # 2. 통기타 / 전자기타
    InstrumentInfo(24, "클래식 통기타 (나일론)", "Acoustic Guitar (nylon)", "통기타/전자기타", "guitar"),
    InstrumentInfo(25, "어쿠스틱 통기타 (스틸)", "Acoustic Guitar (steel)", "통기타/전자기타", "guitar"),
    InstrumentInfo(26, "재즈 전자기타", "Electric Guitar (jazz)", "통기타/전자기타", "guitar"),
    InstrumentInfo(27, "클린 전자기타", "Electric Guitar (clean)", "통기타/전자기타", "guitar"),
    InstrumentInfo(28, "뮤트 전자기타", "Electric Guitar (muted)", "통기타/전자기타", "guitar"),
    InstrumentInfo(29, "오버드라이브 전자기타", "Overdriven Guitar", "통기타/전자기타", "eguitar"),
    InstrumentInfo(30, "디스토션 록 전자기타", "Distortion Guitar", "통기타/전자기타", "eguitar"),
    InstrumentInfo(31, "기타 하모닉스", "Guitar Harmonics", "통기타/전자기타", "guitar"),
    # 3. 베이스
    InstrumentInfo(32, "어쿠스틱 콘트라베이스", "Acoustic Bass", "베이스", "guitar"),
    InstrumentInfo(33, "핑거 일렉베이스", "Electric Bass (finger)", "베이스", "guitar"),
    InstrumentInfo(34, "피크 일렉베이스", "Electric Bass (pick)", "베이스", "guitar"),
    InstrumentInfo(35, "프렛리스 베이스", "Fretless Bass", "베이스", "guitar"),
    InstrumentInfo(36, "슬랩 베이스 1", "Slap Bass 1", "베이스", "eguitar"),
    InstrumentInfo(37, "슬랩 베이스 2", "Slap Bass 2", "베이스", "eguitar"),
    InstrumentInfo(38, "신스 베이스 1", "Synth Bass 1", "베이스", "synth"),
    InstrumentInfo(39, "신스 베이스 2", "Synth Bass 2", "베이스", "synth"),
    # 4. 신디사이저 (리드 / 패드 / 브라스 / 스트링)
    InstrumentInfo(50, "신스 스트링 1", "SynthStrings 1", "신디사이저", "synth"),
    InstrumentInfo(51, "신스 스트링 2", "SynthStrings 2", "신디사이저", "synth"),
    InstrumentInfo(54, "신스 보이스", "Synth Voice", "신디사이저", "synth"),
    InstrumentInfo(62, "신스 브라스 1", "SynthBrass 1", "신디사이저", "synth"),
    InstrumentInfo(63, "신스 브라스 2", "SynthBrass 2", "신디사이저", "synth"),
    InstrumentInfo(80, "스퀘어 리드 신스", "Lead 1 (square)", "신디사이저", "synth"),
    InstrumentInfo(81, "쏘우투스 리드 신스", "Lead 2 (sawtooth)", "신디사이저", "synth"),
    InstrumentInfo(82, "칼리오페 리드 신스", "Lead 3 (calliope)", "신디사이저", "synth"),
    InstrumentInfo(84, "차랑 리드 신스", "Lead 5 (charang)", "신디사이저", "synth"),
    InstrumentInfo(85, "보이스 리드 신스", "Lead 6 (voice)", "신디사이저", "synth"),
    InstrumentInfo(87, "베이스+리드 신스", "Lead 8 (bass + lead)", "신디사이저", "synth"),
    InstrumentInfo(88, "뉴에이지 패드", "Pad 1 (new age)", "신디사이저", "synth"),
    InstrumentInfo(89, "웜(Warm) 아날로그 패드", "Pad 2 (warm)", "신디사이저", "synth"),
    InstrumentInfo(90, "폴리신스 패드", "Pad 3 (polysynth)", "신디사이저", "synth"),
    InstrumentInfo(91, "콰이어(합창) 패드", "Pad 4 (choir)", "신디사이저", "synth"),
    InstrumentInfo(92, "보우드 글래스 패드", "Pad 5 (bowed)", "신디사이저", "synth"),
    InstrumentInfo(95, "스윕 패드", "Pad 8 (sweep)", "신디사이저", "synth"),
    InstrumentInfo(98, "크리스탈 신스 (FX)", "FX 3 (crystal)", "신디사이저", "synth"),
    InstrumentInfo(99, "애트모스피어 신스 (FX)", "FX 4 (atmosphere)", "신디사이저", "synth"),
    InstrumentInfo(102, "에코 드롭 신스 (FX)", "FX 7 (echoes)", "신디사이저", "synth"),
    # 5. 오르간 / 아코디언
    InstrumentInfo(16, "재즈 해먼드 오르간", "Drawbar Organ", "오르간", "organ"),
    InstrumentInfo(17, "퍼커시브 오르간", "Percussive Organ", "오르간", "organ"),
    InstrumentInfo(18, "록 오르간", "Rock Organ", "오르간", "organ"),
    InstrumentInfo(19, "파이프 오르간", "Church Organ", "오르간", "organ"),
    InstrumentInfo(21, "아코디언", "Accordion", "오르간", "organ"),
    InstrumentInfo(22, "하모니카", "Harmonica", "오르간", "organ"),
    InstrumentInfo(23, "탱고 아코디언 (반도네온)", "Tango Accordion", "오르간", "organ"),
    # 6. 현악기 / 합창
    InstrumentInfo(40, "바이올린", "Violin", "현악기/합창", "strings"),
    InstrumentInfo(41, "비올라", "Viola", "현악기/합창", "strings"),
    InstrumentInfo(42, "첼로", "Cello", "현악기/합창", "strings"),
    InstrumentInfo(43, "콘트라베이스", "Contrabass", "현악기/합창", "strings"),
    InstrumentInfo(44, "트레몰로 현악", "Tremolo Strings", "현악기/합창", "strings"),
    InstrumentInfo(45, "피치카토 현악", "Pizzicato Strings", "현악기/합창", "guitar"),
    InstrumentInfo(46, "오케스트라 하프", "Orchestral Harp", "현악기/합창", "guitar"),
    InstrumentInfo(48, "스트링 앙상블 1", "String Ensemble 1", "현악기/합창", "strings"),
    InstrumentInfo(49, "스트링 앙상블 2 (슬로우)", "String Ensemble 2", "현악기/합창", "strings"),
    InstrumentInfo(52, "합창 아(Aahs)", "Choir Aahs", "현악기/합창", "strings"),
    InstrumentInfo(53, "합창 우(Oohs)", "Voice Oohs", "현악기/합창", "strings"),
    # 7. 금관악기
    InstrumentInfo(56, "트럼펫", "Trumpet", "금관악기", "brass"),
    InstrumentInfo(57, "트롬본", "Trombone", "금관악기", "brass"),
    InstrumentInfo(58, "튜바", "Tuba", "금관악기", "brass"),
    InstrumentInfo(59, "뮤트 트럼펫 (재즈)", "Muted Trumpet", "금관악기", "brass"),
    InstrumentInfo(60, "프렌치 호른", "French Horn", "금관악기", "brass"),
    InstrumentInfo(61, "브라스 섹션", "Brass Section", "금관악기", "brass"),
    # 8. 목관악기
    InstrumentInfo(64, "소프라노 색소폰", "Soprano Sax", "목관악기", "woodwind"),
    InstrumentInfo(65, "알토 색소폰", "Alto Sax", "목관악기", "woodwind"),
    InstrumentInfo(66, "테너 색소폰", "Tenor Sax", "목관악기", "woodwind"),
    InstrumentInfo(67, "바리톤 색소폰", "Baritone Sax", "목관악기", "woodwind"),
    InstrumentInfo(68, "오보에", "Oboe", "목관악기", "woodwind"),
    InstrumentInfo(70, "바순", "Bassoon", "목관악기", "woodwind"),
    InstrumentInfo(71, "클라리넷", "Clarinet", "목관악기", "woodwind"),
    InstrumentInfo(72, "피콜로", "Piccolo", "목관악기", "woodwind"),
    InstrumentInfo(73, "플루트", "Flute", "목관악기", "woodwind"),
    InstrumentInfo(74, "리코더", "Recorder", "목관악기", "woodwind"),
    InstrumentInfo(75, "팬플루트", "Pan Flute", "목관악기", "woodwind"),
    InstrumentInfo(79, "오카리나", "Ocarina", "목관악기", "woodwind"),
    # 9. 민속 / 월드 / 기타 타악
    InstrumentInfo(104, "시타르", "Sitar", "월드/특수", "guitar"),
    InstrumentInfo(105, "밴조", "Banjo", "월드/특수", "guitar"),
    InstrumentInfo(107, "고토 (가야금 계열)", "Koto", "월드/특수", "guitar"),
    InstrumentInfo(108, "칼림바", "Kalimba", "월드/특수", "piano"),
    InstrumentInfo(114, "스틸 드럼", "Steel Drums", "월드/특수", "piano"),
)

_BY_PROGRAM: dict[int, InstrumentInfo] = {inst.program: inst for inst in GM_INSTRUMENTS}


def get_instrument_info(program: int) -> InstrumentInfo:
    """GM 프로그램 번호(0..127)에 해당하는 악기 정보를 반환합니다."""
    p = max(0, min(127, int(program)))
    if p in _BY_PROGRAM:
        return _BY_PROGRAM[p]
    if p <= 15:
        fam, cat = "piano", "피아노/건반"
    elif p <= 23:
        fam, cat = "organ", "오르간"
    elif p in (29, 30, 36, 37):
        fam, cat = "eguitar", "통기타/전자기타"
    elif p <= 39:
        fam, cat = "guitar", "기타/베이스"
    elif p <= 55:
        fam, cat = "strings", "현악기/합창"
    elif p <= 63:
        fam, cat = "brass", "금관악기"
    elif p <= 79:
        fam, cat = "woodwind", "목관악기"
    else:
        fam, cat = "synth", "신디사이저"
    return InstrumentInfo(p, f"GM 악기 #{p}", f"GM Program {p}", cat, fam)
