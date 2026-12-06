"""Tests for step 2 (analysis/beats.py).

Unit tests use hand-made beat lists. Tests marked `model` run Beat This! on
synthetic songs with known beat times (skip them with `-m "not model"`).
"""

from __future__ import annotations

import importlib.util
import json
import shutil

import numpy as np
import pytest
import soundfile as sf

from analysis import beats as B
from analysis.tests.synth import make_song

# Beats must land within 15 ms (half a frame at 30 fps) of the truth on synthetic
# songs. Exact per-beat snapping reaches ~4 ms here but jittered on a real song,
# so snapping only applies where neighbours agree; see beats.snap_to_onsets.
TOL_S = 0.015


def grid(bpm=120.0, n=32, start=0.5):
    return start + np.arange(n) * 60.0 / bpm


# ------------------------------------------------------------ clean_beats


def test_steady_grid_is_unchanged():
    beats = grid()
    r = B.clean_beats(beats, beats[::4])
    np.testing.assert_allclose(r.beats, beats)
    np.testing.assert_allclose(r.downbeats, beats[::4])
    assert r.bpm == pytest.approx(120.0)
    assert r.meter == 4
    assert not r.interpolated.any()
    assert r.warnings == ()


def test_missing_beats_are_filled_and_flagged():
    full = grid()
    beats = np.delete(full, [10, 20, 21])  # one gap of 1 beat, one of 2
    r = B.clean_beats(beats, full[::4])
    np.testing.assert_allclose(r.beats, full)
    assert list(np.flatnonzero(r.interpolated)) == [10, 20, 21]
    assert any("3 missing beat" in w for w in r.warnings)


@pytest.mark.parametrize("offset", [-0.06, 0.06])
def test_spurious_extra_beat_is_removed(offset):
    full = grid()
    beats = np.sort(np.append(full, full[12] + offset))
    r = B.clean_beats(beats, full[::4])
    np.testing.assert_allclose(r.beats, full)


def test_beat_splitting_one_gap_in_two_is_removed():
    """Real-song case: 263 ms + 243 ms where one 480 ms beat should be."""
    full = grid(bpm=125, n=40)
    extra = full[20] + 0.263
    beats = np.sort(np.append(full, extra))
    r = B.clean_beats(beats, full[::4])
    np.testing.assert_allclose(r.beats, full)
    np.testing.assert_allclose(r.downbeats, full[::4])


def test_two_short_gaps_that_do_not_add_up_to_a_beat_are_kept():
    """Swing-like spacing (0.7 + 0.7 beat) is not one split beat."""
    beats = np.cumsum([0.5] + [0.35, 0.35, 0.3] * 12)
    r = B.clean_beats(beats, [])
    assert len(r.beats) == len(beats)


def test_three_four_time_is_detected_and_warned():
    beats = grid(n=30)
    r = B.clean_beats(beats, beats[::3])
    assert r.meter == 3
    assert any("4/4" in w for w in r.warnings)


def test_no_downbeats_warns():
    r = B.clean_beats(grid(), [])
    assert r.meter is None
    assert len(r.downbeats) == 0
    assert any("downbeats" in w for w in r.warnings)


def test_downbeat_far_from_any_beat_is_ignored():
    beats = grid()
    r = B.clean_beats(beats, np.append(beats[::4], beats[5] + 0.25))
    np.testing.assert_allclose(r.downbeats, beats[::4])


@pytest.mark.parametrize("bpm", [60.0, 200.0])
def test_tempo_outside_range_warns(bpm):
    r = B.clean_beats(grid(bpm=bpm), [])
    assert r.bpm == pytest.approx(bpm)
    assert any("half or double" in w for w in r.warnings)


def test_unsteady_tempo_warns():
    rng = np.random.default_rng(1)
    beats = np.cumsum(0.5 * (1 + rng.uniform(-0.12, 0.12, 40)))
    r = B.clean_beats(beats, beats[::4])
    assert any("steady tempo" in w for w in r.warnings)


def test_too_few_beats_raises():
    with pytest.raises(B.BeatError, match="only 5 beats"):
        B.clean_beats(grid(n=5), [])


# ------------------------------------------------------- refine / trim / snap


def test_refine_peaks_finds_subframe_maximum():
    frames = np.arange(50, dtype=float)
    true_peak = 20.3
    logits = -((frames - true_peak) ** 2)  # a parabola peaking between frames
    np.testing.assert_allclose(B.refine_peaks(logits, np.array([20.0])), [true_peak])


def test_refine_peaks_leaves_edges_and_flat_spots():
    logits = np.zeros(10)
    np.testing.assert_allclose(B.refine_peaks(logits, np.array([0.0, 5.0, 9.0])), [0.0, 5.0, 9.0])


def test_trim_drops_only_silent_edge_beats():
    sr = 8000
    y = np.zeros(10 * sr)
    y[2 * sr: 8 * sr] = 0.3 * np.sin(np.arange(6 * sr))  # sound from 2 s to 8 s
    y[4 * sr: 5 * sr] = 0.0  # a silent break inside the song
    beats = np.arange(0.25, 10, 0.5)
    kept = B.trim_silent_edges(beats, y, sr)
    assert kept[0] == pytest.approx(2.25)
    assert kept[-1] == pytest.approx(7.75)
    assert 4.25 in kept and 4.75 in kept  # the inner break keeps its beats


def test_snap_moves_beats_onto_onsets():
    times = np.arange(0, 10, 0.001)
    env = np.zeros_like(times)
    true = np.arange(0.5, 9.5, 0.5)
    for t in true:
        env[np.argmin(np.abs(times - t))] = 1.0
    late = true + 0.02  # the model's typical lateness
    snapped, clear = B.snap_to_onsets(late, times, env)
    np.testing.assert_allclose(snapped, true, atol=0.0011)
    assert clear.all()


def test_snap_ignores_an_onset_that_disagrees_with_the_neighbours():
    """A syncopated note 40 ms before one beat must not drag that beat."""
    times = np.arange(0, 10, 0.001)
    env = np.zeros_like(times)
    true = np.arange(0.5, 9.5, 0.5)
    for i, t in enumerate(true):
        env[np.argmin(np.abs(times - t))] = 1.0
    env[np.argmin(np.abs(times - (true[6] - 0.025)))] = 2.0  # louder, earlier note in the window
    snapped, exact = B.snap_to_onsets(true + 0.02, times, env)
    assert not exact[6]
    assert snapped[6] == pytest.approx(true[6], abs=0.0011)
    assert exact[np.arange(len(true)) != 6].all()


def test_snap_falls_back_to_neighbour_shift_without_onset():
    times = np.arange(0, 10, 0.001)
    env = np.zeros_like(times)
    true = np.arange(0.5, 9.5, 0.5)
    for i, t in enumerate(true):
        if i != 6:  # beat 6 has no onset
            env[np.argmin(np.abs(times - t))] = 1.0
    snapped, clear = B.snap_to_onsets(true + 0.02, times, env)
    assert not clear[6]
    assert snapped[6] == pytest.approx(true[6], abs=0.0011)


# ------------------------------------------------------- beats.json reuse


def test_saved_beats_are_reused_only_if_current(tmp_path):
    wav = tmp_path / "input.wav"
    sf.write(str(wav), np.zeros(44100), 44100, subtype="PCM_16")
    beats = grid()
    result = B.clean_beats(beats, beats[::4])
    B.write_beats_json(result, wav, tmp_path / "beats.json")

    loaded = B.load_current(tmp_path)
    assert loaded is not None
    np.testing.assert_allclose(loaded.beats, result.beats, atol=1e-4)
    assert B.load_current(tmp_path, snap=False) is None  # different settings

    data = json.loads((tmp_path / "beats.json").read_text())
    data["tracker"]["algorithm_version"] = B.ALGORITHM_VERSION - 1
    (tmp_path / "beats.json").write_text(json.dumps(data))
    assert B.load_current(tmp_path) is None  # older algorithm

    B.write_beats_json(result, wav, tmp_path / "beats.json")
    sf.write(str(wav), np.ones(44100) * 0.1, 44100, subtype="PCM_16")
    assert B.load_current(tmp_path) is None  # input.wav changed


# ------------------------------------------------------- model, end to end

requires_beat_this = pytest.mark.skipif(
    importlib.util.find_spec("beat_this") is None, reason="beat-this not installed"
)


def _match(est, truth):
    """For each true time, the nearest estimate's error."""
    d = est[None, :] - truth[:, None]
    return d[np.arange(len(truth)), np.argmin(np.abs(d), axis=1)]


SONGS = {  # name: (make_song arguments, allowed beat error in seconds)
    "steady-120": (dict(bpm=120), TOL_S),
    "steady-97-late-start": (dict(bpm=97, start=1.3), TOL_S),
    "pickup-128": (dict(bpm=128, pickup=1), TOL_S),
    "drift-110": (dict(bpm=110, drift=0.03), TOL_S),
    "off-grid-phase": (dict(bpm=120, start=0.51), TOL_S),  # worst case for the raw model
    "drumless-intro": (dict(bpm=124, drumless_bars=4, pickup=2), TOL_S),  # few sharp onsets
}


@pytest.mark.model
@requires_beat_this
@pytest.mark.parametrize("name", SONGS)
def test_beats_on_synthetic_songs(tmp_path, name):
    kwargs, tol = SONGS[name]
    song = make_song(bars=24, **kwargs)
    wav = song.write(tmp_path / "song.wav")
    r = B.track_beats(wav)

    err = _match(r.beats, song.beats)
    assert np.abs(err).max() < tol, f"worst beat error {np.abs(err).max() * 1000:.1f} ms"

    down_err = _match(r.downbeats, song.downbeats)
    assert np.abs(down_err).max() < tol
    assert len(r.downbeats) <= len(song.downbeats) + 1  # at most one extra in the decay tail

    assert r.beats[0] > song.beats[0] - tol  # nothing invented in the silent lead-in
    assert r.meter == 4
    if kwargs.get("drift", 0) == 0:
        assert r.bpm == pytest.approx(kwargs["bpm"], abs=0.5)


@pytest.mark.model
@requires_beat_this
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_cli_writes_beats_json_and_click_track(tmp_path):
    from analysis.__main__ import main

    src = make_song(bars=8).write(tmp_path / "Song.wav")
    out = tmp_path / "out"
    assert main(["beats", str(src), "--out", str(out)]) == 0

    data = json.loads((out / "beats.json").read_text())
    assert set(data) >= {"bpm", "meter", "beats", "downbeats", "interpolated_beats", "warnings", "input_sha256"}
    assert data["meter"] == 4
    assert all(b2 > b1 for b1, b2 in zip(data["beats"], data["beats"][1:]))
    assert set(data["downbeats"]) <= set(data["beats"])

    clicks = sf.info(str(out / "debug_clicks.wav"))
    assert clicks.frames == sf.info(str(out / "input.wav")).frames
