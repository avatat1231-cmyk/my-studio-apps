"""공영주차장 데이터 모델, 거리 계산, 요금 정렬 및 설정 관리."""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


@dataclass
class ParkingLot:
    """공영주차장 단일 항목 정보."""

    lot_id: str
    name: str
    address: str
    lat: float
    lng: float
    total_spots: int
    available_spots: int | None  # None이면 실시간 정보 미제공
    base_time_min: int  # 기본 시간(분)
    base_fee_won: int  # 기본 요금(원)
    add_time_min: int  # 추가 단위 시간(분)
    add_fee_won: int  # 추가 단위 요금(원)
    operating_hours: str
    is_realtime: bool = False
    is_free: bool = False
    source: str = "demo"
    distance_m: float = 0.0
    updated_at: str = ""

    def estimated_1h_fee(self) -> int:
        """1시간(60분) 주차 기준 예상 요금(원)을 계산합니다."""
        if self.is_free or (self.base_fee_won == 0 and self.add_fee_won == 0):
            return 0
        if self.base_time_min <= 0:
            return max(0, self.base_fee_won)
        if 60 <= self.base_time_min:
            return max(0, self.base_fee_won)
        remain = 60 - self.base_time_min
        if self.add_time_min <= 0 or self.add_fee_won <= 0:
            return max(0, self.base_fee_won)
        units = math.ceil(remain / self.add_time_min)
        return max(0, self.base_fee_won + units * self.add_fee_won)

    def fee_summary(self) -> str:
        """사용자에게 보여줄 요금 요약 문자열을 반환합니다."""
        if self.is_free or (self.base_fee_won == 0 and self.add_fee_won == 0):
            return "무료"
        parts: list[str] = []
        if self.base_time_min > 0:
            parts.append(f"기본 {self.base_time_min}분 {self.base_fee_won:,}원")
        elif self.base_fee_won > 0:
            parts.append(f"기본 {self.base_fee_won:,}원")
        if self.add_time_min > 0 and self.add_fee_won > 0:
            parts.append(f"추가 {self.add_time_min}분당 {self.add_fee_won:,}원")
        return " / ".join(parts) if parts else "요금 정보 없음"

    def availability_status(self) -> str:
        """여유 / 보통 / 만차 / 정보없음 상태를 반환합니다."""
        if self.available_spots is None:
            return "unknown"
        if self.available_spots <= 0:
            return "full"
        ratio = self.available_spots / max(self.total_spots, 1)
        if self.available_spots >= 15 or ratio >= 0.3:
            return "available"
        return "limited"

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["distance_m"] = round(self.distance_m)
        data["estimated_1h_fee"] = self.estimated_1h_fee()
        data["fee_summary"] = self.fee_summary()
        data["status"] = self.availability_status()
        return data


@dataclass
class AppConfig:
    """API 키 및 기본 내비게이션 설정."""

    seoul_api_key: str = ""
    public_data_key: str = ""
    kakao_rest_key: str = ""
    default_navi: str = "kakaonavi"  # kakaonavi | tmap | naver | kakaomap | google

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def load(cls, path: Path | None = None) -> "AppConfig":
        target = path or DEFAULT_CONFIG_PATH
        raw: dict[str, object] = {}
        if target.exists():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
        # 파일 설정 우선, 비어 있으면 클라우드 환경변수(Render 등) 사용
        seoul = str(raw.get("seoul_api_key", "") or os.environ.get("SEOUL_API_KEY", "")).strip()
        public = str(raw.get("public_data_key", "") or os.environ.get("PUBLIC_DATA_KEY", "")).strip()
        kakao = str(raw.get("kakao_rest_key", "") or os.environ.get("KAKAO_REST_KEY", "")).strip()
        navi = str(raw.get("default_navi", "") or os.environ.get("DEFAULT_NAVI", "kakaonavi")).strip()
        if navi not in ("kakaonavi", "tmap", "naver", "kakaomap", "google"):
            navi = "kakaonavi"
        return cls(
            seoul_api_key=seoul,
            public_data_key=public,
            kakao_rest_key=kakao,
            default_navi=navi,
        )

    def save(self, path: Path | None = None) -> Path:
        target = path or DEFAULT_CONFIG_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return target


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """두 위경도 좌표 사이의 직선 거리(미터)를 계산합니다."""
    r = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def sort_parking_lots(lots: list[ParkingLot], sort_by: str = "distance") -> list[ParkingLot]:
    """거리순(distance) / 빈자리 많은 순(spots) / 1시간 요금 저렴한 순(fee)으로 정렬합니다."""
    if sort_by == "spots":
        return sorted(
            lots,
            key=lambda x: (
                0 if x.available_spots is not None else 1,
                -(x.available_spots if x.available_spots is not None else -1),
                x.distance_m,
            ),
        )
    if sort_by == "fee":
        return sorted(lots, key=lambda x: (x.estimated_1h_fee(), x.distance_m))
    return sorted(lots, key=lambda x: x.distance_m)
