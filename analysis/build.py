"""Step 4: write and validate analysis.json.

    Input:  results of steps 1-3 (AudioInfo, BeatResult, Grid)
    Output: <out_dir>/analysis.json, validated against analysis/schema.py

Nothing is written unless the file passes every check in the schema.
"""

from __future__ import annotations

import json
from pathlib import Path

from analysis import beats as step2
from analysis.audio import AudioInfo
from analysis.energy import CURVE_HOP_S, EnergyResult
from analysis.grid import Grid
from analysis.pauses import Pause
from analysis.schema import SCHEMA_VERSION, AnalysisFile

OUTPUT_NAME = "analysis.json"


def _ms(t: float) -> float:
    return round(float(t), 3)


def build_analysis(audio: AudioInfo, beats: step2.BeatResult, grid: Grid,
                   checkpoint: str = step2.CHECKPOINT, snap: bool = True,
                   energy: EnergyResult | None = None, pauses: list[Pause] | None = None,
                   instruments: dict | None = None, stems_source: str | None = None) -> AnalysisFile:
    """Combine steps 1-3 (and the optional extras) into a validated AnalysisFile.

    Raises ValueError if the result is invalid.
    """
    median = round(float(beats.median_ibi_s), 5)

    def span(s) -> dict:
        return {
            "index": s.index,
            "start_beat": s.start_beat,
            "end_beat": s.end_beat,
            "n_beats": s.n_beats,
            "start_time": _ms(s.start_time),
            "end_time": _ms(s.end_time),
        }

    data = {
        "schema_version": SCHEMA_VERSION,
        "song": {
            "slug": audio.slug,
            "source": audio.source.name,
            "sha256": audio.sha256,
            "duration_s": _ms(audio.duration_s),
            "sample_rate": audio.sample_rate,
        },
        "tempo": {
            "bpm": round(60.0 / median, 3),
            "meter": grid.meter,
            "median_ibi_s": median,
            "grid_start_time": _ms(grid.grid_start_time),
            "grid_end_time": _ms(grid.grid_end_time),
        },
        "beats": [
            {
                "index": b.index,
                "time": _ms(b.time),
                "bar": b.bar,
                "beat_in_bar": b.beat_in_bar,
                "is_downbeat": b.is_downbeat,
                "count8": b.count8,
                "count_in_8": b.count_in_8,
                "interpolated": b.interpolated,
            }
            for b in grid.beats
        ],
        "bars": [span(b) for b in grid.bars],
        "counts8": [{**span(c), "is_pickup": c.is_pickup} for c in grid.counts8],
        "warnings": [*audio.warnings, *beats.warnings, *grid.warnings],
        "provenance": {
            "beat_tracker": "beat_this==1.1.0",
            "checkpoint": checkpoint,
            "beats_algorithm_version": step2.ALGORITHM_VERSION,
            "onset_snap": snap,
        },
    }

    if energy is not None:
        for b, e in zip(data["beats"], energy.beats):
            b["energy"] = round(float(e), 3)
        for c, e in zip(data["counts8"], energy.counts8):
            c["energy"] = round(float(e), 3)
        data["energy_curve"] = {
            "hop_s": CURVE_HOP_S,
            "db_at_0": round(energy.db_at_0, 2),
            "db_at_1": round(energy.db_at_1, 2),
            "mix": [round(float(v), 3) for v in energy.curve],
        }

    if instruments:
        for i, b in enumerate(data["beats"]):
            b["instruments"] = {name: round(float(levels[i]), 3) for name, levels in instruments.items()}
        data["provenance"]["stems"] = stems_source

    if pauses is not None:
        data["pauses"] = [
            {
                "start_beat": p.start_beat,
                "end_beat": p.end_beat,
                "n_beats": p.n_beats,
                "start_time": _ms(p.start_time),
                "end_time": _ms(p.end_time),
                "kind": p.kind,
                "level_db": round(p.level_db, 1),
            }
            for p in pauses
        ]

    return AnalysisFile.model_validate(data)


def write_analysis(analysis: AnalysisFile, dest: Path) -> Path:
    dest = Path(dest)
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_text(json.dumps(analysis.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
    tmp.replace(dest)
    return dest


def run(out_dir: Path | str, audio: AudioInfo, beats: step2.BeatResult, grid: Grid,
        checkpoint: str = step2.CHECKPOINT, snap: bool = True,
        energy: EnergyResult | None = None, pauses: list[Pause] | None = None,
        instruments: dict | None = None, stems_source: str | None = None) -> tuple[AnalysisFile, Path]:
    analysis = build_analysis(audio, beats, grid, checkpoint, snap, energy, pauses, instruments, stems_source)
    return analysis, write_analysis(analysis, Path(out_dir) / OUTPUT_NAME)


def json_schema() -> dict:
    return AnalysisFile.model_json_schema()
