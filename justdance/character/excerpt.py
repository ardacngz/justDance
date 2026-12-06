"""Pick the part of the song the audio LLM hears when designing the coach.

Sending the whole song is the slowest part of the stage: the model has to take
in every second of audio. A ~30 s excerpt of the song's main sound is enough to
hear genre, era, mood, instruments and vocals.

The excerpt is the loudest stretch of about `seconds`, starting and ending on
8-count boundaries so it is a musical phrase, not a random cut. Loudness comes
from analysis.json (counts8[].energy, Arda's Extra 1) when present, otherwise
from input.wav itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .analysis_view import Analysis

WHOLE_SONG_FACTOR = 1.2  # songs shorter than 1.2 x the excerpt are sent whole
MIN_FILL = 0.75  # an 8-count-aligned window must cover at least 75% of `seconds`


@dataclass(frozen=True)
class Excerpt:
    start_s: float
    end_s: float
    source: str  # where the loudness came from: "analysis energy" or "audio"

    @property
    def duration_s(self) -> float:
        return self.end_s - self.start_s

    def note(self, song_duration_s: float) -> str:
        """One line for the LLM prompt, so it knows it hears only part of the song."""
        return (f"You hear a {self.duration_s:.0f}-second excerpt ({self.start_s:.0f}-{self.end_s:.0f} s of "
                f"{song_duration_s:.0f} s): the loudest stretch of the song, chosen to show its main sound. "
                "Design for the whole song.")


def _audio_power(wav_path: Path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    audio, sr = sf.read(str(wav_path), dtype="float64", always_2d=True)
    y = audio.mean(axis=1)
    return np.concatenate([[0.0], np.cumsum(y ** 2)]), sr


def _windows(analysis: Analysis, seconds: float, duration: float) -> list[tuple[float, float]]:
    counts = [c for c in analysis.counts8 if not c.is_pickup]
    if not counts:  # no grid: plain windows every 2 s
        return [(s, min(s + seconds, duration)) for s in np.arange(0.0, max(duration - seconds, 0.0) + 1e-9, 2.0)]
    bounds = sorted({c.start_time for c in counts} | {c.end_time for c in counts})
    out = []
    for c in counts:
        ends = [b for b in bounds if c.start_time < b <= c.start_time + seconds + 1e-6]
        end = ends[-1] if ends else c.end_time
        if end - c.start_time < MIN_FILL * seconds:
            end = min(c.start_time + seconds, duration)
        out.append((c.start_time, end))
    return out


def pick_excerpt(analysis: Analysis, wav_path: Path, seconds: float) -> Excerpt | None:
    """The loudest ~`seconds` stretch, or None to send the whole song."""
    duration = analysis.song.duration_s
    if seconds <= 0 or duration <= seconds * WHOLE_SONG_FACTOR:
        return None
    windows = _windows(analysis, seconds, duration)

    counts = [c for c in analysis.counts8 if not c.is_pickup]  # windows never include the pickup
    if counts and all(c.energy is not None for c in counts):
        def score(a: float, b: float) -> float:  # overlap-weighted mean 8-count energy
            parts = [(min(b, c.end_time) - max(a, c.start_time), c.energy) for c in counts]
            parts = [(w, e) for w, e in parts if w > 0]
            total = sum(w for w, _ in parts)
            return sum(w * e for w, e in parts) / total if total else 0.0
        source = "analysis energy"
    else:
        cumsum, sr = _audio_power(wav_path)

        def score(a: float, b: float) -> float:  # mean power of the samples
            i, j = int(a * sr), max(int(b * sr), int(a * sr) + 1)
            j = min(j, len(cumsum) - 1)
            return (cumsum[j] - cumsum[i]) / max(j - i, 1)
        source = "audio"

    best = max(windows, key=lambda w: (score(*w), -w[0]))  # loudest; earliest on a tie
    return Excerpt(round(best[0], 3), round(best[1], 3), source)
