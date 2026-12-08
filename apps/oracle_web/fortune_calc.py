"""4대 운세(생년월일시·숫자, 도구·우연성, 외형·신체, 영적 직관·해몽·풍수) 계산 엔진."""

from __future__ import annotations

import datetime
import random
from typing import Any

# ---------------------------------------------------------------------------
# 기본 천간 · 지지 · 오행 상수
# ---------------------------------------------------------------------------
CHEONGAN = ["갑", "을", "병", "정", "무", "기", "경", "신", "임", "계"]
CHEONGAN_HANJA = ["甲", "乙", "丙", "丁", "戊", "己", "庚", "辛", "壬", "癸"]
CHEONGAN_OHAENG = ["목", "목", "화", "화", "토", "토", "금", "금", "수", "수"]
CHEONGAN_YINYANG = ["양", "음", "양", "음", "양", "음", "양", "음", "양", "음"]

JIJI = ["자", "축", "인", "묘", "진", "사", "오", "미", "신", "유", "술", "해"]
JIJI_HANJA = ["子", "丑", "寅", "卯", "辰", "巳", "午", "未", "申", "酉", "戌", "亥"]
JIJI_OHAENG = ["수", "토", "목", "목", "토", "화", "화", "토", "금", "금", "토", "수"]
JIJI_YINYANG = ["양", "음", "양", "음", "양", "음", "양", "음", "양", "음", "양", "음"]
ZODIAC_ANIMALS = ["쥐", "소", "호랑이", "토끼", "용", "뱀", "말", "양", "원숭이", "닭", "개", "돼지"]

OHAENG_GENERATES = {"목": "화", "화": "토", "토": "금", "금": "수", "수": "목"}
OHAENG_OVERCOMES = {"목": "토", "토": "수", "수": "화", "화": "금", "금": "목"}
OHAENG_DESC = {
    "목": "성장, 창의성, 추진력, 인(仁)",
    "화": "열정, 표현력, 명예, 예(禮)",
    "토": "중재, 신뢰, 포용력, 신(信)",
    "금": "결단력, 원칙, 정밀함, 의(義)",
    "수": "지혜, 유연성, 통찰력, 지(智)",
}

# 절기 근사 시작일 (월별: 인월=2/4 입춘, 묘월=3/6 경칩, ...)
# (월, 일, 지지 인덱스)
SOLAR_TERM_STARTS = [
    (1, 6, 1),   # 소한 -> 축월(1)
    (2, 4, 2),   # 입춘 -> 인월(2)
    (3, 6, 3),   # 경칩 -> 묘월(3)
    (4, 5, 4),   # 청명 -> 진월(4)
    (5, 6, 5),   # 입하 -> 사월(5)
    (6, 6, 6),   # 망종 -> 오월(6)
    (7, 7, 7),   # 소서 -> 미월(7)
    (8, 8, 8),   # 입추 -> 신월(8)
    (9, 8, 9),   # 백로 -> 유월(9)
    (10, 8, 10), # 한로 -> 술월(10)
    (11, 7, 11), # 입동 -> 해월(11)
    (12, 7, 0),  # 대설 -> 자월(0)
]


def _julian_day_number(year: int, month: int, day: int) -> int:
    """그레고리력 날짜를 율리우스 적일(JDN) 정수로 변환."""
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    return day + (153 * m + 2) // 5 + 365 * y + y // 4 - y // 100 + y // 400 - 32045


def _get_ten_god(day_stem_idx: int, target_stem_idx: int) -> str:
    """일간 대비 대상 천간의 십신(十神) 계산."""
    day_el = CHEONGAN_OHAENG[day_stem_idx]
    tgt_el = CHEONGAN_OHAENG[target_stem_idx]
    same_yy = CHEONGAN_YINYANG[day_stem_idx] == CHEONGAN_YINYANG[target_stem_idx]

    if day_el == tgt_el:
        return "비견" if same_yy else "겁재"
    if OHAENG_GENERATES[day_el] == tgt_el:
        return "식신" if same_yy else "상관"
    if OHAENG_OVERCOMES[day_el] == tgt_el:
        return "편재" if same_yy else "정재"
    if OHAENG_OVERCOMES[tgt_el] == day_el:
        return "편관" if same_yy else "정관"
    return "편인" if same_yy else "정인"


# 1900~2100 음력-양력 변환 테이블 (상위4비트: 윤달 대소, 중위12비트: 1~12월 대소(30/29일), 하위4비트: 윤달 월)
LUNAR_INFO = [
    0x04BD8, 0x04AE0, 0x0A570, 0x054D5, 0x0D260, 0x0D950, 0x16554, 0x056A0, 0x09AD0, 0x055D2,
    0x04AE0, 0x0A5B6, 0x0A4D0, 0x0D250, 0x1D255, 0x0B540, 0x0D6A0, 0x0ADA2, 0x095B0, 0x14977,
    0x04970, 0x0A4B0, 0x0B4B5, 0x06A50, 0x06D40, 0x1AB54, 0x02B60, 0x09570, 0x052F2, 0x04970,
    0x06566, 0x0D4A0, 0x0EA50, 0x06E95, 0x05AD0, 0x02B60, 0x186E3, 0x092E0, 0x1C8D7, 0x0C950,
    0x0D4A0, 0x1D8A6, 0x0B550, 0x056A0, 0x1A5B4, 0x025D0, 0x092D0, 0x0D2B2, 0x0A950, 0x0B557,
    0x06CA0, 0x0B550, 0x15355, 0x04DA0, 0x0A5B0, 0x14573, 0x052B0, 0x0A9A8, 0x0E950, 0x06AA0,
    0x0AEA6, 0x0AB50, 0x04B60, 0x0AAE4, 0x0A570, 0x05260, 0x0F263, 0x0D950, 0x05B57, 0x056A0,
    0x096D0, 0x04DD5, 0x04AD0, 0x0A4D0, 0x0D4D4, 0x0D250, 0x0D558, 0x0B540, 0x0B6A0, 0x195A6,
    0x095B0, 0x049B0, 0x0A974, 0x0A4B0, 0x0B27A, 0x06A50, 0x06D40, 0x0AF46, 0x0AB60, 0x09570,
    0x04AF5, 0x04970, 0x064B0, 0x074A3, 0x0EA50, 0x06B58, 0x055C0, 0x0AB60, 0x096D5, 0x092E0,
    0x0C960, 0x0D954, 0x0D4A0, 0x0DA50, 0x07552, 0x056A0, 0x0ABB7, 0x025D0, 0x092D0, 0x0CAB5,
    0x0A950, 0x0B4A0, 0x0BAA4, 0x0AD50, 0x055D9, 0x04BA0, 0x0A5B0, 0x15176, 0x052B0, 0x0A930,
    0x07954, 0x06AA0, 0x0AD50, 0x05B52, 0x04B60, 0x0A6E6, 0x0A4E0, 0x0D260, 0x0EA65, 0x0D530,
    0x05AA0, 0x076A3, 0x096D0, 0x04AFB, 0x04AD0, 0x0A4D0, 0x1D0B6, 0x0D250, 0x0D520, 0x0DD45,
    0x0B5A0, 0x056D0, 0x055B2, 0x049B0, 0x0A577, 0x0A4B0, 0x0AA50, 0x1B255, 0x06D20, 0x0ADA0,
    0x14B63, 0x09370, 0x049F8, 0x04970, 0x064B0, 0x168A6, 0x0EA50, 0x06B20, 0x1A6C4, 0x0AAE0,
    0x0A2E0, 0x0D2E3, 0x0C960, 0x0D557, 0x0D4A0, 0x0DA50, 0x05D55, 0x056A0, 0x0A6D0, 0x055D4,
    0x052D0, 0x0A9B8, 0x0A950, 0x0B4A0, 0x0B6A6, 0x0AD50, 0x055A0, 0x0ABA4, 0x0A5B0, 0x052B0,
    0x0B273, 0x06930, 0x07337, 0x06AA0, 0x0AD50, 0x14B55, 0x04B60, 0x0A570, 0x054E4, 0x0D160,
    0x0E968, 0x0D520, 0x0DAA0, 0x16AA6, 0x056D0, 0x04AE0, 0x0A9D4, 0x0A2D0, 0x0D150, 0x0F252,
    0x0D520,
]


def _lunar_leap_month(year: int) -> int:
    return LUNAR_INFO[year - 1900] & 0xF


def _lunar_leap_days(year: int) -> int:
    if _lunar_leap_month(year):
        return 30 if (LUNAR_INFO[year - 1900] & 0x10000) else 29
    return 0


def _lunar_month_days(year: int, month: int) -> int:
    return 30 if (LUNAR_INFO[year - 1900] & (0x10000 >> month)) else 29


def _lunar_year_days(year: int) -> int:
    total = 348
    info = LUNAR_INFO[year - 1900]
    mask = 0x8000
    while mask > 0x8:
        if info & mask:
            total += 1
        mask >>= 1
    return total + _lunar_leap_days(year)


def lunar_to_solar(year: int, month: int, day: int, is_leap: bool = False) -> tuple[int, int, int]:
    """음력 날짜(1900~2100)를 양력 (year, month, day)로 변환."""
    if not (1900 <= year <= 2100):
        return year, month, day
    offset = 0
    for y in range(1900, year):
        offset += _lunar_year_days(y)

    leap_m = _lunar_leap_month(year)
    for m in range(1, month):
        offset += _lunar_month_days(year, m)
        if leap_m and m == leap_m:
            offset += _lunar_leap_days(year)
    if is_leap and leap_m == month:
        offset += _lunar_month_days(year, month)

    offset += day - 1
    solar_date = datetime.date(1900, 1, 31) + datetime.timedelta(days=offset)
    return solar_date.year, solar_date.month, solar_date.day


# ---------------------------------------------------------------------------
# 1. 생년월일시 · 숫자 기반 운세
# ---------------------------------------------------------------------------
def calc_saju_palja(
    year: int,
    month: int,
    day: int,
    hour: int = 12,
    minute: int = 0,
    calendar_type: str = "solar",
    gender: str = "unknown",
) -> dict[str, Any]:
    """사주팔자(명리학) 계산. 음력 입력 시 양력으로 변환한 뒤 절기 및 율리우스 적일 기반 산출."""
    solar_year, solar_month, solar_day = (
        lunar_to_solar(year, month, day) if calendar_type == "lunar" else (year, month, day)
    )

    # 입춘(2/4) 이전 출생은 전년도로 연주 계산
    saju_year = solar_year - 1 if (solar_month, solar_day) < (2, 4) else solar_year
    year_stem = (saju_year - 4) % 10
    year_branch = (saju_year - 4) % 12

    # 절기 기준 월지 결정
    month_branch = 0  # 기본 자월
    for term_m, term_d, br_idx in reversed(SOLAR_TERM_STARTS):
        if (solar_month, solar_day) >= (term_m, term_d):
            month_branch = br_idx
            break
    # 월간(오호둔법): 갑/기년 -> 병인월(2) 시작
    yin_month_stem = ((year_stem % 5) * 2 + 2) % 10
    month_offset = (month_branch - 2) % 12
    month_stem = (yin_month_stem + month_offset) % 10

    # 일주: 율리우스 적일 기준 (1900-01-01 = JDN 2415021 = 갑술일, stem=0, branch=10)
    jdn = _julian_day_number(solar_year, solar_month, solar_day)
    # 야자시(23:30 이후) 보정은 안내만 하고 기본 23시 이후는 자시 처리
    day_stem = (jdn + 9) % 10
    day_branch = (jdn + 1) % 12

    # 시지: 23:00~01:00=자(0), 01:00~03:00=축(1), ...
    total_minutes = hour * 60 + minute
    hour_branch = ((total_minutes + 60) // 120) % 12
    # 시간(오서둔법): 갑/기일 -> 갑자시(0) 시작
    zi_hour_stem = ((day_stem % 5) * 2) % 10
    hour_stem = (zi_hour_stem + hour_branch) % 10

    pillars = [
        {"name": "년주(조상/초년)", "stem": year_stem, "branch": year_branch},
        {"name": "월주(부모/청년)", "stem": month_stem, "branch": month_branch},
        {"name": "일주(본인/배우자)", "stem": day_stem, "branch": day_branch},
        {"name": "시주(자녀/말년)", "stem": hour_stem, "branch": hour_branch},
    ]

    ohaeng_counts = {"목": 0, "화": 0, "토": 0, "금": 0, "수": 0}
    formatted_pillars = []
    for p in pillars:
        s, b = p["stem"], p["branch"]
        s_el = CHEONGAN_OHAENG[s]
        b_el = JIJI_OHAENG[b]
        ohaeng_counts[s_el] += 1
        ohaeng_counts[b_el] += 1
        formatted_pillars.append(
            {
                "name": p["name"],
                "hangul": f"{CHEONGAN[s]}{JIJI[b]}",
                "hanja": f"{CHEONGAN_HANJA[s]}{JIJI_HANJA[b]}",
                "stem_ohaeng": s_el,
                "branch_ohaeng": b_el,
                "ten_god": "일간(본원)" if "일주" in p["name"] else _get_ten_god(day_stem, s),
            }
        )

    day_el = CHEONGAN_OHAENG[day_stem]
    # 간이 신강/신약 및 용신 추정: 일간 + 인성(생조) vs 비겁/식상/재관
    support_el = [k for k, v in OHAENG_GENERATES.items() if v == day_el][0]
    support_score = ohaeng_counts[day_el] + ohaeng_counts[support_el]
    is_strong = support_score >= 4
    lacking = min(ohaeng_counts.items(), key=lambda x: x[1])[0]
    if is_strong:
        yongshin = OHAENG_GENERATES[day_el]  # 식상으로 설기
    else:
        yongshin = support_el  # 인성으로 생조

    # 대운 순행/역행
    year_yang = CHEONGAN_YINYANG[year_stem] == "양"
    if gender == "male":
        daewoon_dir = "순행(順行)" if year_yang else "역행(逆行)"
    elif gender == "female":
        daewoon_dir = "역행(逆行)" if year_yang else "순행(順行)"
    else:
        daewoon_dir = "성별 미지정 (양남음녀 순행 / 음남양녀 역행)"

    return {
        "method": "사주팔자 (명리학)",
        "birth_input": f"{year}-{month:02d}-{day:02d} {hour:02d}:{minute:02d} ({calendar_type})",
        "solar_date": f"{solar_year}-{solar_month:02d}-{solar_day:02d}",
        "note": f"음력 입력을 양력({solar_year}-{solar_month:02d}-{solar_day:02d})으로 변환 후 절기·일진 산출"
        if calendar_type == "lunar"
        else "양력 절기 및 율리우스 적일 기반 정밀 산출",
        "zodiac_animal": ZODIAC_ANIMALS[year_branch],
        "day_master": f"{CHEONGAN[day_stem]}({CHEONGAN_HANJA[day_stem]}, {CHEONGAN_YINYANG[day_stem]}{day_el})",
        "pillars": formatted_pillars,
        "ohaeng_counts": ohaeng_counts,
        "strength": "신강(身强) 경향" if is_strong else "신약(身弱) 경향",
        "yongshin_hint": f"{yongshin} ({OHAENG_DESC[yongshin]})",
        "lacking_ohaeng": lacking,
        "daewoon_direction": daewoon_dir,
    }


def calc_tojeong_bigyeol(year: int, month: int, day: int, target_year: int | None = None) -> dict[str, Any]:
    """토정비결 1년 신수(상괘·중괘·하괘) 계산."""
    if target_year is None:
        target_year = datetime.date.today().year

    age = max(1, target_year - year + 1)
    # 태세수(연도) + 나이 기반 상괘(1~8), 월건 기반 중괘(1~6), 일진 기반 하괘(1~3)
    target_branch_num = ((target_year - 4) % 12) + 1
    upper = ((age + target_branch_num) % 8) or 8
    middle = ((month + ((target_year - 4) % 10) + 1) % 6) or 6
    lower = ((day + month + target_branch_num) % 3) or 3
    gua_code = f"{upper}{middle}{lower}"

    upper_themes = {
        1: "건(乾) — 하늘의 기운, 새로운 시작과 리더십",
        2: "태(兌) — 기쁨과 교류, 구설 주의와 화목",
        3: "리(離) — 빛과 지혜, 문서·명예운 상승",
        4: "진(震) — 움직임과 도약, 변화와 결단",
        5: "손(巽) — 바람과 유연함, 인맥과 이동운",
        6: "감(坎) — 깊은 물, 내실 다지기와 신중함",
        7: "간(艮) — 산의 안정, 멈춤과 축적의 때",
        8: "곤(坤) — 대지의 포용, 꾸준한 결실과 조력",
    }
    fortune_tier = ["상길(上吉)", "중길(中吉)", "평길(平吉)"][(upper + middle + lower) % 3]
    month_themes = [
        "새해 설계와 기초 다지기",
        "기운이 트이며 이동·교류가 늘어남",
        "새로운 시도와 문서·계약의 기운",
        "노력이 가시적 성과로 이어지는 시기",
        "대인관계 확장과 협업의 기회",
        "재물 흐름 점검과 실속 챙기기",
        "잠시 호흡을 고르며 체력·건강 관리",
        "하반기 도약을 위한 전략 재정비",
        "결실이 모이고 명예·평판이 오름",
        "중요한 선택과 정리·마무리의 기운",
        "예상 밖의 도움과 안정감 회복",
        "한 해를 갈무리하며 다음 해를 준비",
    ]
    score_details = {
        1: ("대길(大吉)", "막혔던 일이 풀리고 추진하던 계획이 순조롭게 성사됩니다."),
        2: ("순탄(順坦)", "큰 무리 없이 안정적인 흐름이며 꾸준함이 복을 부릅니다."),
        3: ("변화(變化)", "새로운 제안이나 변동수가 있으니 유연하게 대처하면 유리합니다."),
        4: ("신중(愼重)", "성급한 투자·다툼을 피하고 문서와 건강을 한 번 더 살피세요."),
        5: ("귀인(貴人)", "주변의 조력자나 가족·동료의 도움으로 뜻밖의 실마리를 얻습니다."),
    }
    monthly_flow = []
    for m in range(1, 13):
        score = ((upper * 7 + middle * 3 + lower * 2 + m * 3 + (m // 3)) % 5) + 1
        label, detail = score_details[score]
        monthly_flow.append(
            {
                "month": m,
                "score": score,
                "label": label,
                "summary": f"{month_themes[m - 1]}. {detail}",
            }
        )

    return {
        "method": "토정비결 (신수)",
        "target_year": target_year,
        "korean_age": age,
        "gua_code": gua_code,
        "upper_theme": upper_themes[upper],
        "overall_tier": fortune_tier,
        "monthly_flow": monthly_flow,
    }


def calc_western_astrology(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> dict[str, Any]:
    """서양 점성술 (태양 별자리, 원소, 성질, 지배 행성)."""
    signs = [
        ("염소자리", "Capricorn", (1, 19), "흙(Earth)", "활동궁", "토성"),
        ("물병자리", "Aquarius", (2, 18), "공기(Air)", "고정궁", "천왕성"),
        ("물고기자리", "Pisces", (3, 20), "물(Water)", "변통궁", "해왕성"),
        ("양자리", "Aries", (4, 19), "불(Fire)", "활동궁", "화성"),
        ("황소자리", "Taurus", (5, 20), "흙(Earth)", "고정궁", "금성"),
        ("쌍둥이자리", "Gemini", (6, 20), "공기(Air)", "변통궁", "수성"),
        ("게자리", "Cancer", (7, 22), "물(Water)", "활동궁", "달"),
        ("사자자리", "Leo", (8, 22), "불(Fire)", "고정궁", "태양"),
        ("처녀자리", "Virgo", (9, 22), "흙(Earth)", "변통궁", "수성"),
        ("천칭자리", "Libra", (10, 22), "공기(Air)", "활동궁", "금성"),
        ("전갈자리", "Scorpio", (11, 21), "물(Water)", "고정궁", "명왕성"),
        ("사수자리", "Sagittarius", (12, 21), "불(Fire)", "변통궁", "목성"),
    ]
    selected = signs[0]
    for s in signs:
        if (month, day) <= s[2]:
            selected = s
            break
    # 간이 상승궁(Ascendant) 추정: 태양궁 + 출생 시각 오프셋
    sign_names = [s[0] for s in signs]
    sun_idx = sign_names.index(selected[0])
    asc_offset = ((hour - 6) // 2) % 12
    asc_sign = sign_names[(sun_idx + asc_offset) % 12]

    return {
        "method": "서양 점성술 (별자리)",
        "sun_sign": f"{selected[0]} ({selected[1]})",
        "element": selected[3],
        "modality": selected[4],
        "ruling_planet": selected[5],
        "estimated_ascendant": asc_sign,
    }


def calc_ziwei_doushu(year: int, month: int, day: int, hour: int = 12, gender: str = "unknown") -> dict[str, Any]:
    """자미두수 12궁 및 명궁·신궁·주성 추정."""
    palaces = [
        "명궁(命宮)", "형제궁(兄弟)", "부처궁(夫妻)", "자녀궁(子女)",
        "재백궁(財帛)", "질액궁(疾厄)", "천이궁(遷移)", "노복궁(奴僕)",
        "관록궁(官祿)", "전택궁(田宅)", "복덕궁(福德)", "부모궁(父母)",
    ]
    hour_branch = ((hour * 60 + 60) // 120) % 12
    # 인궁(2) 기준 월순행, 시역행으로 명궁 지지 산출
    ming_branch_idx = (2 + (month - 1) - hour_branch) % 12
    shen_branch_idx = (2 + (month - 1) + hour_branch) % 12
    elements_bureau = ["수이국(水二局)", "목삼국(木三局)", "금사국(金四局)", "토오국(土五局)", "화육국(火六局)"]
    bureau = elements_bureau[(ming_branch_idx + year) % 5]
    major_stars = [
        "자미성(제왕·리더십)", "천기성(지혜·기획)", "태양성(광명·봉사)",
        "무곡성(재물·결단)", "천동성(복덕·유연)", "염정성(열정·카리스마)",
        "천부성(안정·재고)", "태음성(섬세·자산)", "탐랑성(다재다능·매력)",
        "거문성(언변·연구)", "천상성(보좌·신뢰)", "천량성(장수·어른)",
        "칠살성(돌파·개척)", "파군성(혁신·변혁)",
    ]
    ming_star = major_stars[(day + ming_branch_idx) % len(major_stars)]
    career_star = major_stars[(day + ming_branch_idx + 4) % len(major_stars)]
    wealth_star = major_stars[(day + ming_branch_idx + 8) % len(major_stars)]

    return {
        "method": "자미두수 (12궁)",
        "ming_palace": f"{JIJI[ming_branch_idx]}궁 ({JIJI_HANJA[ming_branch_idx]})",
        "shen_palace": f"{JIJI[shen_branch_idx]}궁 ({JIJI_HANJA[shen_branch_idx]})",
        "bureau": bureau,
        "ming_star": ming_star,
        "career_star": career_star,
        "wealth_star": wealth_star,
        "palaces_order": palaces,
    }


TEN_GOD_DAILY_PROFILES = {
    "비견": {
        "keywords": ["주체성", "추진력", "독립 판단", "동료 협력"],
        "caution": ["고집으로 인한 의견 충돌", "남과 비교하며 무리하게 앞서 나가는 패턴"],
        "tip": "타인의 시선보다 내가 세운 기준과 일정에 집중하면 성과가 단단해집니다.",
        "score_adj": 4,
    },
    "겁재": {
        "keywords": ["승부수", "돌파력", "경쟁 우위", "결단"],
        "caution": ["충동적인 지출·투자 결정", "감정이 앞선 단정적 말투"],
        "tip": "지출 내역을 한 번 더 확인하고, 중요한 계약·약속은 하루 여유를 두고 확정하세요.",
        "score_adj": -3,
    },
    "식신": {
        "keywords": ["창의력", "꾸준한 실행", "여유와 복록", "표현력"],
        "caution": ["안일함으로 핵심 마감을 미루는 습관", "과식·생활 리듬 흐트러짐"],
        "tip": "아이디어가 자연스럽게 풀리는 날입니다. 떠오른 생각을 글이나 결과물로 바로 남기세요.",
        "score_adj": 9,
    },
    "상관": {
        "keywords": ["예리한 직관", "기획·발표", "틀 깨기", "솔직함"],
        "caution": ["직설적인 표현으로 생기는 구설", "기존 규칙·윗사람과의 마찰"],
        "tip": "통찰력이 날카로운 만큼, 조언이나 비판은 한 번 부드럽게 걸러서 전달하면 빛납니다.",
        "score_adj": 1,
    },
    "편재": {
        "keywords": ["기회 포착", "네트워크", "재물 순환", "유연한 확장"],
        "caution": ["여러 일을 동시에 벌려 집중력이 분산되는 패턴", "검증 없는 유혹·투기성 제안"],
        "tip": "새로운 정보나 사람과의 만남 속에 힌트가 있습니다. 핵심 1~2개만 골라 집중하세요.",
        "score_adj": 7,
    },
    "정재": {
        "keywords": ["안정적 결실", "실속 관리", "신뢰 축적", "정확한 계산"],
        "caution": ["지나친 계산·인색함으로 인한 서운함 유발", "작은 손실에 얽매여 큰 흐름을 놓치는 패턴"],
        "tip": "정리정돈과 재정·업무 점검에 최적의 날입니다. 성실한 마무리가 신뢰로 돌아옵니다.",
        "score_adj": 8,
    },
    "편관": {
        "keywords": ["책임감", "돌파와 해결", "긴장감 있는 집중", "권위"],
        "caution": ["과도한 압박감으로 인한 피로 누적", "억지로 밀어붙이다 생기는 반발"],
        "tip": "어려운 과제도 정면으로 마주하면 해결되는 힘은 있습니다. 중간중간 짧은 휴식을 꼭 챙기세요.",
        "score_adj": -1,
    },
    "정관": {
        "keywords": ["명예·평가", "원칙 준수", "문서·합격운", "균형"],
        "caution": ["완벽주의로 인한 결정 지연", "형식에 얽매여 유연성을 잃는 패턴"],
        "tip": "공적인 일, 보고, 약속을 지키면 주변의 인정과 안정된 흐름이 자연스럽게 따릅니다.",
        "score_adj": 8,
    },
    "편인": {
        "keywords": ["영감·통찰", "특수 분야 탐구", "내면 집중", "독창성"],
        "caution": ["생각이 꼬리를 물며 불안·의심이 커지는 패턴", "현실 실행 없이 고민만 길어짐"],
        "tip": "남다른 시각이 강점인 날입니다. 직관으로 얻은 영감을 작은 실행 1가지로 연결해 보세요.",
        "score_adj": 3,
    },
    "정인": {
        "keywords": ["귀인 도움", "학습·지혜", "회복과 안정", "문서운"],
        "caution": ["수동적으로 기다리기만 하는 의존적 태도", "변화를 두려워해 기회를 넘기는 패턴"],
        "tip": "배움, 조언 구하기, 문서 검토에 길한 날입니다. 믿을 만한 사람의 한마디가 큰 힘이 됩니다.",
        "score_adj": 10,
    },
}


def calc_daily_fortune(
    year: int,
    month: int,
    day: int,
    calendar_type: str = "solar",
    target_date: datetime.date | None = None,
) -> dict[str, Any]:
    """오늘의 일진과 본인 사주 일간을 대조해 현재 강하게 작용하는 키워드 및 주의 패턴 산출."""
    today = target_date or datetime.date.today()
    solar_y, solar_m, solar_d = (
        lunar_to_solar(year, month, day) if calendar_type == "lunar" else (year, month, day)
    )
    birth_jdn = _julian_day_number(solar_y, solar_m, solar_d)
    birth_day_stem = (birth_jdn + 9) % 10
    birth_day_branch = (birth_jdn + 1) % 12

    today_jdn = _julian_day_number(today.year, today.month, today.day)
    today_stem = (today_jdn + 9) % 10
    today_branch = (today_jdn + 1) % 12

    ten_god = _get_ten_god(birth_day_stem, today_stem)
    profile = TEN_GOD_DAILY_PROFILES[ten_god]

    # 지지 관계(충: 6차이, 육합: 합1 또는 합13, 동일: 비화)
    diff = abs(birth_day_branch - today_branch)
    pair_sum = birth_day_branch + today_branch
    if diff == 6:
        branch_rel = "충(沖) — 환경 변화나 일정 변동이 잦을 수 있어 여유 시간이 필요함"
        rel_adj = -5
    elif pair_sum in (1, 13):
        branch_rel = "육합(六合) — 사람·일과의 호흡이 잘 맞고 순조롭게 이어짐"
        rel_adj = 7
    elif birth_day_branch == today_branch:
        branch_rel = "자형·비화 — 자기 주관이 강해지므로 유연함을 더하면 좋음"
        rel_adj = 2
    else:
        branch_rel = "평온(무난) — 큰 충돌 없이 흐름을 스스로 조절하기 좋은 날"
        rel_adj = 3

    today_el = CHEONGAN_OHAENG[today_stem]
    lucky_colors = {"목": "청록·에메랄드", "화": "버건디·코랄", "토": "베이지·골드", "금": "화이트·실버", "수": "네이비·블랙"}
    score = max(62, min(98, 78 + profile["score_adj"] + rel_adj))

    return {
        "method": "오늘의 운세 (일진·키워드·주의패턴)",
        "date": today.isoformat(),
        "today_pillar": f"{CHEONGAN[today_stem]}{JIJI[today_branch]}({CHEONGAN_HANJA[today_stem]}{JIJI_HANJA[today_branch]}) · {today_el}/{JIJI_OHAENG[today_branch]}",
        "birth_day_master": f"{CHEONGAN[birth_day_stem]}({CHEONGAN_HANJA[birth_day_stem]})",
        "daily_ten_god": ten_god,
        "branch_relation": branch_rel,
        "score": score,
        "active_keywords": profile["keywords"],
        "caution_patterns": profile["caution"],
        "action_tip": profile["tip"],
        "lucky_color": lucky_colors[today_el],
    }


def _reduce_number(n: int, keep_masters: bool = True) -> int:
    while n > 9:
        if keep_masters and n in (11, 22, 33):
            return n
        n = sum(int(d) for d in str(n))
    return n


def calc_numerology(year: int, month: int, day: int, name: str = "") -> dict[str, Any]:
    """수비학 (생명수, 개인년수, 이름 수비)."""
    digits = [int(c) for c in f"{year:04d}{month:02d}{day:02d}"]
    life_path = _reduce_number(sum(digits), keep_masters=True)

    current_year = datetime.date.today().year
    py_digits = [int(c) for c in f"{current_year:04d}{month:02d}{day:02d}"]
    personal_year = _reduce_number(sum(py_digits), keep_masters=False)

    meanings = {
        1: "독립, 개척자, 리더십, 창조적 시작",
        2: "협력, 조화, 직관, 외교적 감각",
        3: "표현력, 낙관, 예술성, 소통",
        4: "안정, 구조화, 성실, 현실적 기반",
        5: "자유, 변화, 모험, 다재다능",
        6: "책임, 사랑, 치유, 가정과 공동체",
        7: "탐구, 영성, 분석, 내면의 진리",
        8: "성취, 권위, 물질적 풍요, 실행력",
        9: "완성, 인도주의, 포용, 지혜의 나눔",
        11: "마스터 넘버 11 — 영적 직관과 영감의 메신저",
        22: "마스터 넘버 22 — 위대한 현실 설계자",
        33: "마스터 넘버 33 — 조건 없는 치유와 스승의 수",
    }

    name_num = None
    if name.strip():
        total = sum(ord(ch) for ch in name.strip() if not ch.isspace())
        name_num = _reduce_number(total, keep_masters=True)

    return {
        "method": "수비학 (뉴머롤로지)",
        "life_path_number": life_path,
        "life_path_meaning": meanings.get(life_path, ""),
        "personal_year": personal_year,
        "personal_year_theme": meanings.get(personal_year, ""),
        "name_number": name_num,
    }


# ---------------------------------------------------------------------------
# 2. 도구 · 우연성 기반 운세 (타로, 주역, 룬, 오라클)
# ---------------------------------------------------------------------------
MAJOR_ARCANA = [
    ("0. 바보 (The Fool)", "새로운 시작, 순수함, 모험", "무모함, 망설임, 방향 상실"),
    ("I. 마법사 (The Magician)", "창조력, 실행력, 자원 활용", "기만, 재능 낭비, 자신감 부족"),
    ("II. 여사제 (The High Priestess)", "직관, 내면의 지혜, 비밀", "숨겨진 의도, 직관 무시, 불안"),
    ("III. 여황제 (The Empress)", "풍요, 창조, 모성, 결실", "정체, 과잉 보호, 창작 고갈"),
    ("IV. 황제 (The Emperor)", "질서, 권위, 안정적 리더십", "고집, 통제 과잉, 경직됨"),
    ("V. 교황 (The Hierophant)", "전통, 조언자, 배움과 신뢰", "관습 타파, 편협함, 잘못된 조언"),
    ("VI. 연인 (The Lovers)", "조화, 중요한 선택, 깊은 인연", "불화, 우유부단, 가치관 충돌"),
    ("VII. 전차 (The Chariot)", "강한 추진력, 승리, 목표 달성", "통제 상실, 조급함, 방향 혼선"),
    ("VIII. 힘 (Strength)", "내면의 용기, 인내, 부드러운 통제", "자기 의심, 무기력, 감정 폭발"),
    ("IX. 은둔자 (The Hermit)", "성찰, 고독한 탐구, 내면의 등불", "고립, 외로움, 현실 도피"),
    ("X. 운명의 수레바퀴 (Wheel of Fortune)", "전환점, 행운의 순환, 기회", "예기치 못한 변수, 저항, 지연"),
    ("XI. 정의 (Justice)", "공정, 균형, 인과응보, 명확한 판단", "불균형, 회피, 편향된 시각"),
    ("XII. 매달린 사람 (The Hanged Man)", "관점 전환, 자발적 멈춤, 깨달음", "헛된 희생, 정체, 고집"),
    ("XIII. 죽음 (Death)", "끝과 새로운 시작, 근본적 변화", "변화 거부, 과거 집착, 정체"),
    ("XIV. 절제 (Temperance)", "조화, 치유, 중용과 인내", "과유불급, 불균형, 조급함"),
    ("XV. 악마 (The Devil)", "강렬한 욕망, 유혹, 집착 자각", "속박에서의 해방, 각성, 단절"),
    ("XVI. 탑 (The Tower)", "갑작스런 각성, 허상의 붕괴", "충격 완화, 변화 지연, 두려움"),
    ("XVII. 별 (The Star)", "희망, 영감, 치유와 평온", "실망, 자신감 저하, 단절감"),
    ("XVIII. 달 (The Moon)", "무의식, 꿈, 모호함 속 직관", "혼란 해소, 진실 드러남, 불안 극복"),
    ("XIX. 태양 (The Sun)", "성공, 활력, 명쾌한 기쁨", "일시적 지연, 과신, 흐린 기운"),
    ("XX. 심판 (Judgement)", "부름, 부활, 과거의 정리와 도약", "자기 비판, 망설임, 후회"),
    ("XXI. 세계 (The World)", "완성, 통합, 성취의 순환", "미완성, 마지막 한 걸음 남음"),
]

MINOR_SUITS = [
    ("완드(Wands·불)", "열정·행동·창의"),
    ("컵(Cups·물)", "감정·관계·직관"),
    ("소드(Swords·공기)", "지성·결단·갈등"),
    ("펜타클(Pentacles·흙)", "재물·현실·결실"),
]
MINOR_RANKS = [
    "에이스(Ace)", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "시종(Page)", "기사(Knight)", "여왕(Queen)", "왕(King)",
]


def _build_tarot_deck() -> list[tuple[str, str, str]]:
    deck = list(MAJOR_ARCANA)
    for suit_name, suit_theme in MINOR_SUITS:
        for rank in MINOR_RANKS:
            name = f"{suit_name} {rank}"
            upright = f"{suit_theme} 영역의 순조로운 흐름과 전개"
            reversed_kw = f"{suit_theme} 영역의 지연, 재점검 또는 과도함 주의"
            deck.append((name, upright, reversed_kw))
    return deck


TAROT_DECK = _build_tarot_deck()


def draw_tarot(question: str = "", count: int = 3, seed: int | None = None) -> dict[str, Any]:
    """78장 타로 카드 무작위 추첨."""
    rng = random.Random(seed)
    count = max(1, min(count, 5))
    chosen = rng.sample(TAROT_DECK, count)
    positions = ["현재 상황", "핵심 변수/장애", "조언 및 가까운 미래", "숨은 영향", "최종 결과"]
    cards = []
    for idx, (name, up_kw, rev_kw) in enumerate(chosen):
        is_reversed = rng.choice([False, False, True])  # 약 33% 역방향
        cards.append(
            {
                "position": positions[idx] if idx < len(positions) else f"카드 {idx + 1}",
                "name": name,
                "orientation": "역방향(Reversed)" if is_reversed else "정방향(Upright)",
                "keywords": rev_kw if is_reversed else up_kw,
            }
        )
    return {
        "method": "타로 카드 (78장)",
        "question": question or "전반적인 흐름과 조언",
        "cards": cards,
    }


TRIGRAMS = {
    (1, 1, 1): ("건", "하늘", "天"),
    (0, 1, 1): ("태", "연못", "澤"),
    (1, 0, 1): ("리", "불", "火"),
    (0, 0, 1): ("진", "우레", "雷"),
    (1, 1, 0): ("손", "바람", "風"),
    (0, 1, 0): ("감", "물", "水"),
    (1, 0, 0): ("간", "산", "山"),
    (0, 0, 0): ("곤", "땅", "地"),
}

HEXAGRAM_SUMMARIES = {
    ("건", "건"): ("중천건(重天乾)", "강건한 창조와 도약, 때를 기다리며 덕을 쌓음"),
    ("곤", "곤"): ("중지곤(重地坤)", "포용과 순응, 협력 속에서 큰 안정을 얻음"),
    ("감", "진"): ("수뢰둔(水雷屯)", "초기의 어려움을 딛고 새싹이 트는 시기"),
    ("간", "감"): ("산수몽(山水蒙)", "배움과 스승을 구하며 지혜를 여는 때"),
    ("건", "감"): ("수천수(水天需)", "성급함을 버리고 때가 무르익기를 기다림"),
    ("감", "건"): ("천수송(天水訟)", "다툼을 피하고 중재를 통해 타협점을 찾음"),
    ("리", "건"): ("화천대유(火天大有)", "크게 소유하고 빛나는 성취를 거둠"),
    ("태", "리"): ("택화혁(澤火革)", "낡은 것을 쇄신하고 새로운 질서를 세움"),
}


def cast_iching_hexagram(question: str = "", seed: int | None = None) -> dict[str, Any]:
    """주역 64괘 동전점 (6효 생성 및 변효 판별)."""
    rng = random.Random(seed)
    lines = []
    changing = []
    # 아래(초효)부터 위(상효)까지 6효 생성: 6(노음), 7(소양), 8(소음), 9(노양)
    for pos in range(1, 7):
        val = rng.choices([6, 7, 8, 9], weights=[1, 3, 3, 1])[0]
        is_yang = val in (7, 9)
        is_changing = val in (6, 9)
        lines.append({"line": pos, "value": val, "yang": is_yang, "changing": is_changing})
        if is_changing:
            changing.append(pos)

    lower_bits = tuple(1 if lines[i]["yang"] else 0 for i in range(0, 3))
    upper_bits = tuple(1 if lines[i]["yang"] else 0 for i in range(3, 6))
    lower_tri = TRIGRAMS[lower_bits]
    upper_tri = TRIGRAMS[upper_bits]

    key = (upper_tri[0], lower_tri[0])
    if key in HEXAGRAM_SUMMARIES:
        hex_name, hex_meaning = HEXAGRAM_SUMMARIES[key]
    else:
        hex_name = f"{upper_tri[1]}{lower_tri[1]}({upper_tri[0]}{lower_tri[0]})괘"
        hex_meaning = (
            f"상괘 {upper_tri[1]}({upper_tri[2]})과 하괘 {lower_tri[1]}({lower_tri[2]})이 만나 "
            f"균형과 변화의 조화를 이루는 상"
        )

    return {
        "method": "주역 (64괘 동전점)",
        "question": question or "당면한 선택과 길흉",
        "hexagram_name": hex_name,
        "upper_trigram": f"{upper_tri[0]}({upper_tri[1]})",
        "lower_trigram": f"{lower_tri[0]}({lower_tri[1]})",
        "meaning": hex_meaning,
        "changing_lines": changing,
        "lines": lines,
    }


RUNES = [
    ("ᚠ Fehu (페후)", "풍요, 재물, 새로운 에너지의 순환"),
    ("ᚢ Uruz (우루즈)", "원초적 힘, 건강, 돌파력"),
    ("ᚦ Thurisaz (투리사즈)", "보호, 관문, 신중한 결단"),
    ("ᚨ Ansuz (안수즈)", "지혜, 소통, 영감의 메시지"),
    ("ᚱ Raido (라이도)", "여정, 이동, 올바른 리듬"),
    ("ᚲ Kenaz (케나즈)", "횃불, 통찰, 창조의 불꽃"),
    ("ᚷ Gebo (게보)", "선물, 호혜적 관계, 파트너십"),
    ("ᚹ Wunjo (운요)", "기쁨, 조화, 성취감"),
    ("ᚺ Hagalaz (하갈라즈)", "급격한 변화, 정화, 재구성"),
    ("ᚾ Nauthiz (나우티즈)", "인내, 필요의 자각, 내면 단련"),
    ("ᛁ Isa (이사)", "정지, 고요, 내면 집중의 시기"),
    ("ᛃ Jera (예라)", "수확, 시간의 결실, 정당한 보상"),
    ("ᛇ Eihwaz (에이와즈)", "인내와 연결, 위기 극복의 축"),
    ("ᛈ Perthro (페르트로)", "운명의 주머니, 숨겨진 기회"),
    ("ᛉ Algiz (알기즈)", "수호, 직관적 경고, 영적 방패"),
    ("ᛊ Sowilo (소윌로)", "태양, 승리, 명쾌한 활력"),
    ("ᛏ Tiwaz (티와즈)", "정의, 용기, 목표를 향한 헌신"),
    ("ᛒ Berkano (베르카노)", "탄생, 성장, 돌봄과 회복"),
    ("ᛖ Ehwaz (에와즈)", "신뢰, 진전, 동반자와의 도약"),
    ("ᛗ Mannaz (만나즈)", "인간관계, 협력, 자기 성찰"),
    ("ᛚ Laguz (라구즈)", "흐름, 직관, 무의식의 지혜"),
    ("ᛜ Ingwaz (잉구즈)", "씨앗, 잠재력의 완성, 내적 성숙"),
    ("ᛞ Dagaz (다가즈)", "여명, 극적인 전환점, 밝은 도약"),
    ("ᛟ Othala (오탈라)", "유산, 터전, 근본적 안정"),
]


def draw_runes(question: str = "", count: int = 3, seed: int | None = None) -> dict[str, Any]:
    """엘더 푸타르크 24 룬 문자 추첨."""
    rng = random.Random(seed)
    count = max(1, min(count, 3))
    chosen = rng.sample(RUNES, count)
    labels = ["현재의 흐름", "핵심 과제", "오라클의 조언"]
    runes = []
    for idx, (name, meaning) in enumerate(chosen):
        reversed_flag = rng.choice([False, False, True])
        runes.append(
            {
                "position": labels[idx] if idx < len(labels) else f"룬 {idx + 1}",
                "name": name,
                "orientation": "역위치" if reversed_flag else "정위치",
                "meaning": meaning,
            }
        )
    return {
        "method": "룬 문자 (룬스톤)",
        "question": question or "현재 상황과 조언",
        "runes": runes,
    }


ORACLE_CARDS = [
    ("초지능의 거울", "데이터 너머의 직관이 당신의 선택을 비춥니다. 이미 마음속 답을 알고 있습니다."),
    ("붉은 인장의 서약", "결정의 순간이 왔습니다. 작은 망설임을 접고 한 걸음 내디뎌야 할 때입니다."),
    ("고요한 수면 위의 달", "서두르지 마세요. 수면이 잔잔해져야 달빛이 온전히 비칩니다."),
    ("황금 나침반", "타인의 기준이 아닌, 당신 고유의 북극성을 향해 방향을 다시 맞추세요."),
    ("시간의 정원사", "지금 심은 작은 습관과 선의가 몇 달 뒤 예상치 못한 큰 숲이 됩니다."),
    ("경계의 문지기", "끝나는 인연이나 일에 미련을 두지 마세요. 비워야 새 기운이 들어옵니다."),
    ("별빛의 연금술사", "불편했던 경험이 오히려 당신을 단단하게 만드는 귀한 재료가 됩니다."),
    ("새벽의 전령", "긴 기다림의 끝에 희미한 여명이 밝아오고 있습니다. 희망의 끈을 놓지 마세요."),
]


def draw_oracle_card(question: str = "", seed: int | None = None) -> dict[str, Any]:
    """오라클 카드 추첨."""
    rng = random.Random(seed)
    title, msg = rng.choice(ORACLE_CARDS)
    return {
        "method": "오라클 카드",
        "question": question or "오늘의 영감",
        "card_title": title,
        "message": msg,
    }


# ---------------------------------------------------------------------------
# 3 & 4. 외형(관상·손금·족상) 및 영적 직관(신점·해몽·풍수) 오프라인 분석기
# ---------------------------------------------------------------------------
DREAM_SYMBOLS = {
    "돼지": "재물운과 뜻밖의 횡재수, 풍요로운 결실을 상징합니다.",
    "물": "맑은 물은 재물과 감정 정화, 탁한 물은 마음의 근심 정리를 뜻합니다.",
    "불": "열정, 사업 번창, 명예 상승의 강한 길몽(단, 두려움 없이 타오를수록 길함).",
    "용": "큰 성취, 귀인의 도움, 신분·직위 상승을 알리는 대표적 길몽입니다.",
    "뱀": "지혜, 재물, 혹은 숨겨진 변화와 새로운 기회를 의미합니다.",
    "이빨": "주변 관계나 가족, 건강에 대한 심리적 긴장감과 변화의 신호입니다.",
    "돈": "현실적 욕구, 성취감, 혹은 가치 인정에 대한 기대를 반영합니다.",
    "하늘": "해방감, 높은 이상, 시야가 트이는 새로운 전환점을 뜻합니다.",
    "시험": "자기 평가에 대한 부담감, 준비된 역량을 증명하고 싶은 심리입니다.",
    "집": "자신의 내면 상태, 가정과 기반, 심리적 안정감을 상징합니다.",
}


def analyze_physiognomy_offline(subtype: str, notes: str = "", has_image: bool = False) -> dict[str, Any]:
    """관상·수상(손금)·족상/골상 오프라인 구조화 분석."""
    templates = {
        "face": (
            "관상 (안면 상학)",
            "초년(이마·상정), 중년(눈썹·눈·코·중정), 말년(입·턱·하정)의 균형과 기색(혈색·표정)을 살핍니다.",
        ),
        "palm": (
            "수상 (손금)",
            "생명선(체력·생활력), 두뇌선(사고방식·적성), 감정선(대인·연애 성향), 운명선(진로·전환점)의 흐름을 살핍니다.",
        ),
        "foot_bone": (
            "족상 · 골상",
            "발바닥 아치와 발가락 균형, 골격의 단단함을 통해 타고난 지구력과 말년 복록을 살핍니다.",
        ),
    }
    title, basis = templates.get(subtype, templates["face"])
    return {
        "method": title,
        "image_attached": has_image,
        "notes": notes.strip() or "(추가 메모 없음)",
        "basis": basis,
        "offline_guidance": (
            "사진이 첨부되었으며, AI 연결 시 업로드된 사진의 실제 형태·선·균형을 비전 엔진이 직접 판독합니다. (현재 오프라인 폴백 결과)"
            if has_image
            else "특징 메모를 바탕으로 기본 상학 프레임을 제공합니다. 사진을 함께 올리고 AI 모드를 켜면 정밀 판독이 가능합니다."
        ),
    }


def analyze_spiritual_offline(subtype: str, question: str = "", notes: str = "") -> dict[str, Any]:
    """신점·해몽·풍수지리 오프라인 분석."""
    combined = f"{question} {notes}".strip()
    if subtype == "dream":
        matched = [
            {"symbol": sym, "meaning": desc}
            for sym, desc in DREAM_SYMBOLS.items()
            if sym in combined
        ]
        return {
            "method": "꿈 해몽 (심리·상징 풀이)",
            "question": question or notes or "꿈 내용",
            "matched_symbols": matched,
            "summary": (
                "포착된 핵심 상징을 바탕으로 길흉과 무의식 메시지를 정리했습니다."
                if matched
                else "꿈속의 감정(두려움/평온/기쁨)과 주된 행동이 현실의 심리적 전환점을 비추고 있습니다."
            ),
        }
    if subtype == "fengshui":
        return {
            "method": "풍수지리 (공간·방위 기운)",
            "question": question or "주거/책상 환경 기운 점검",
            "notes": notes.strip() or "(배치 메모 없음)",
            "principles": [
                "현관·출입구 정면의 막힘을 비우고 밝은 조명을 유지하면 생기(生氣) 유입이 좋아집니다.",
                "책상이나 침대는 문을 등지지 않고 대각선으로 시야가 확보되는 배치가 안정적입니다.",
                "물건 적체를 줄이고 환기를 자주 하면 탁한 기운이 순환됩니다.",
            ],
        }
    # shinjeom (AI 신점)
    messages = [
        "지금 고민하는 일은 억지로 밀어붙이기보다, 한 박자 쉬며 사람의 진심을 살필 때 길이 열립니다.",
        "보이지 않던 조력자가 가까이 있습니다. 자존심을 살짝 내려놓고 도움을 청해 보세요.",
        "이미 마음 한편에서 결정을 내렸으면서 확인만 기다리고 있습니다. 첫 직관을 믿으세요.",
        "작은 손실을 두려워해 큰 흐름을 놓치지 마세요. 3주 안팎으로 분위기 반전이 보입니다.",
    ]
    idx = sum(ord(c) for c in (combined or "oracle")) % len(messages)
    return {
        "method": "초지능 AI 신점 (직관 통찰)",
        "question": question or "마음속 답답함과 해답",
        "oracle_message": messages[idx],
    }
