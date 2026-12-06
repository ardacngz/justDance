"""Extra 5, part 2: instrument activity per beat, from the stems.

    Input:  the aligned stems (stems.py), the beat grid
    Output: for every beat, a 0-1 level per stem: beats[].instruments =
            {"vocals": 0.0, "drums": 0.8, "bass": 0.6, ...}

Each stem is measured like Extra 1 (mean power of the beat's samples, dB) and
scaled against its OWN loud level: 0 = RANGE_DB below the stem's 95th
percentile, 1 = that percentile. Two guards keep demucs bleed (a little of
every instrument leaks into every stem) from looking like an instrument:
  - a stem whose 95th percentile is below ABSENT_DB is absent: all 0
  - beat levels under NOISE_FLOOR, or under ABSENT_DB in absolute terms, are 0
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from analysis.energy import Loudness

ABSENT_DB = -45.0
RANGE_DB = 30.0
HIGH_PCT = 95
NOISE_FLOOR = 0.1
END_GUARD_S = 0.03  # stop measuring a beat this long before the next one


def stem_levels(y: np.ndarray, sr: int, beat_times, grid_end_time: float) -> np.ndarray:
    """0-1 level of one stem for every beat.

    Each beat is measured from its start to END_GUARD_S before the next beat
    (at most 20% of the beat is left out): tracked beats sit a few ms after the
    attack, so the next beat's hit would otherwise leak into this one and, for
    example, make the last beat of a drum break look like drums are playing.
    """
    loud = Loudness(y, sr)
    beats = np.asarray(beat_times, dtype=float)
    ends = np.append(beats[1:], grid_end_time)
    ends = ends - np.minimum(END_GUARD_S, 0.2 * (ends - beats))
    db = np.array([loud.db(a, b) for a, b in zip(beats, ends)])
    top = float(np.percentile(db, HIGH_PCT))
    if top < ABSENT_DB:
        return np.zeros(len(db))
    level = np.clip((db - (top - RANGE_DB)) / RANGE_DB, 0.0, 1.0)
    level[(level < NOISE_FLOOR) | (db < ABSENT_DB)] = 0.0
    return level


def instrument_levels(stem_paths: dict[str, Path], beat_times, grid_end_time: float) -> dict[str, np.ndarray]:
    out = {}
    for name, path in stem_paths.items():
        audio, sr = sf.read(str(path), dtype="float64", always_2d=True)
        out[name] = stem_levels(audio.mean(axis=1), sr, beat_times, grid_end_time)
    return out


def run(stems_result, grid) -> dict[str, np.ndarray]:
    return instrument_levels(stems_result.paths, [b.time for b in grid.beats], grid.grid_end_time)
