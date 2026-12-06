"""Read Arda's analysis.json (format: analysis/PLAN.md, step 4).

This is a read-only view with only the fields the character stage uses. Unknown
fields are ignored and every later-stage field is optional, so Arda can add to
his file without breaking us. When his own model lands in
justdance/schemas/analysis.py, switch to it.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


class SongInfo(_Lenient):
    slug: str
    sha256: str
    duration_s: float


class Tempo(_Lenient):
    bpm: float
    meter: int | None = None


class Count8(_Lenient):
    index: int
    start_time: float
    end_time: float
    is_pickup: bool = False
    energy: float | None = None  # Arda's Extra 1


class Section(_Lenient):  # Arda's Extra 2
    label: str
    start_time: float | None = None
    end_time: float | None = None
    mean_energy: float | None = None
    is_drop: bool | None = None


class Beat(_Lenient):
    index: int
    time: float
    instruments: dict[str, float] | None = None  # Arda's Extra 5


class Analysis(_Lenient):
    schema_version: str
    song: SongInfo
    tempo: Tempo
    beats: list[Beat] = []
    counts8: list[Count8] = []
    sections: list[Section] | None = None
    warnings: list[str] = []


def load_analysis(path: Path) -> Analysis:
    with open(path, encoding="utf-8") as f:
        return Analysis.model_validate(json.load(f))
