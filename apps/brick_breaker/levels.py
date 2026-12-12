"""벽돌깨기 스테이지 난이도 생성 및 최고 기록 관리."""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path
from typing import Any

_WRITABLE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RANKINGS_PATH = _WRITABLE_DIR / ("brick_breaker_rankings.json" if getattr(sys, "frozen", False) else "rankings.json")


def load_rankings(path: Path | None = None) -> list[dict[str, Any]]:
    """저장된 랭킹 목록을 점수 내림차순으로 반환합니다."""
    target = path or RANKINGS_PATH
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        cleaned = [
            {
                "name": str(item.get("name") or "익명")[:20],
                "stage": max(1, int(item.get("stage") or 1)),
                "score": max(0, int(item.get("score") or 0)),
                "created_at": str(item.get("created_at") or ""),
            }
            for item in data
            if isinstance(item, dict)
        ]
        cleaned.sort(key=lambda x: (x["score"], x["stage"]), reverse=True)
        return cleaned[:20]
    except Exception:
        return []


def add_ranking_entry(
    name: str,
    stage: int,
    score: int,
    *,
    path: Path | None = None,
) -> list[dict[str, Any]]:
    """새 랭킹 기록을 저장하고 상위 20위 목록을 반환합니다."""
    target = path or RANKINGS_PATH
    entries = load_rankings(target)
    clean_name = (name or "").strip()[:20] or "플레이어"
    entries.append(
        {
            "name": clean_name,
            "stage": max(1, int(stage)),
            "score": max(0, int(score)),
            "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
    )
    entries.sort(key=lambda x: (x["score"], x["stage"]), reverse=True)
    top20 = entries[:20]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(top20, ensure_ascii=False, indent=2), encoding="utf-8")
    return top20


def get_stage_config(stage: int) -> dict[str, Any]:
    """스테이지 번호(1 이상)에 따라 점진적으로 어려워지는 난이도 설정을 반환합니다."""
    s = max(1, int(stage))
    rows = min(8, 4 + (s - 1) // 1)
    cols = 10
    ball_speed = min(9.5, 4.6 + (s - 1) * 0.55)
    paddle_width = max(68, 128 - (s - 1) * 7)

    # 벽돌 타입: 0=빈칸, 1=일반(1타), 2=강화(2타), 3=강철(3타), 9=파괴불가 장애물
    layout: list[list[int]] = []
    for r in range(rows):
        row: list[int] = []
        for c in range(cols):
            if s == 1:
                val = 1
            elif s == 2:
                val = 2 if r == 0 else 1
            elif s == 3:
                if r == rows - 1 and c in (2, 7):
                    val = 9  # 파괴 불가 장애물 2개
                elif r < 2:
                    val = 2
                else:
                    val = 1
            elif s == 4:
                if (r + c) % 2 == 0 and r < 2:
                    val = 3
                elif r == rows - 1 and c in (1, 4, 5, 8):
                    val = 9
                elif r < 4:
                    val = 2
                else:
                    val = 1
            else:
                # Stage 5+: 체커/요새 패턴 + 다층 내구도
                if r == rows - 1 and c in (1, 4, 5, 8):
                    val = 9
                elif r == 0 or (r + c + s) % 5 == 0:
                    val = 3
                elif r < 3 or (r + c) % 3 == 0:
                    val = 2
                else:
                    val = 1
            row.append(val)
        layout.append(row)

    return {
        "stage": s,
        "rows": rows,
        "cols": cols,
        "ball_speed": round(ball_speed, 2),
        "paddle_width": paddle_width,
        "layout": layout,
    }
