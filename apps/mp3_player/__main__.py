"""`python -m apps.mp3_player` 진입점."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apps.mp3_player.app import main

if __name__ == "__main__":
    raise SystemExit(main())

