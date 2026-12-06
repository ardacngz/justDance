"""Debug outputs for checking the analysis by ear and eye.

    write_click_track: the song with a high click on every downbeat, a low click
    on every other beat, and (optionally) an extra-high, longer click at the start
    of every 8-count. Wrong beats and misplaced phrases are easy to hear.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

CLICK_S = 0.03
COUNT8_HZ = 2400.0
DOWNBEAT_HZ = 1500.0
BEAT_HZ = 900.0
CLICK_GAIN = 0.5
MUSIC_GAIN = 0.6


def _click(freq: float, sr: int, length_s: float = CLICK_S) -> np.ndarray:
    t = np.arange(int(length_s * sr)) / sr
    return np.sin(2 * np.pi * freq * t) * np.exp(-t / (length_s / 5))


def write_click_track(wav_path: Path | str, beats, downbeats, dest: Path | str,
                      count8_starts=()) -> Path:
    audio, sr = sf.read(str(wav_path), dtype="float64", always_2d=True)
    mix = audio * MUSIC_GAIN
    down = set(np.round(np.asarray(downbeats, float), 6))
    count8 = set(np.round(np.asarray(count8_starts, float), 6))
    top, hi, lo = _click(COUNT8_HZ, sr, 2 * CLICK_S), _click(DOWNBEAT_HZ, sr), _click(BEAT_HZ, sr)

    for t in np.asarray(beats, float):
        key = round(float(t), 6)
        click = top if key in count8 else hi if key in down else lo
        start = int(round(t * sr))
        end = min(start + len(click), len(mix))
        if 0 <= start < len(mix):
            mix[start:end] += CLICK_GAIN * click[: end - start, None]

    dest = Path(dest)
    sf.write(str(dest), np.clip(mix, -1.0, 1.0), sr, subtype="PCM_16")
    return dest
