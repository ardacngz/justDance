"""Tests for Extra 4, pauses (analysis/pauses.py)."""

from __future__ import annotations

import numpy as np
import pytest

from analysis.energy import CURVE_HOP_S, compute_energy
from analysis.grid import build_grid
from analysis.pauses import SILENCE_DB, find_pauses
from analysis.tests.synth import make_song

HOP = CURVE_HOP_S
IBI = 0.5
BEATS = 1.0 + np.arange(32) * IBI  # beats 1.0 .. 16.5 s, grid ends at 17.0 s
GRID_END = BEATS[-1] + IBI
LOUD, QUIET = -10.0, -60.0


def curve(*silent_spans, level=QUIET, seconds=18.0):
    """A loud curve with the given (start, end) spans set to `level`."""
    t = np.arange(int(seconds / HOP)) * HOP
    c = np.full(len(t), LOUD)
    for a, b in silent_spans:
        c[(t >= a - 1e-9) & (t < b - 1e-9)] = level
    return c


def spans(pauses):
    return [(p.start_beat, p.end_beat) for p in pauses]


def test_a_silent_bar_on_the_beats_is_one_4_beat_pause():
    p = find_pauses(curve((BEATS[8], BEATS[12])), HOP, BEATS, GRID_END)
    assert spans(p) == [(8, 12)]
    assert p[0].start_time == pytest.approx(BEATS[8]) and p[0].end_time == pytest.approx(BEATS[12])
    assert p[0].kind == "silence" and p[0].level_db == pytest.approx(QUIET, abs=0.1)


def test_silence_starting_mid_beat_covers_only_fully_silent_beats():
    p = find_pauses(curve((BEATS[10] + 0.25, BEATS[13] + 0.25)), HOP, BEATS, GRID_END)
    assert spans(p) == [(11, 13)]


def test_silence_shorter_than_a_beat_is_not_a_pause():
    assert find_pauses(curve((BEATS[5] + 0.1, BEATS[5] + 0.4)), HOP, BEATS, GRID_END) == []


def test_gaps_between_staccato_hits_are_not_pauses():
    """Real-song case: 0.4 s gaps between short hits, one hit per beat."""
    gaps = [(b + 0.08, b + 0.48) for b in BEATS[16:24]]
    assert find_pauses(curve(*gaps), HOP, BEATS, GRID_END) == []


def test_quiet_but_not_silent_is_not_a_pause():
    assert find_pauses(curve((BEATS[8], BEATS[16]), level=SILENCE_DB + 8), HOP, BEATS, GRID_END) == []


def test_silence_before_the_first_beat_is_lead_in_not_a_pause():
    assert find_pauses(curve((0.0, BEATS[0])), HOP, BEATS, GRID_END) == []


def test_silence_at_the_end_runs_to_the_grid_end():
    p = find_pauses(curve((BEATS[28], 18.0)), HOP, BEATS, GRID_END)
    assert spans(p) == [(28, 32)]
    assert p[0].end_time == pytest.approx(GRID_END)


def test_a_beat_cut_short_at_the_end_of_a_clip_is_not_a_pause():
    beats = BEATS[:10]
    end = beats[-1] + 0.03  # last beat lasts only 30 ms (clip ends)
    assert find_pauses(curve((beats[-1], 18.0)), HOP, beats, end) == []


def test_two_pauses_are_kept_apart_and_in_order():
    p = find_pauses(curve((BEATS[4], BEATS[6]), (BEATS[20], BEATS[24])), HOP, BEATS, GRID_END)
    assert spans(p) == [(4, 6), (20, 24)]


def test_silent_bar_in_a_synthetic_song():
    song = make_song(bpm=120, bars=8)
    i, j = (int(round(t * song.sr)) for t in (song.downbeats[4], song.downbeats[5]))
    song.audio[i:j] = 0.0  # bar 4 is silent
    grid = build_grid(song.beats, song.downbeats, 0.5)
    e = compute_energy(song.audio.mean(axis=1), song.sr, [b.time for b in grid.beats], grid.grid_end_time,
                       [(c.start_time, c.end_time) for c in grid.counts8])
    p = find_pauses(e.curve_db, HOP, [b.time for b in grid.beats], grid.grid_end_time)
    assert spans(p) == [(16, 20)]
