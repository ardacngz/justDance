"""Extra 1: loudness per beat and per 8-count.

    Input:  input.wav, the beat grid (step 3)
    Output: a 0-1 loudness value for every beat and every 8-count, and a
            loudness curve with 20 values per second (for plots)

Loudness is the mean power of the samples in each beat / 8-count, in dB. It is
computed exactly from the samples (a running sum of squares), not from framed
RMS: 46 ms analysis frames let a loud beat bleed into the quiet beat before it
(a silent beat next to a loud one scored 0.38 instead of 0).

It is scaled per song: the 5th percentile of the beats' loudness -> 0, the 95th
-> 1, clipped to 0..1. So 1 means "as loud as this song gets", not an absolute
level; the dB values behind 0 and 1 are kept (db_at_0, db_at_1) for comparing
songs.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import soundfile as sf

CURVE_HOP_S = 0.05  # 20 values per second
FLOOR_DB = -80.0  # digital silence is clamped here
LOW_PCT, HIGH_PCT = 5, 95
MIN_SPREAD_DB = 1.0  # quieter-to-louder range below this = "constant loudness"


@dataclass(frozen=True)
class EnergyResult:
    beats: np.ndarray  # 0..1 per beat
    counts8: np.ndarray  # 0..1 per 8-count
    curve: np.ndarray  # 0..1 every CURVE_HOP_S seconds from t = 0
    db_at_0: float  # dBFS that maps to 0
    db_at_1: float  # dBFS that maps to 1
    beats_db: np.ndarray
    counts8_db: np.ndarray
    curve_db: np.ndarray  # dBFS every CURVE_HOP_S seconds (used by Extra 4, pauses)


class Loudness:
    """Mean power of any time span of a signal, in O(1) per span."""

    def __init__(self, y: np.ndarray, sr: int):
        self.sr = sr
        self.n = len(y)
        self.cumsum = np.concatenate([[0.0], np.cumsum(np.asarray(y, dtype=float) ** 2)])

    def db(self, start: float, end: float) -> float:
        i = min(max(int(round(start * self.sr)), 0), self.n - 1)
        j = min(max(int(round(end * self.sr)), i + 1), self.n)
        power = (self.cumsum[j] - self.cumsum[i]) / (j - i)
        return max(FLOOR_DB, 10 * np.log10(power + 1e-20))


def scale(db: np.ndarray, db_at_0: float, db_at_1: float) -> np.ndarray:
    if db_at_1 - db_at_0 < MIN_SPREAD_DB:
        return np.full(len(db), 0.5)
    return np.clip((np.asarray(db) - db_at_0) / (db_at_1 - db_at_0), 0.0, 1.0)


def compute_energy(y: np.ndarray, sr: int, beat_times, grid_end_time: float, count_spans) -> EnergyResult:
    """`count_spans` is a list of (start_time, end_time) for the 8-counts."""
    loud = Loudness(y, sr)
    beat_times = np.asarray(beat_times, dtype=float)
    ends = np.append(beat_times[1:], grid_end_time)

    beats_db = np.array([loud.db(a, b) for a, b in zip(beat_times, ends)])
    counts_db = np.array([loud.db(a, b) for a, b in count_spans])
    db_at_0, db_at_1 = (float(np.percentile(beats_db, p)) for p in (LOW_PCT, HIGH_PCT))

    duration = len(y) / sr
    n_bins = max(1, int(np.ceil(duration / CURVE_HOP_S)))
    curve_db = np.array([loud.db(k * CURVE_HOP_S, min((k + 1) * CURVE_HOP_S, duration)) for k in range(n_bins)])

    return EnergyResult(
        beats=scale(beats_db, db_at_0, db_at_1),
        counts8=scale(counts_db, db_at_0, db_at_1),
        curve=scale(curve_db, db_at_0, db_at_1),
        db_at_0=db_at_0,
        db_at_1=db_at_1,
        beats_db=beats_db,
        counts8_db=counts_db,
        curve_db=curve_db,
    )


def run(wav_path, grid) -> EnergyResult:
    """Extra 1 for a run folder's input.wav and a step-3 Grid."""
    audio, sr = sf.read(str(wav_path), dtype="float64", always_2d=True)
    return compute_energy(
        audio.mean(axis=1), sr,
        [b.time for b in grid.beats],
        grid.grid_end_time,
        [(c.start_time, c.end_time) for c in grid.counts8],
    )
