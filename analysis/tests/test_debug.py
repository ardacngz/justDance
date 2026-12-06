"""Tests for step 5 debug outputs (analysis/debug.py)."""

from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

from analysis.build import build_analysis
from analysis.debug import write_analysis_plot, write_click_track
from analysis.tests.test_build import make_inputs

SR = 44100


@pytest.fixture
def song(tmp_path):
    audio, beats, grid = make_inputs()
    wav = tmp_path / "input.wav"
    n = int(audio.duration_s * SR)
    sf.write(str(wav), 0.3 * np.sin(np.arange(n) * 0.05)[:, None].repeat(2, axis=1), SR, subtype="PCM_16")
    return wav, build_analysis(audio, beats, grid)


@pytest.mark.parametrize("seconds", [None, 75.0])  # short clip (one row) and a multi-row song
def test_plot_is_written(tmp_path, song, seconds):
    import matplotlib.image as mpimg

    wav, analysis = song
    if seconds:  # stretch the audio so the plot needs several rows
        sf.write(str(wav), np.zeros((int(seconds * SR), 2)), SR, subtype="PCM_16")
    dest = write_analysis_plot(wav, analysis, tmp_path / "analysis_debug.png")
    img = mpimg.imread(str(dest))
    assert img.shape[1] == 16 * 110  # 16 in wide at 110 dpi
    rows = 1 if seconds is None else 3
    assert img.shape[0] > (2.5 + 1.35 * rows) * 110 * 0.95  # taller for more rows


def test_click_track_has_song_length_and_clicks(tmp_path, song):
    wav, analysis = song
    times = [b.time for b in analysis.beats]
    downs = [b.time for b in analysis.beats if b.is_downbeat]
    dest = write_click_track(wav, times, downs, tmp_path / "clicks.wav", count8_starts=downs[::2])
    clicks, sr = sf.read(str(dest))
    original, _ = sf.read(str(wav))
    assert clicks.shape == original.shape
    i = int(round(times[3] * sr))
    assert np.abs(clicks[i: i + 200] - 0.6 * original[i: i + 200]).max() > 0.05  # a click is there
