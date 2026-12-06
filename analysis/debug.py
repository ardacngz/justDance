"""Debug outputs for checking the analysis by ear and eye.

    write_click_track: the song with a high click on every downbeat and a low
    click on every other beat. Wrong beats are easy to hear.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

CLICK_S = 0.03
DOWNBEAT_HZ = 1500.0
BEAT_HZ = 900.0
CLICK_GAIN = 0.5
MUSIC_GAIN = 0.6


def _click(freq: float, sr: int) -> np.ndarray:
    t = np.arange(int(CLICK_S * sr)) / sr
    return np.sin(2 * np.pi * freq * t) * np.exp(-t / (CLICK_S / 5))


def write_click_track(wav_path: Path | str, beats, downbeats, dest: Path | str) -> Path:
    audio, sr = sf.read(str(wav_path), dtype="float64", always_2d=True)
    mix = audio * MUSIC_GAIN
    down = set(np.round(np.asarray(downbeats, float), 6))
    hi, lo = _click(DOWNBEAT_HZ, sr), _click(BEAT_HZ, sr)

    for t in np.asarray(beats, float):
        click = hi if round(float(t), 6) in down else lo
        start = int(round(t * sr))
        end = min(start + len(click), len(mix))
        if 0 <= start < len(mix):
            mix[start:end] += CLICK_GAIN * click[: end - start, None]

    dest = Path(dest)
    sf.write(str(dest), np.clip(mix, -1.0, 1.0), sr, subtype="PCM_16")
    return dest
