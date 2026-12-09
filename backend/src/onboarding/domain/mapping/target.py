"""The standard target schema (illustrative until the real one is known: open question Q-1)."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_PATH = Path(__file__).resolve().parents[2] / "config" / "target_schema.json"


@lru_cache
def load_target() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(_PATH.read_text(encoding="utf-8"))
    return data
