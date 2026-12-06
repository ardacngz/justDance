"""Tests for step 3 (analysis/grid.py). Pure numpy except the last two."""

from __future__ import annotations

import importlib.util
import json
import shutil

import numpy as np
import pytest

from analysis import beats as B
from analysis.grid import GridError, build_grid, check_grid, infer_downbeats
from analysis.tests.synth import make_song

IBI = 0.5


def times(n, start=1.0):
    return start + np.arange(n) * IBI


def build(n, down_idx, **kw):
    t = times(n)
    grid = build_grid(t, t[list(down_idx)], IBI, **kw)
    assert check_grid(grid.to_dict()) == []
    return grid


def summary(grid):
    """(start_beat, n_beats, is_pickup) for every count."""
    return [(c.start_beat, c.n_beats, c.is_pickup) for c in grid.counts8]


# ------------------------------------------------------------ infer_downbeats


def test_regular_downbeats_are_kept():
    assert infer_downbeats(32, list(range(0, 32, 4)))[0] == list(range(0, 32, 4))


def test_missing_downbeats_are_filled_in():
    downs, warnings = infer_downbeats(32, [0, 4, 16, 28])
    assert downs == list(range(0, 32, 4))
    assert warnings == []


def test_late_first_downbeat_is_extended_back():
    downs, _ = infer_downbeats(33, [9, 13, 17])
    assert downs == list(range(1, 33, 4))  # one pickup beat


def test_lone_wrong_downbeat_is_ignored():
    downs, warnings = infer_downbeats(32, [0, 4, 8, 10, 12, 16, 20])
    assert downs == list(range(0, 32, 4))
    assert any("ignored 1" in w for w in warnings)


def test_phase_shift_makes_one_short_bar():
    # bars every 4 beats, then an inserted 2-beat bar at beat 12
    downs, warnings = infer_downbeats(34, [0, 4, 8, 14, 18, 22, 26, 30])
    assert downs == [0, 4, 8, 12, 14, 18, 22, 26, 30]
    assert any("shifts at beat 14" in w and "2 beat" in w for w in warnings)


def test_no_downbeats_assumes_first_beat():
    downs, warnings = infer_downbeats(16, [])
    assert downs == [0, 4, 8, 12]
    assert any("no downbeats" in w for w in warnings)


def test_scattered_downbeats_use_the_most_common_phase():
    downs, _ = infer_downbeats(32, [1, 6, 13])  # no neighbours agree; 1 and 13 share a phase
    assert downs[0] == 1


# ------------------------------------------------------------ build_grid


def test_regular_song():
    g = build(32, range(0, 32, 4))
    assert len(g.bars) == 8
    assert summary(g) == [(0, 8, False), (8, 8, False), (16, 8, False), (24, 8, False)]
    b = g.beats[13]
    assert (b.bar, b.beat_in_bar, b.count8, b.count_in_8, b.is_downbeat) == (3, 2, 1, 6, False)
    assert g.beats[16].is_downbeat and g.beats[16].count_in_8 == 1
    assert g.warnings == ()


def test_pickup_beats():
    g = build(35, range(3, 35, 4))  # 3 pickup beats, then 8 bars
    assert summary(g)[0] == (0, 3, True)
    assert [(b.bar, b.beat_in_bar, b.count_in_8) for b in g.beats[:3]] == [(-1, 2, 6), (-1, 3, 7), (-1, 4, 8)]
    assert g.beats[3].is_downbeat and g.beats[3].count8 == 1 and g.beats[3].count_in_8 == 1
    assert g.bars[0].start_beat == 3


def test_odd_number_of_bars_ends_with_a_one_bar_count():
    g = build(20, range(0, 20, 4))  # 5 bars
    assert summary(g) == [(0, 8, False), (8, 8, False), (16, 4, False)]


def test_partial_last_bar():
    g = build(30, range(0, 30, 4))  # 7 bars + 2 beats
    assert g.bars[-1].n_beats == 2
    assert summary(g)[-1] == (28, 2, False)
    assert any("2 beat(s) into its last bar" in w for w in g.warnings)


def test_short_bar_stands_alone_and_counting_restarts_after_it():
    g = build(34, [0, 4, 8, 14, 18, 22, 26, 30])
    assert summary(g) == [(0, 8, False), (8, 4, False), (12, 2, False),
                          (14, 8, False), (22, 8, False), (30, 4, False)]


def test_grid_times_and_end():
    g = build(32, range(0, 32, 4))
    assert g.grid_start_time == pytest.approx(1.0)
    assert g.grid_end_time == pytest.approx(1.0 + 32 * IBI)
    assert g.counts8[-1].end_time == pytest.approx(g.grid_end_time)
    assert g.bars[1].start_time == pytest.approx(3.0)


def test_grid_end_is_capped_at_song_duration():
    g = build(32, range(0, 32, 4), duration=16.7)
    assert g.grid_end_time == pytest.approx(16.7)


def test_interpolated_flag_is_carried():
    flags = np.zeros(32, dtype=bool)
    flags[5] = True
    g = build(32, range(0, 32, 4), interpolated=flags)
    assert [b.index for b in g.beats if b.interpolated] == [5]


def test_unsorted_beats_raise():
    with pytest.raises(GridError, match="strictly increase"):
        build_grid([0.0, 1.0, 0.5, 2.0, 3.0], [0.0], IBI)


# ------------------------------------------------------------ check_grid


def test_check_grid_catches_a_gap():
    d = build(32, range(0, 32, 4)).to_dict()
    d["counts8"][1]["start_beat"] += 1
    d["counts8"][1]["n_beats"] -= 1
    assert any("gap or overlap" in e for e in check_grid(d))


def test_check_grid_catches_a_wrong_downbeat_flag():
    d = build(32, range(0, 32, 4)).to_dict()
    d["beats"][5]["is_downbeat"] = True
    assert check_grid(d)


# ------------------------------------------------------------ end to end

requires_beat_this = pytest.mark.skipif(
    importlib.util.find_spec("beat_this") is None, reason="beat-this not installed"
)


@pytest.mark.model
@requires_beat_this
@pytest.mark.parametrize("pickup", [0, 1, 3])
def test_grid_on_synthetic_song(tmp_path, pickup):
    song = make_song(bpm=120, bars=16, pickup=pickup)
    r = B.track_beats(song.write(tmp_path / "song.wav"))
    g = build_grid(r.beats, r.downbeats, r.median_ibi_s, interpolated=r.interpolated)
    assert check_grid(g.to_dict()) == []

    if pickup:
        assert g.counts8[0].is_pickup and g.counts8[0].n_beats == pickup
    # every true downbeat starts a bar; true 8-count starts are every other downbeat
    bar_times = np.array([b.start_time for b in g.bars])
    for d in song.downbeats:
        assert np.min(np.abs(bar_times - d)) < 0.015
    count_times = np.array([c.start_time for c in g.counts8 if not c.is_pickup])
    for d in song.downbeats[::2]:
        assert np.min(np.abs(count_times - d)) < 0.015


@pytest.mark.model
@requires_beat_this
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_cli_grid_writes_grid_json_and_reuses_beats(tmp_path, monkeypatch):
    from analysis.__main__ import main

    src = make_song(bars=8, pickup=1).write(tmp_path / "Song.wav")
    out = tmp_path / "out"
    assert main(["grid", str(src), "--out", str(out)]) == 0
    data = json.loads((out / "grid.json").read_text())
    assert check_grid(data) == []
    assert data["counts8"][0]["is_pickup"]

    # Second run must reuse beats.json instead of running the model.
    def boom(*a, **k):
        raise AssertionError("beat tracking ran again")
    monkeypatch.setattr(B, "track_beats", boom)
    assert main(["grid", str(src), "--out", str(out)]) == 0
