"""Extra 4: pauses — silences of at least one beat inside the beat grid.

    Input:  the loudness curve from Extra 1 (dBFS every 50 ms), the beat grid
    Output: a list of pauses, each with start_beat / end_beat (exclusive),
            times, kind and level

A pause is a stretch where the full mix stays below SILENCE_DB (about -40 dBFS,
from the plan) for at least one beat. It is found on the 50 ms curve, so a stop
that begins mid-beat is still found, then snapped INWARD to the beats it fully
covers (within SNAP_TOL_S): every beat in a pause is silent. Snapping to the
nearest beat instead turned the short gaps between staccato hits in a real
song's outro into one-beat "pauses" that contained the hits.

A pause must cover at least MIN_BEATS beats and last at least
MIN_FRACTION_OF_BEAT of a typical beat (so a beat cut short at the end of a
clip does not count). Only pauses inside the grid count: silence before the
first beat or after the grid ends is the song's lead-in / tail.

kind is "silence" for now; "drum_break" needs the drum stem (Extra 5).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SILENCE_DB = -40.0
MIN_BEATS = 1
MIN_FRACTION_OF_BEAT = 0.75
SNAP_TOL_S = 0.06  # a beat counts as covered if the silence misses it by at most this


@dataclass(frozen=True)
class Pause:
    start_beat: int
    end_beat: int  # exclusive; may equal the number of beats (pause runs to grid end)
    start_time: float
    end_time: float
    kind: str
    level_db: float  # mean loudness of the pause, dBFS

    @property
    def n_beats(self) -> int:
        return self.end_beat - self.start_beat


def _silent_runs(curve_db: np.ndarray) -> list[tuple[int, int]]:
    """(first, last + 1) index of every run of curve values below SILENCE_DB."""
    silent = np.concatenate([[False], np.asarray(curve_db) < SILENCE_DB, [False]])
    edges = np.flatnonzero(np.diff(silent.astype(int)))
    return list(zip(edges[::2], edges[1::2]))


def find_pauses(curve_db, hop_s: float, beat_times, grid_end_time: float) -> list[Pause]:
    curve_db = np.asarray(curve_db, dtype=float)
    beats = np.asarray(beat_times, dtype=float)
    n = len(beats)
    bounds = np.append(beats, grid_end_time)  # bounds[i] = start of beat i; bounds[n] = grid end
    min_len = MIN_FRACTION_OF_BEAT * float(np.median(np.diff(bounds)))

    pauses: list[Pause] = []
    for k0, k1 in _silent_runs(curve_db):
        t0, t1 = max(k0 * hop_s, beats[0]), min(k1 * hop_s, grid_end_time)
        if t1 <= t0:
            continue  # entirely in the lead-in or the tail
        start = int(np.searchsorted(bounds, t0 - SNAP_TOL_S, side="left"))  # first boundary inside
        end = int(np.searchsorted(bounds, t1 + SNAP_TOL_S, side="right")) - 1  # last boundary inside
        if end - start < MIN_BEATS or bounds[end] - bounds[start] < min_len:
            continue
        if pauses and start <= pauses[-1].end_beat:  # touching or overlapping: merge
            start = pauses.pop().start_beat
        a, b = bounds[start], bounds[end]
        span = curve_db[int(a / hop_s): max(int(np.ceil(b / hop_s)), int(a / hop_s) + 1)]
        level = float(10 * np.log10(np.mean(10 ** (span / 10)))) if len(span) else SILENCE_DB
        pauses.append(Pause(start, end, float(a), float(b), "silence", level))
    return pauses


def run(energy, grid) -> list[Pause]:
    """Extra 4 from an Extra 1 EnergyResult and a step-3 Grid."""
    from analysis.energy import CURVE_HOP_S

    return find_pauses(energy.curve_db, CURVE_HOP_S, [b.time for b in grid.beats], grid.grid_end_time)
