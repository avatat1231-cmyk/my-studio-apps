"""서울열린데이터광장(실시간) · 공공데이터포털(전국) · 목적지 검색(카카오/Nominatim) 데이터 공급자."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any

from apps.parking_helper.models import AppConfig, ParkingLot, haversine_m, sort_parking_lots

_SEOUL_MASTER_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_SEOUL_RT_CACHE: dict[str, tuple[float, dict[str, dict[str, Any]]]] = {}
_SEOUL_MASTER_TTL_SEC = 1800.0  # 마스터(위치·요금) 30분 캐시
_SEOUL_RT_TTL_SEC = 60.0  # 실시간 잔여면수 60초 캐시

# 주요 지역 테스트/데모용 공영주차장 (API 키 미입력 시에도 즉시 체험 가능)
_DEMO_LOTS: list[dict[str, Any]] = [
    # 서울 시청 / 명동 / 광화문
    {
        "lot_id": "demo_seoul_1",
        "name": "서울시청 서소문청사 공영주차장",
        "address": "서울 중구 덕수궁길 15",
        "lat": 37.5644,
        "lng": 126.9756,
        "total_spots": 145,
        "available_spots": 38,
        "base_time_min": 5,
        "base_fee_won": 400,
        "add_time_min": 5,
        "add_fee_won": 400,
        "operating_hours": "평일 08:00~22:00 / 주말 09:00~20:00",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_seoul_2",
        "name": "세종로 공영주차장",
        "address": "서울 종로구 세종대로 189",
        "lat": 37.5734,
        "lng": 126.9760,
        "total_spots": 1260,
        "available_spots": 214,
        "base_time_min": 5,
        "base_fee_won": 430,
        "add_time_min": 5,
        "add_fee_won": 430,
        "operating_hours": "연중무휴 24시간",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_seoul_3",
        "name": "명동 공영노외주차장",
        "address": "서울 중구 퇴계로 131",
        "lat": 37.5612,
        "lng": 126.9859,
        "total_spots": 84,
        "available_spots": 6,
        "base_time_min": 5,
        "base_fee_won": 500,
        "add_time_min": 5,
        "add_fee_won": 500,
        "operating_hours": "09:00~23:00",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_seoul_4",
        "name": "남산동 공영주차장",
        "address": "서울 중구 퇴계로20길 10",
        "lat": 37.5594,
        "lng": 126.9875,
        "total_spots": 62,
        "available_spots": 0,
        "base_time_min": 5,
        "base_fee_won": 350,
        "add_time_min": 5,
        "add_fee_won": 350,
        "operating_hours": "08:00~22:00",
        "is_realtime": True,
    },
    # 강남 / 역삼 / 서초
    {
        "lot_id": "demo_gangnam_1",
        "name": "역삼문화공원 제1호 공영주차장",
        "address": "서울 강남구 테헤란로7길 21",
        "lat": 37.5015,
        "lng": 127.0318,
        "total_spots": 218,
        "available_spots": 47,
        "base_time_min": 5,
        "base_fee_won": 400,
        "add_time_min": 5,
        "add_fee_won": 400,
        "operating_hours": "24시간 운영",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_gangnam_2",
        "name": "언주초교 공영주차장",
        "address": "서울 강남구 역삼로 156",
        "lat": 37.4956,
        "lng": 127.0372,
        "total_spots": 160,
        "available_spots": 19,
        "base_time_min": 5,
        "base_fee_won": 300,
        "add_time_min": 5,
        "add_fee_won": 300,
        "operating_hours": "07:00~22:00",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_gangnam_3",
        "name": "서초구청 공영주차장",
        "address": "서울 서초구 남부순환로 2584",
        "lat": 37.4836,
        "lng": 127.0327,
        "total_spots": 280,
        "available_spots": 92,
        "base_time_min": 30,
        "base_fee_won": 1500,
        "add_time_min": 10,
        "add_fee_won": 500,
        "operating_hours": "평일 08:00~21:00 / 주말 무료개방",
        "is_realtime": True,
    },
    # 잠실 / 여의도 / 홍대
    {
        "lot_id": "demo_jamsil_1",
        "name": "잠실역 환승 공영주차장",
        "address": "서울 송파구 올림픽로 265",
        "lat": 37.5133,
        "lng": 127.1001,
        "total_spots": 357,
        "available_spots": 64,
        "base_time_min": 5,
        "base_fee_won": 400,
        "add_time_min": 5,
        "add_fee_won": 400,
        "operating_hours": "05:00~24:00",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_yeouido_1",
        "name": "여의도 한강공원 제1공영주차장",
        "address": "서울 영등포구 여의동로 330",
        "lat": 37.5284,
        "lng": 126.9329,
        "total_spots": 462,
        "available_spots": 135,
        "base_time_min": 30,
        "base_fee_won": 2000,
        "add_time_min": 10,
        "add_fee_won": 300,
        "operating_hours": "06:00~24:00",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_hongdae_1",
        "name": "홍대입구 공영주차장",
        "address": "서울 마포구 양화로 160",
        "lat": 37.5563,
        "lng": 126.9238,
        "total_spots": 112,
        "available_spots": 11,
        "base_time_min": 5,
        "base_fee_won": 400,
        "add_time_min": 5,
        "add_fee_won": 400,
        "operating_hours": "24시간 운영",
        "is_realtime": True,
    },
    # 경기 / 인천 / 부산
    {
        "lot_id": "demo_suwon_1",
        "name": "수원역 환승센터 공영주차장",
        "address": "경기 수원시 팔달구 덕영대로 924",
        "lat": 37.2659,
        "lng": 127.0001,
        "total_spots": 510,
        "available_spots": 128,
        "base_time_min": 30,
        "base_fee_won": 900,
        "add_time_min": 10,
        "add_fee_won": 400,
        "operating_hours": "24시간 운영",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_pangyo_1",
        "name": "판교역 환승 공영주차장",
        "address": "경기 성남시 분당구 판교역로 160",
        "lat": 37.3948,
        "lng": 127.1112,
        "total_spots": 320,
        "available_spots": 53,
        "base_time_min": 30,
        "base_fee_won": 1000,
        "add_time_min": 10,
        "add_fee_won": 400,
        "operating_hours": "06:00~24:00",
        "is_realtime": True,
    },
    {
        "lot_id": "demo_busan_1",
        "name": "부산역 선상 공영주차장",
        "address": "부산 동구 중앙대로 206",
        "lat": 35.1152,
        "lng": 129.0422,
        "total_spots": 390,
        "available_spots": 81,
        "base_time_min": 30,
        "base_fee_won": 1500,
        "add_time_min": 10,
        "add_fee_won": 500,
        "operating_hours": "24시간 운영",
        "is_realtime": True,
    },
]

_LANDMARK_FALLBACKS: dict[str, tuple[str, float, float]] = {
    "서울시청": ("서울특별시청", 37.5663, 126.9779),
    "시청역": ("시청역 (1·2호선)", 37.5657, 126.9769),
    "강남역": ("강남역 (2호선/신분당선)", 37.4979, 127.0276),
    "역삼역": ("역삼역 (2호선)", 37.5006, 127.0364),
    "선릉역": ("선릉역", 37.5045, 127.0490),
    "삼성역": ("삼성역 / 코엑스", 37.5088, 127.0631),
    "코엑스": ("코엑스 (COEX)", 37.5126, 127.0588),
    "서초구청": ("서초구청", 37.4836, 127.0327),
    "교대역": ("교대역", 37.4934, 127.0146),
    "명동": ("명동역 / 명동거리", 37.5609, 126.9860),
    "광화문": ("광화문광장", 37.5724, 126.9769),
    "종로": ("종각역 / 종로", 37.5702, 126.9830),
    "서울역": ("서울역", 37.5547, 126.9707),
    "용산역": ("용산역", 37.5298, 126.9648),
    "잠실역": ("잠실역 / 롯데월드타워", 37.5133, 127.1001),
    "여의도": ("여의도 한강공원", 37.5284, 126.9329),
    "홍대입구": ("홍대입구역", 37.5572, 126.9245),
    "신촌": ("신촌역", 37.5551, 126.9369),
    "합정역": ("합정역", 37.5495, 126.9138),
    "영등포": ("영등포역", 37.5155, 126.9076),
    "동대문": ("동대문역사문화공원", 37.5651, 127.0079),
    "성수역": ("성수역 / 성수동", 37.5446, 127.0560),
    "건대입구": ("건대입구역", 37.5404, 127.0692),
    "수원역": ("수원역", 37.2659, 127.0001),
    "판교역": ("판교역", 37.3948, 127.1112),
    "서현역": ("서현역 (분당)", 37.3851, 127.1235),
    "인천역": ("인천역 / 차이나타운", 37.4765, 126.6169),
    "송도": ("송도 센트럴파크", 37.3925, 126.6397),
    "일산": ("정발산역 / 일산호수공원", 37.6595, 126.7734),
    "부산역": ("부산역", 35.1152, 129.0422),
    "서면": ("서면역 (부산)", 35.1578, 129.0598),
    "해운대": ("해운대해수욕장", 35.1587, 129.1604),
    "대구역": ("동대구역 / 대구", 35.8797, 128.6285),
    "대전역": ("대전역", 36.3325, 127.4342),
    "광주": ("광주송정역 / 광주", 35.1376, 126.7911),
    "제주": ("제주시청 / 제주공항", 33.4996, 126.5312),
}


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(str(value).strip()))
    except (ValueError, TypeError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(str(value).strip())
    except (ValueError, TypeError):
        return default


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 6.0) -> Any:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "ParkingHelperPWA/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def parse_seoul_parking_rows(
    rows: list[dict[str, Any]],
    realtime_by_code: dict[str, dict[str, Any]] | None = None,
) -> list[ParkingLot]:
    """서울열린데이터광장 GetParkInfo(좌표·요금) + GetParkingInfo(실시간 잔여면수) 행을 ParkingLot으로 변환합니다."""
    rt_map = realtime_by_code or {}
    lots: list[ParkingLot] = []
    seen_codes: set[str] = set()
    for row in rows:
        code = str(row.get("PKLT_CD") or row.get("PARKING_CODE") or "").strip()
        if code and code in seen_codes:
            continue
        if code:
            seen_codes.add(code)

        lat = _safe_float(row.get("LAT"))
        lng = _safe_float(row.get("LOT") or row.get("LNG"))
        if lat == 0.0 or lng == 0.0:
            continue

        rt = rt_map.get(code, {}) if code else {}
        total = _safe_int(rt.get("TPKCT") or row.get("TPKCT") or row.get("CAPACITY"), 0)
        now_cnt_raw = (
            rt.get("NOW_PRK_VHCL_CNT")
            if rt.get("NOW_PRK_VHCL_CNT") not in (None, "")
            else (row.get("NOW_PRK_VHCL_CNT") or row.get("CUR_PARKING"))
        )
        is_rt = str(rt.get("PRK_STTS_YN") or row.get("PRK_STTS_YN") or row.get("QUE_STATUS") or "") in ("1", "Y")
        available: int | None = None
        if is_rt and now_cnt_raw not in (None, ""):
            available = max(0, total - _safe_int(now_cnt_raw, 0))

        base_fee = _safe_int(
            rt.get("BSC_PRK_CRG") or row.get("BSC_PRK_CRG") or row.get("PRK_CRG") or row.get("RATES"), 0
        )
        base_time = _safe_int(
            rt.get("BSC_PRK_HR") or row.get("BSC_PRK_HR") or row.get("PRK_HM") or row.get("TIME_RATE"), 0
        )
        add_fee = _safe_int(
            rt.get("ADD_PRK_CRG") or row.get("ADD_PRK_CRG") or row.get("ADD_CRG") or row.get("ADD_RATES"), 0
        )
        add_time = _safe_int(
            rt.get("ADD_PRK_HR")
            or row.get("ADD_PRK_HR")
            or row.get("ADD_UNIT_TM_MNT")
            or row.get("ADD_TIME_RATE"),
            0,
        )
        pay_yn = str(rt.get("PAY_YN_NM") or row.get("PAY_YN_NM") or row.get("CHGD_FREE_NM") or row.get("PAY_NM") or "")
        is_free = ("무료" in pay_yn) or (base_fee == 0 and add_fee == 0)

        wd_begin = str(rt.get("WD_OPER_BGNG_TM") or row.get("WD_OPER_BGNG_TM") or row.get("WEEKDAY_BEGIN_TIME") or "").strip()
        wd_end = str(rt.get("WD_OPER_END_TM") or row.get("WD_OPER_END_TM") or row.get("WEEKDAY_END_TIME") or "").strip()
        op_hours = (
            f"평일 {wd_begin[:2]}:{wd_begin[2:]}~{wd_end[:2]}:{wd_end[2:]}"
            if len(wd_begin) == 4 and len(wd_end) == 4
            else "운영시간 확인"
        )

        lots.append(
            ParkingLot(
                lot_id=f"seoul_{code or len(lots)}",
                name=str(row.get("PKLT_NM") or row.get("PARKING_NAME") or "서울 공영주차장").strip(),
                address=str(row.get("ADDR") or "").strip(),
                lat=lat,
                lng=lng,
                total_spots=total,
                available_spots=available,
                base_time_min=base_time,
                base_fee_won=base_fee,
                add_time_min=add_time,
                add_fee_won=add_fee,
                operating_hours=op_hours,
                is_realtime=available is not None,
                is_free=is_free,
                source="seoul_realtime" if available is not None else "seoul_public",
                updated_at=str(rt.get("NOW_PRK_VHCL_UPDT_TM") or row.get("NOW_PRK_VHCL_UPDT_TM") or row.get("CUR_PARKING_TIME") or ""),
            )
        )
    return lots


def parse_public_data_items(items: list[dict[str, Any]]) -> list[ParkingLot]:
    """공공데이터포털 전국주차장정보표준데이터 응답 항목을 ParkingLot으로 변환합니다."""
    lots: list[ParkingLot] = []
    for item in items:
        if "공영" not in str(item.get("prkplceSe", "공영")):
            continue
        lat = _safe_float(item.get("latitude"))
        lng = _safe_float(item.get("longitude"))
        if lat == 0.0 or lng == 0.0:
            continue

        base_fee = _safe_int(item.get("basicCharge"), 0)
        base_time = _safe_int(item.get("basicTime"), 0)
        add_fee = _safe_int(item.get("addUnitCharge"), 0)
        add_time = _safe_int(item.get("addUnitTime"), 0)
        is_free = ("무료" in str(item.get("parkingchrgeInfo", ""))) or (base_fee == 0 and add_fee == 0)

        op_start = str(item.get("weekdayOperOpenHhmm") or "").strip()
        op_end = str(item.get("weekdayOperColseHhmm") or "").strip()
        op_hours = f"평일 {op_start}~{op_end}" if op_start and op_end else "운영시간 확인"

        lots.append(
            ParkingLot(
                lot_id=f"nat_{item.get('prkplceNo', len(lots))}",
                name=str(item.get("prkplceNm") or "공영주차장").strip(),
                address=str(item.get("rdnmadr") or item.get("lnmadr") or "").strip(),
                lat=lat,
                lng=lng,
                total_spots=_safe_int(item.get("prkcmprt"), 0),
                available_spots=None,
                base_time_min=base_time,
                base_fee_won=base_fee,
                add_time_min=add_time,
                add_fee_won=add_fee,
                operating_hours=op_hours,
                is_realtime=False,
                is_free=is_free,
                source="public_data",
            )
        )
    return lots


def _fetch_seoul_paginated(api_key: str, service_name: str, max_rows: int = 5000) -> list[dict[str, Any]]:
    key_enc = urllib.parse.quote(api_key, safe="")
    all_rows: list[dict[str, Any]] = []
    start = 1
    page_size = 1000
    total_count = 1000

    while start <= total_count and start <= max_rows:
        end = start + page_size - 1
        url = f"http://openapi.seoul.go.kr:8088/{key_enc}/json/{service_name}/{start}/{end}/"
        data = _http_get_json(url, timeout=10.0)
        if "RESULT" in data and service_name not in data:
            res = data["RESULT"]
            raise RuntimeError(f"{res.get('CODE', '')}: {res.get('MESSAGE', '인증키 오류')}")
        body = data.get(service_name, {})
        res_info = body.get("RESULT", {})
        if res_info.get("CODE") not in (None, "INFO-000"):
            if start == 1:
                raise RuntimeError(f"{res_info.get('CODE')}: {res_info.get('MESSAGE')}")
            break
        total_count = _safe_int(body.get("list_total_count"), 0)
        rows = body.get("row", [])
        if not rows:
            break
        all_rows.extend(rows)
        start += page_size
    return all_rows


def fetch_seoul_realtime_lots(api_key: str) -> list[ParkingLot]:
    """서울열린데이터광장 GetParkInfo(2,200+곳 좌표/요금)와 GetParkingInfo(실시간 잔여면수)를 결합 조회합니다."""
    if not api_key:
        return []
    now = time.monotonic()

    # 1. 마스터 목록(GetParkInfo: 좌표·요금·총면수) — 30분 캐시
    master_cached = _SEOUL_MASTER_CACHE.get(api_key)
    if master_cached and (now - master_cached[0]) < _SEOUL_MASTER_TTL_SEC:
        master_rows = master_cached[1]
    else:
        master_rows = _fetch_seoul_paginated(api_key, "GetParkInfo", max_rows=5000)
        _SEOUL_MASTER_CACHE[api_key] = (now, master_rows)

    # 2. 실시간 주차대수(GetParkingInfo: 현재 주차차량수) — 60초 캐시
    rt_cached = _SEOUL_RT_CACHE.get(api_key)
    if rt_cached and (now - rt_cached[0]) < _SEOUL_RT_TTL_SEC:
        rt_map = rt_cached[1]
    else:
        try:
            rt_rows = _fetch_seoul_paginated(api_key, "GetParkingInfo", max_rows=2000)
            rt_map = {
                str(r.get("PKLT_CD") or "").strip(): r
                for r in rt_rows
                if str(r.get("PKLT_CD") or "").strip()
            }
        except Exception:
            rt_map = {}
        _SEOUL_RT_CACHE[api_key] = (now, rt_map)

    return parse_seoul_parking_rows(master_rows, realtime_by_code=rt_map)


def fetch_kakao_nearby_public_lots(
    api_key: str,
    lat: float,
    lng: float,
    radius_m: float,
) -> list[ParkingLot]:
    """카카오 로컬 키워드 검색으로 지정 좌표 반경 내 공영주차장을 조회합니다."""
    if not api_key:
        return []
    params = urllib.parse.urlencode(
        {
            "query": "공영주차장",
            "category_group_code": "PK6",
            "x": f"{lng:.6f}",
            "y": f"{lat:.6f}",
            "radius": str(int(max(100, min(radius_m, 20000)))),
            "size": 15,
            "sort": "distance",
        }
    )
    url = f"https://dapi.kakao.com/v2/local/search/keyword.json?{params}"
    data = _http_get_json(url, headers={"Authorization": f"KakaoAK {api_key}"}, timeout=6.0)
    lots: list[ParkingLot] = []
    for doc in data.get("documents", []):
        p_lat = _safe_float(doc.get("y"))
        p_lng = _safe_float(doc.get("x"))
        if p_lat == 0.0 or p_lng == 0.0:
            continue
        lots.append(
            ParkingLot(
                lot_id=f"kakao_{doc.get('id', len(lots))}",
                name=str(doc.get("place_name") or "공영주차장").strip(),
                address=str(doc.get("road_address_name") or doc.get("address_name") or "").strip(),
                lat=p_lat,
                lng=p_lng,
                total_spots=0,
                available_spots=None,
                base_time_min=0,
                base_fee_won=0,
                add_time_min=0,
                add_fee_won=0,
                operating_hours="운영시간·요금 현장/상세 확인",
                is_realtime=False,
                is_free=False,
                source="kakao_local",
            )
        )
    return lots


def fetch_public_data_lots(api_key: str, num_rows: int = 300) -> list[ParkingLot]:
    if not api_key:
        return []
    params = urllib.parse.urlencode(
        {
            "serviceKey": api_key,
            "pageNo": 1,
            "numOfRows": num_rows,
            "type": "json",
            "prkplceSe": "공영",
        }
    )
    url = f"http://api.data.go.kr/openapi/tn_pubr_prkplce_info_api?{params}"
    data = _http_get_json(url, timeout=8.0)
    body = data.get("response", data).get("body", {})
    items = body.get("items", [])
    if isinstance(items, dict):
        items = items.get("item", [])
    return parse_public_data_items(items if isinstance(items, list) else [])


def get_demo_lots() -> list[ParkingLot]:
    now_str = datetime.now().strftime("%H:%M 기준 (데모)")
    return [
        ParkingLot(
            lot_id=d["lot_id"],
            name=d["name"],
            address=d["address"],
            lat=d["lat"],
            lng=d["lng"],
            total_spots=d["total_spots"],
            available_spots=d["available_spots"],
            base_time_min=d["base_time_min"],
            base_fee_won=d["base_fee_won"],
            add_time_min=d["add_time_min"],
            add_fee_won=d["add_fee_won"],
            operating_hours=d["operating_hours"],
            is_realtime=d["is_realtime"],
            is_free=d["base_fee_won"] == 0 and d["add_fee_won"] == 0,
            source="demo",
            updated_at=now_str,
        )
        for d in _DEMO_LOTS
    ]


def query_nearby_parking(
    lat: float,
    lng: float,
    *,
    radius_m: float = 2000.0,
    sort_by: str = "distance",
    config: AppConfig | None = None,
) -> dict[str, Any]:
    """지정 좌표 주변 공영주차장을 실시간/전국 API 또는 데모 데이터에서 조회합니다."""
    cfg = config or AppConfig.load()
    lots: list[ParkingLot] = []
    used_sources: list[str] = []
    warnings: list[str] = []

    if cfg.seoul_api_key:
        try:
            seoul_lots = fetch_seoul_realtime_lots(cfg.seoul_api_key)
            lots.extend(seoul_lots)
            used_sources.append("서울 실시간 API")
        except Exception as exc:
            warnings.append(f"서울 실시간 API 조회 실패: {exc}")

    if cfg.public_data_key:
        try:
            nat_lots = fetch_public_data_lots(cfg.public_data_key)
            lots.extend(nat_lots)
            used_sources.append("전국 공영주차장 API")
        except Exception as exc:
            warnings.append(f"공공데이터포털 API 조회 실패: {exc}")

    if cfg.kakao_rest_key:
        try:
            kakao_lots = fetch_kakao_nearby_public_lots(cfg.kakao_rest_key, lat, lng, radius_m)
            # 이미 서울/전국 API에 같은 위치(60m 이내)가 있으면 중복 제외
            for kl in kakao_lots:
                if not any(haversine_m(kl.lat, kl.lng, ex.lat, ex.lng) < 60.0 for ex in lots):
                    lots.append(kl)
            if kakao_lots:
                used_sources.append("카카오 주변 공영주차장")
        except Exception as exc:
            warnings.append(f"카카오 주변 검색 실패: {exc}")

    is_demo = False
    if not lots:
        lots = get_demo_lots()
        used_sources.append("내장 데모 데이터")
        is_demo = True

    nearby: list[ParkingLot] = []
    for lot in lots:
        dist = haversine_m(lat, lng, lot.lat, lot.lng)
        if dist <= radius_m:
            lot.distance_m = dist
            nearby.append(lot)

    ordered = sort_parking_lots(nearby, sort_by=sort_by)
    return {
        "center": {"lat": lat, "lng": lng},
        "radius_m": radius_m,
        "count": len(ordered),
        "is_demo": is_demo,
        "sources": used_sources,
        "warnings": warnings,
        "lots": [lot.to_dict() for lot in ordered],
    }


def search_destination(query: str, config: AppConfig | None = None) -> list[dict[str, Any]]:
    """목적지 이름/주소를 위경도 좌표 목록으로 검색합니다 (카카오 로컬 API → Nominatim → 내장 주요지명)."""
    q = query.strip()
    if not q:
        return []
    cfg = config or AppConfig.load()
    results: list[dict[str, Any]] = []

    # 1. 카카오 로컬 키워드 검색 API (키가 있는 경우 최우선 — 한국 지명 정확도 최상)
    if cfg.kakao_rest_key:
        try:
            params = urllib.parse.urlencode({"query": q, "size": 7})
            url = f"https://dapi.kakao.com/v2/local/search/keyword.json?{params}"
            data = _http_get_json(
                url,
                headers={"Authorization": f"KakaoAK {cfg.kakao_rest_key}"},
                timeout=5.0,
            )
            for doc in data.get("documents", []):
                results.append(
                    {
                        "name": doc.get("place_name", q),
                        "address": doc.get("road_address_name") or doc.get("address_name") or "",
                        "lat": _safe_float(doc.get("y")),
                        "lng": _safe_float(doc.get("x")),
                        "source": "kakao",
                    }
                )
            if results:
                return results
        except Exception:
            pass

    # 2. OpenStreetMap Nominatim (API 키 불필요)
    try:
        params = urllib.parse.urlencode(
            {"q": q, "format": "json", "countrycodes": "kr", "limit": 6, "accept-language": "ko"}
        )
        url = f"https://nominatim.openstreetmap.org/search?{params}"
        data = _http_get_json(
            url,
            headers={"User-Agent": "ParkingHelperPWA/1.1 (https://github.com/avatat1231-cmyk/parking-helper)"},
            timeout=6.0,
        )
        for item in data:
            display = str(item.get("display_name", q))
            short_name = display.split(",")[0].strip()
            results.append(
                {
                    "name": short_name,
                    "address": display,
                    "lat": _safe_float(item.get("lat")),
                    "lng": _safe_float(item.get("lon")),
                    "source": "osm",
                }
            )
        if results:
            return results
    except Exception:
        pass

    # 3. Photon (클라우드 서버 IP에서도 차단 없이 동작하는 무료 OSM 지오코더)
    try:
        params = urllib.parse.urlencode(
            {"q": f"{q} 대한민국", "limit": 6, "lat": "36.5", "lon": "127.8"}
        )
        url = f"https://photon.komoot.io/api/?{params}"
        data = _http_get_json(url, timeout=6.0)
        for feat in data.get("features", []):
            props = feat.get("properties", {})
            coords = feat.get("geometry", {}).get("coordinates", [])
            if len(coords) < 2:
                continue
            lng, lat = _safe_float(coords[0]), _safe_float(coords[1])
            if not (32.5 <= lat <= 39.0 and 124.0 <= lng <= 132.0):
                continue
            name = str(props.get("name") or q)
            addr_parts = [
                str(props.get(k))
                for k in ("state", "city", "district", "street")
                if props.get(k)
            ]
            results.append(
                {
                    "name": name,
                    "address": " ".join(addr_parts) or "대한민국",
                    "lat": lat,
                    "lng": lng,
                    "source": "photon",
                }
            )
        if results:
            return results
    except Exception:
        pass

    # 4. 오프라인/폴백 주요 지명 및 데모 주차장 이름 매칭
    q_norm = q.replace(" ", "")
    for key, (label, lat, lng) in _LANDMARK_FALLBACKS.items():
        if q_norm in key or key in q_norm or q_norm in label.replace(" ", ""):
            results.append(
                {"name": label, "address": f"대한민국 {label}", "lat": lat, "lng": lng, "source": "local"}
            )
    if not results:
        for d in _DEMO_LOTS:
            if q_norm in d["name"].replace(" ", "") or q_norm in d["address"].replace(" ", ""):
                results.append(
                    {"name": d["name"], "address": d["address"], "lat": d["lat"], "lng": d["lng"], "source": "local"}
                )
    return results
