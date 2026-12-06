"""Tests for step 1 (analysis/audio.py). They generate their own audio."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from analysis.audio import AudioError, normalize_audio, slugify

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def make_wav(path: Path, seconds: float = 2.0, sr: int = 48000, channels: int = 1,
             click_at: float | None = None) -> Path:
    """A quiet 440 Hz tone, optionally with one loud single-sample click."""
    n = int(round(seconds * sr))
    t = np.arange(n) / sr
    mono = 0.1 * np.sin(2 * np.pi * 440 * t)
    if click_at is not None:
        mono[int(round(click_at * sr))] = 0.9
    data = np.tile(mono[:, None], (1, channels)) if channels > 1 else mono
    sf.write(str(path), data, sr, subtype="PCM_16")
    return path


def make_mp3(wav: Path, mp3: Path) -> Path:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(wav),
         "-c:a", "libmp3lame", "-b:a", "192k", str(mp3)],
        check=True,
    )
    return mp3


def test_wav_becomes_reference_format(tmp_path):
    src = make_wav(tmp_path / "tone.wav", seconds=2.0, sr=48000, channels=1)
    info = normalize_audio(src, tmp_path / "out")

    assert info.path == tmp_path / "out" / "input.wav"
    meta = sf.info(str(info.path))
    assert (meta.samplerate, meta.channels, meta.subtype) == (44100, 2, "PCM_16")
    assert abs(info.duration_s - 2.0) < 0.001
    assert info.warnings == ()


def test_timing_is_preserved(tmp_path):
    """A click at exactly 1.000 s must still be at 1.000 s after resampling."""
    src = make_wav(tmp_path / "click.wav", seconds=2.0, sr=48000, click_at=1.0)
    info = normalize_audio(src, tmp_path / "out")

    data, sr = sf.read(str(info.path))
    peak_s = np.argmax(np.abs(data[:, 0])) / sr
    assert abs(peak_s - 1.0) < 0.001


def test_mp3_duration_matches(tmp_path):
    wav = make_wav(tmp_path / "tone.wav", seconds=2.0, sr=44100, channels=2)
    mp3 = make_mp3(wav, tmp_path / "tone.mp3")
    info = normalize_audio(mp3, tmp_path / "out")

    assert abs(info.duration_s - 2.0) < 0.01


def test_mp3_timing_is_preserved(tmp_path):
    """MP3 encoder delay must not shift the audio."""
    wav = make_wav(tmp_path / "click.wav", seconds=2.0, sr=44100, channels=2, click_at=1.0)
    mp3 = make_mp3(wav, tmp_path / "click.mp3")
    info = normalize_audio(mp3, tmp_path / "out")

    data, sr = sf.read(str(info.path))
    peak_s = np.argmax(np.abs(data[:, 0])) / sr
    assert abs(peak_s - 1.0) < 0.002


def test_rerun_is_byte_identical(tmp_path):
    src = make_wav(tmp_path / "tone.wav")
    a = normalize_audio(src, tmp_path / "a")
    b = normalize_audio(src, tmp_path / "b")

    assert a.path.read_bytes() == b.path.read_bytes()
    assert a.sha256 == b.sha256


def test_rerun_overwrites_and_leaves_no_temp_file(tmp_path):
    src = make_wav(tmp_path / "tone.wav")
    normalize_audio(src, tmp_path / "out")
    normalize_audio(src, tmp_path / "out")

    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["input.wav"]


def test_missing_file_raises(tmp_path):
    with pytest.raises(AudioError, match="not found"):
        normalize_audio(tmp_path / "nope.mp3", tmp_path / "out")


def test_file_without_audio_raises_and_writes_nothing(tmp_path):
    bad = tmp_path / "not_audio.mp3"
    bad.write_text("this is not audio")
    with pytest.raises(AudioError, match="could not decode"):
        normalize_audio(bad, tmp_path / "out")
    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize("name, slug", [
    ("My Song (Remix).mp3", "my-song-remix"),
    ("songs/Track_01.WAV", "track-01"),
    ("!!!.mp3", "song"),
])
def test_slugify(name, slug):
    assert slugify(name) == slug
