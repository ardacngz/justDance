"""Tests for Extra 1, loudness (analysis/energy.py)."""

from __future__ import annotations

import numpy as np
import pytest

from analysis.energy import CURVE_HOP_S, compute_energy
from analysis.grid import build_grid
from analysis.tests.synth import SR, make_song

IBI = 0.5


def tone(seconds: float, amp: float) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return amp * np.sin(2 * np.pi * 220 * t)


def energy_for(y: np.ndarray, beat_times: np.ndarray, count_beats: int = 8):
    end = beat_times[-1] + IBI
    spans = [(beat_times[i], beat_times[i + count_beats] if i + count_beats < len(beat_times) else end)
             for i in range(0, len(beat_times), count_beats)]
    return compute_energy(y, SR, beat_times, end, spans)


def test_loud_half_scores_high_and_quiet_half_low():
    y = np.concatenate([tone(8, 0.02), tone(8, 0.5)])  # quiet 8 s (-28 dB), then loud 8 s
    beats = np.arange(0, 16, IBI)
    e = energy_for(y, beats)
    assert np.all(e.beats[:16] < 0.05) and np.all(e.beats[16:] > 0.95)
    assert e.counts8[0] < 0.05 and e.counts8[-1] > 0.95
    assert e.db_at_1 - e.db_at_0 == pytest.approx(20 * np.log10(0.5 / 0.02), abs=0.5)


def test_a_loud_beat_does_not_bleed_into_the_quiet_beat_before_it():
    y = np.concatenate([np.zeros(4 * SR), tone(4, 0.5)])
    e = energy_for(y, np.arange(0, 8, IBI))
    assert e.beats[7] == pytest.approx(0.0) and e.beats[8] == pytest.approx(1.0, abs=1e-6)  # silent | loud


def test_values_stay_between_0_and_1_and_silence_is_safe():
    y = np.concatenate([np.zeros(4 * SR), tone(4, 0.3), tone(4, 0.9), np.zeros(4 * SR)])
    e = energy_for(y, np.arange(0, 16, IBI))
    for arr in (e.beats, e.counts8, e.curve):
        assert np.all(np.isfinite(arr)) and arr.min() >= 0 and arr.max() <= 1
    assert e.beats[0] == 0.0  # digital silence


def test_constant_loudness_gives_one_half():
    e = energy_for(tone(10, 0.3), np.arange(0, 10, IBI))
    assert np.allclose(e.beats, 0.5) and np.allclose(e.counts8, 0.5)


def test_curve_has_20_values_per_second():
    y = tone(10.02, 0.3)
    e = energy_for(y, np.arange(0, 10, IBI))
    assert len(e.curve) == int(np.ceil(len(y) / SR / CURVE_HOP_S))


def test_a_span_shorter_than_one_frame_hop_still_gets_a_value():
    y = tone(4, 0.3)
    e = compute_energy(y, SR, [0.0, 0.004, 1.0, 2.0], 3.0, [(0.0, 0.004), (0.004, 3.0)])
    assert np.all(np.isfinite(e.beats)) and np.all(np.isfinite(e.counts8))


def test_drumless_intro_is_quieter_than_the_rest():
    song = make_song(bpm=120, bars=12, drumless_bars=4)
    grid = build_grid(song.beats, song.downbeats, 0.5)
    y = song.audio.mean(axis=1)
    e = compute_energy(y, song.sr, [b.time for b in grid.beats], grid.grid_end_time,
                       [(c.start_time, c.end_time) for c in grid.counts8])
    intro, rest = e.counts8[:2], e.counts8[2:]  # 4 drumless bars = 2 8-counts
    assert intro.max() < rest.min()
