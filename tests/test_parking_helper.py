"""공영주차 도우미(apps.parking_helper) 모델·파서·API 서버 단위 테스트."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from apps.parking_helper.icon import ensure_pwa_icons
from apps.parking_helper.models import AppConfig, ParkingLot, haversine_m, sort_parking_lots
from apps.parking_helper.providers import (
    parse_public_data_items,
    parse_seoul_parking_rows,
    query_nearby_parking,
    search_destination,
)
from apps.parking_helper.server import ParkingRequestHandler, create_server


class ParkingModelTests(unittest.TestCase):
    def test_haversine_and_fee_and_sort(self) -> None:
        dist = haversine_m(37.5663, 126.9779, 37.5644, 126.9756)
        self.assertGreater(dist, 200)
        self.assertLess(dist, 400)

        lot_a = ParkingLot(
            lot_id="a",
            name="A 주차장",
            address="서울",
            lat=37.56,
            lng=126.97,
            total_spots=100,
            available_spots=10,
            base_time_min=30,
            base_fee_won=1000,
            add_time_min=10,
            add_fee_won=500,
            operating_hours="24시간",
            distance_m=500,
        )
        lot_b = ParkingLot(
            lot_id="b",
            name="B 무료주차장",
            address="서울",
            lat=37.56,
            lng=126.98,
            total_spots=50,
            available_spots=40,
            base_time_min=0,
            base_fee_won=0,
            add_time_min=0,
            add_fee_won=0,
            operating_hours="24시간",
            is_free=True,
            distance_m=900,
        )
        self.assertEqual(lot_a.estimated_1h_fee(), 2500)
        self.assertEqual(lot_b.estimated_1h_fee(), 0)
        self.assertEqual(lot_b.fee_summary(), "무료")
        self.assertEqual(sort_parking_lots([lot_a, lot_b], "distance")[0].lot_id, "a")
        self.assertEqual(sort_parking_lots([lot_a, lot_b], "spots")[0].lot_id, "b")
        self.assertEqual(sort_parking_lots([lot_a, lot_b], "fee")[0].lot_id, "b")

    def test_parsers_and_demo_query(self) -> None:
        seoul = parse_seoul_parking_rows(
            [
                {
                    "PKLT_CD": "101",
                    "PKLT_NM": "테스트 시영주차장",
                    "ADDR": "서울 중구",
                    "LAT": "37.565",
                    "LOT": "126.976",
                    "TPKCT": "100",
                    "NOW_PRK_VHCL_CNT": "70",
                    "PRK_STTS_YN": "1",
                    "BSC_PRK_CRG": "400",
                    "BSC_PRK_HR": "5",
                    "ADD_PRK_CRG": "400",
                    "ADD_PRK_HR": "5",
                    "PAY_YN_NM": "유료",
                    "WD_OPER_BGNG_TM": "0800",
                    "WD_OPER_END_TM": "2200",
                }
            ]
        )
        self.assertEqual(len(seoul), 1)
        self.assertEqual(seoul[0].available_spots, 30)
        self.assertTrue(seoul[0].is_realtime)

        nat = parse_public_data_items(
            [
                {
                    "prkplceNo": "N1",
                    "prkplceNm": "전국 공영주차장",
                    "prkplceSe": "공영",
                    "rdnmadr": "경기 수원시",
                    "latitude": "37.266",
                    "longitude": "127.001",
                    "prkcmprt": "120",
                    "basicTime": "30",
                    "basicCharge": "900",
                    "addUnitTime": "10",
                    "addUnitCharge": "400",
                    "parkingchrgeInfo": "유료",
                }
            ]
        )
        self.assertEqual(len(nat), 1)
        self.assertIsNone(nat[0].available_spots)

        demo = query_nearby_parking(37.5663, 126.9779, radius_m=2000, config=AppConfig())
        self.assertTrue(demo["is_demo"])
        self.assertGreater(demo["count"], 0)
        # 반경 밖 주차장(창동역 500m 조회 시 10km 밖 세종로 등)은 절대 포함되지 않아야 함
        far = query_nearby_parking(37.6531, 127.0477, radius_m=500, config=AppConfig())
        self.assertEqual(far["count"], 0)

    def test_pwa_server_and_config_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            icons = ensure_pwa_icons(Path(td) / "icons")
            self.assertEqual(len(icons), 2)

            ParkingRequestHandler.config_path = cfg_path
            server = create_server("127.0.0.1", 0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                with opener.open(f"http://127.0.0.1:{port}/api/parking?lat=37.5663&lng=126.9779&radius=2000&sort=spots") as r:
                    data = json.loads(r.read().decode("utf-8"))
                    self.assertGreater(data["count"], 0)

                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/config",
                    data=json.dumps({"default_navi": "tmap"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with opener.open(req) as r:
                    saved = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(saved["config"]["default_navi"], "tmap")

                with opener.open(f"http://127.0.0.1:{port}/manifest.webmanifest") as r:
                    manifest = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(manifest["short_name"], "공영주차")
            finally:
                server.shutdown()
                server.server_close()
                ParkingRequestHandler.config_path = None

    def test_landmark_fallback_search(self) -> None:
        results = search_destination("강남역", config=AppConfig())
        self.assertTrue(results)
        self.assertAlmostEqual(results[0]["lat"], 37.4979, delta=0.05)


if __name__ == "__main__":
    unittest.main()
