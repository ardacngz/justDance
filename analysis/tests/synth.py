"""Synthetic songs with known beat and downbeat times, for tests.

A simple 4/4 pop loop: kick on 1 and 3 (louder on 1), snare on 2 and 4,
hi-hat on eighths, bass on every beat and a chord per bar. The chord changes on
each downbeat, which gives the tracker the same cue real songs do.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44100
CHORD_ROOTS_HZ = [110.0, 87.31, 130.81, 98.0]  # A, F, C, G


@dataclass
class SynthSong:
    audio: np.ndarray  # (n, 2) float
    sr: int
    beats: np.ndarray  # true beat times, seconds
    downbeats: np.ndarray  # true downbeat times, seconds
    stems: dict[str, np.ndarray] | None = None  # each instrument alone, (n, 2); they sum to audio

    def write(self, path: Path) -> Path:
        sf.write(str(path), self.audio, self.sr, subtype="PCM_16")
        return path

    def write_stems(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in self.stems.items():
            sf.write(str(folder / f"{name}.wav"), data, self.sr, subtype="FLOAT")
        return folder


def _env(n: int, sr: int, decay_s: float) -> np.ndarray:
    return np.exp(-np.arange(n) / sr / decay_s)


def _add(buf: np.ndarray, sig: np.ndarray, t: float, sr: int) -> None:
    i = int(round(t * sr))
    j = min(i + len(sig), len(buf))
    if 0 <= i < len(buf):
        buf[i:j] += sig[: j - i]


def beat_times(bpm: float, n_beats: int, start: float = 0.5, drift: float = 0.0) -> np.ndarray:
    """Beat times for a tempo that changes linearly by `drift` (e.g. 0.03 = +3%) over the song."""
    times = [start]
    for k in range(1, n_beats):
        tempo = bpm * (1 + drift * k / max(n_beats - 1, 1))
        times.append(times[-1] + 60.0 / tempo)
    return np.asarray(times)


def make_song(bpm: float = 120.0, bars: int = 16, start: float = 0.5, pickup: int = 0,
              drift: float = 0.0, seed: int = 0, tail: float = 1.0,
              drumless_bars: int = 0, drum_break: tuple[int, int] = (0, 0)) -> SynthSong:
    """`pickup` beats come before the first downbeat (an anacrusis).
    The first `drumless_bars` bars have only bass and chords, like a soft intro;
    bars drum_break[0] up to (not including) drum_break[1] also have no drums.
    The separate instruments are returned as stems: drums, bass, piano (chords)."""
    rng = np.random.default_rng(seed)
    n_beats = pickup + 4 * bars
    beats = beat_times(bpm, n_beats, start, drift)
    downbeats = beats[pickup::4]
    beat_len = 60.0 / bpm
    n = int((beats[-1] + beat_len + tail) * SR)
    drums, bass, chords = np.zeros(n), np.zeros(n), np.zeros(n)

    # Instruments
    kn = int(0.25 * SR)
    kt = np.arange(kn) / SR
    kick = np.sin(2 * np.pi * np.cumsum(50 + 70 * np.exp(-kt / 0.03)) / SR) * _env(kn, SR, 0.08)
    sn = int(0.18 * SR)
    snare = (0.6 * rng.standard_normal(sn) + 0.5 * np.sin(2 * np.pi * 190 * np.arange(sn) / SR)) * _env(sn, SR, 0.05)
    hn = int(0.05 * SR)
    hat = np.diff(rng.standard_normal(hn + 1)) * _env(hn, SR, 0.012)

    for k, t in enumerate(beats):
        pos = (k - pickup) % 4  # 0 = downbeat
        bar = (k - pickup) // 4
        nxt = beats[k + 1] if k + 1 < len(beats) else t + beat_len
        if bar >= drumless_bars and not drum_break[0] <= bar < drum_break[1]:
            if pos in (0, 2):
                _add(drums, kick * (1.0 if pos == 0 else 0.7), t, SR)
            if pos in (1, 3):
                _add(drums, snare * 0.5, t, SR)
            _add(drums, hat * 0.25, t, SR)
            _add(drums, hat * 0.15, (t + nxt) / 2, SR)

        root = CHORD_ROOTS_HZ[bar % len(CHORD_ROOTS_HZ)]
        bn = int((nxt - t) * SR)
        bt = np.arange(bn) / SR
        _add(bass, 0.25 * np.sin(2 * np.pi * root * bt) * _env(bn, SR, 0.25), t, SR)

    for b, t in enumerate(downbeats):
        root = CHORD_ROOTS_HZ[b % len(CHORD_ROOTS_HZ)] * 2
        bar_end = downbeats[b + 1] if b + 1 < len(downbeats) else t + 4 * beat_len
        cn = int((bar_end - t) * SR)
        ct = np.arange(cn) / SR
        chord = sum(np.sin(2 * np.pi * root * r * ct) for r in (1.0, 1.26, 1.5))
        _add(chords, 0.06 * chord * np.minimum(1.0, ct / 0.01), t, SR)

    buf = drums + bass + chords
    gain = 0.8 / np.max(np.abs(buf))
    stereo = lambda x: np.stack([x * gain, x * gain], axis=1)
    return SynthSong(audio=stereo(buf), sr=SR, beats=beats, downbeats=downbeats,
                     stems={"drums": stereo(drums), "bass": stereo(bass), "piano": stereo(chords)})
