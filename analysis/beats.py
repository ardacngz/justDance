"""Step 2: beats, downbeats and tempo.

    Input:  <out_dir>/input.wav (from step 1)
    Output: <out_dir>/beats.json  (beat times, downbeat times, bpm, meter, warnings)

How it works:
  1. Beat This! (CPU) finds the beats and downbeats. It predicts at 50 frames
     per second, so its times are on a 20 ms grid and, on our synthetic tests,
     up to ~35 ms late depending on where a beat falls within a frame.
  2. Beats in digital silence before the music starts or after it ends are dropped.
  3. Each beat is snapped to the strongest audio onset just around it
     (librosa onset strength, ~1.5 ms resolution). Beats with no clear onset
     keep the model's time, shifted by the median correction of their neighbours.
  4. Clean-up: spurious extra beats are removed, missing beats filled in, and
     tempo and meter measured. This part is plain numpy (`clean_beats`) and is
     tested without the model.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

from analysis.audio import sha256_of

CHECKPOINT = "final0"
MODEL_FPS = 50  # Beat This! frame rate

MIN_BEATS = 8
BPM_RANGE = (70.0, 180.0)  # outside this, half/double tempo is likely
MAX_TEMPO_SPREAD = 0.04  # warn if the middle 90% of beat gaps vary more than ±4%
GAP_FILL_RATIO = 1.5  # a gap > 1.5 x median is missing beat(s)
EXTRA_BEAT_RATIO = 0.5  # a gap < 0.5 x median contains a spurious beat

SILENCE_DB = -40.0  # edge beats this far below a typical beat's loudness are dropped
ONSET_HOP = 64  # samples; ~1.45 ms at 44.1 kHz
SNAP_BEFORE_S = 0.05  # the model is late, so look further back than forward
SNAP_AFTER_S = 0.02
SNAP_MIN_STRENGTH = 0.3  # onset must be >= 30% of a typical beat's onset strength
NEIGHBOURS = 8  # beats either side used for the fallback shift

OUTPUT_NAME = "beats.json"


class BeatError(RuntimeError):
    """Beats could not be detected or are unusable."""


@dataclass(frozen=True)
class BeatResult:
    beats: np.ndarray  # seconds, strictly increasing
    downbeats: np.ndarray  # seconds, each one also in `beats`
    interpolated: np.ndarray  # bool per beat: inserted by clean-up, not detected
    bpm: float
    median_ibi_s: float  # median gap between beats
    meter: int | None  # most common beats per bar, None if < 2 downbeats
    warnings: tuple[str, ...] = field(default_factory=tuple)
    snapped: int = 0  # beats moved onto an audio onset
    trimmed: int = 0  # edge beats dropped because they were in silence


# ---------------------------------------------------------------- detection


@lru_cache(maxsize=2)
def _model(checkpoint: str):
    # Imported lazily: torch is slow to import and the clean-up doesn't need it.
    from beat_this.inference import Audio2Frames

    return Audio2Frames(checkpoint_path=checkpoint, device="cpu")


def refine_peaks(logits: np.ndarray, frames: np.ndarray) -> np.ndarray:
    """Sub-frame position of each peak, by fitting a parabola through 3 frames.

    `frames` may be fractional (Beat This! averages adjacent peaks); the nearest
    integer frame is used as the centre. Returns positions in frames.
    """
    out = np.asarray(frames, dtype=float).copy()
    for i, f in enumerate(out):
        c = int(round(f))
        if c <= 0 or c >= len(logits) - 1:
            continue
        a, b, d = logits[c - 1], logits[c], logits[c + 1]
        denom = a - 2 * b + d
        if denom < 0:  # a real maximum
            out[i] = c + float(np.clip(0.5 * (a - d) / denom, -0.5, 0.5))
    return out


def detect_beats(signal: np.ndarray, sr: int, checkpoint: str = CHECKPOINT) -> tuple[np.ndarray, np.ndarray]:
    """Raw beat and downbeat times (seconds) from Beat This!, refined to sub-frame."""
    from beat_this.model.postprocessor import Postprocessor

    beat_logits, downbeat_logits = _model(checkpoint)(signal, sr)
    beat_t, downbeat_t = Postprocessor(type="minimal", fps=MODEL_FPS)(beat_logits, downbeat_logits)
    beat_t, downbeat_t = np.asarray(beat_t, float), np.asarray(downbeat_t, float)
    if len(beat_t) == 0:
        return beat_t, downbeat_t

    refined = refine_peaks(beat_logits.cpu().numpy(), beat_t * MODEL_FPS) / MODEL_FPS
    # The postprocessor snapped every downbeat onto a beat; carry them over by index.
    idx = np.clip(np.searchsorted(beat_t, downbeat_t), 0, len(beat_t) - 1)
    return refined, refined[idx]


# ------------------------------------------------------ audio-based fixes


def _mono(signal: np.ndarray) -> np.ndarray:
    return signal.mean(axis=1) if signal.ndim == 2 else signal


def _local_rms(y: np.ndarray, sr: int, t: float) -> float:
    i = int(round(t * sr))
    seg = y[max(i - int(0.03 * sr), 0): i + int(0.1 * sr)]
    return float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0


def trim_silent_edges(beats: np.ndarray, y: np.ndarray, sr: int) -> np.ndarray:
    """Drop leading and trailing beats that sit in (near) silence.

    Beats inside the song are never dropped here: a quiet break keeps its grid.
    """
    if len(beats) == 0:
        return beats
    level = np.array([_local_rms(y, sr, t) for t in beats])
    ref = np.median(level[level > 0]) if np.any(level > 0) else 0.0
    if ref == 0.0:
        return beats
    loud = 20 * np.log10(np.maximum(level, 1e-12) / ref) > SILENCE_DB
    if not loud.any():
        return beats[:0]
    first, last = np.flatnonzero(loud)[[0, -1]]
    return beats[first: last + 1]


def onset_envelope(y: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    import librosa

    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=ONSET_HOP, n_fft=1024, center=True)
    times = librosa.frames_to_time(np.arange(len(env)), sr=sr, hop_length=ONSET_HOP)
    return times, env


def snap_to_onsets(beats: np.ndarray, times: np.ndarray, env: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Move each beat onto the strongest onset in [beat - 50 ms, beat + 20 ms].

    Returns the new times and a bool mask of beats that found a clear onset.
    Beats without one are shifted by the median shift of up to NEIGHBOURS
    beats on each side (0 if none of them snapped either).
    """
    n = len(beats)
    peak_t = np.full(n, np.nan)
    peak_v = np.zeros(n)
    for i, t in enumerate(beats):
        lo, hi = np.searchsorted(times, [t - SNAP_BEFORE_S, t + SNAP_AFTER_S])
        if hi - lo >= 3:
            k = lo + int(np.argmax(env[lo:hi]))
            peak_t[i], peak_v[i] = times[k], env[k]

    found = peak_v > 0
    if not found.any():
        return beats.copy(), np.zeros(n, dtype=bool)
    clear = found & (peak_v >= SNAP_MIN_STRENGTH * np.median(peak_v[found]))
    shift = np.where(clear, peak_t - beats, np.nan)

    out = beats.copy()
    for i in range(n):
        if clear[i]:
            out[i] = peak_t[i]
        else:
            near = shift[max(0, i - NEIGHBOURS): i + NEIGHBOURS + 1]
            near = near[~np.isnan(near)]
            out[i] = beats[i] + (float(np.median(near)) if len(near) else 0.0)
    return out, clear


# ----------------------------------------------------------------- clean-up


def _drop_extra_beats(beats: np.ndarray, median: float) -> np.ndarray:
    """Remove beats that sit much too close to a neighbour."""
    beats = list(beats)
    i = 1
    while i < len(beats):
        if beats[i] - beats[i - 1] >= EXTRA_BEAT_RATIO * median:
            i += 1
            continue
        # Keep whichever of the pair sits more regularly between its neighbours.
        a, b = beats[i - 1], beats[i]
        prev = beats[i - 2] if i >= 2 else a - median
        nxt = beats[i + 1] if i + 1 < len(beats) else b + median
        keep_a_err = abs((a - prev) - median) + abs((nxt - a) - median)
        keep_b_err = abs((b - prev) - median) + abs((nxt - b) - median)
        del beats[i if keep_a_err <= keep_b_err else i - 1]
    return np.asarray(beats)


def _fill_gaps(beats: np.ndarray, median: float) -> tuple[np.ndarray, np.ndarray]:
    """Insert evenly spaced beats into gaps that are a multiple of the beat."""
    out, interp = [beats[0]], [False]
    for a, b in zip(beats[:-1], beats[1:]):
        k = int(round((b - a) / median))
        if (b - a) > GAP_FILL_RATIO * median and k >= 2:
            for j in range(1, k):
                out.append(a + (b - a) * j / k)
                interp.append(True)
        out.append(b)
        interp.append(False)
    return np.asarray(out), np.asarray(interp)


def clean_beats(beats, downbeats) -> BeatResult:
    """Tidy beat times into a usable list and measure tempo and meter."""
    beats = np.unique(np.asarray(beats, dtype=float))
    if len(beats) < MIN_BEATS:
        raise BeatError(f"only {len(beats)} beats detected; need at least {MIN_BEATS}")

    median = float(np.median(np.diff(beats)))
    beats = _drop_extra_beats(beats, median)
    median = float(np.median(np.diff(beats)))
    beats, interpolated = _fill_gaps(beats, median)
    median = float(np.median(np.diff(beats)))

    # Snap each downbeat to its nearest beat; ignore ones far from any beat.
    db_idx = []
    for d in np.asarray(downbeats, float):
        j = int(np.argmin(np.abs(beats - d)))
        if abs(beats[j] - d) <= 0.25 * median:
            db_idx.append(j)
    db_idx = np.unique(db_idx).astype(int)
    downbeats = beats[db_idx]

    warnings: list[str] = []
    bpm = 60.0 / median

    meter = None
    if len(db_idx) >= 2:
        meter = Counter(np.diff(db_idx).tolist()).most_common(1)[0][0]
        if meter != 4:
            warnings.append(f"most bars have {meter} beats; stage 1 assumes 4/4")
    else:
        warnings.append("fewer than 2 downbeats detected; bars cannot be found")

    if not BPM_RANGE[0] <= bpm <= BPM_RANGE[1]:
        warnings.append(
            f"tempo {bpm:.1f} BPM is outside {BPM_RANGE[0]:.0f}-{BPM_RANGE[1]:.0f}; "
            "check for half or double tempo"
        )

    lo, hi = np.percentile(np.diff(beats), [5, 95])
    spread = (hi - lo) / (2 * median)
    if spread > MAX_TEMPO_SPREAD:
        warnings.append(f"tempo varies by ±{spread:.0%}; stage 1 assumes a steady tempo")

    n_interp = int(interpolated.sum())
    if n_interp:
        warnings.append(f"{n_interp} missing beat(s) were filled in")

    return BeatResult(
        beats=beats,
        downbeats=downbeats,
        interpolated=interpolated,
        bpm=bpm,
        median_ibi_s=median,
        meter=meter,
        warnings=tuple(warnings),
    )


# -------------------------------------------------------------- step runner


def track_beats(wav_path: Path | str, checkpoint: str = CHECKPOINT, snap: bool = True) -> BeatResult:
    signal, sr = sf.read(str(wav_path), dtype="float64")
    y = _mono(signal)

    raw_beats, raw_downbeats = detect_beats(signal, sr, checkpoint)
    if len(raw_beats) < MIN_BEATS:
        raise BeatError(f"only {len(raw_beats)} beats detected in {wav_path}; is there a clear beat?")

    beats = trim_silent_edges(raw_beats, y, sr)
    trimmed = len(raw_beats) - len(beats)

    # Move downbeats along with their beats while times change.
    is_down = np.isin(beats, raw_downbeats)
    snapped = 0
    if snap:
        times, env = onset_envelope(y, sr)
        beats, clear = snap_to_onsets(beats, times, env)
        snapped = int(clear.sum())

    result = clean_beats(beats, beats[is_down])
    return BeatResult(**{**result.__dict__, "snapped": snapped, "trimmed": trimmed})


def write_beats_json(result: BeatResult, wav_path: Path, dest: Path,
                     checkpoint: str = CHECKPOINT, snap: bool = True) -> Path:
    data = {
        "input_sha256": sha256_of(wav_path),
        "tracker": {
            "name": "beat_this",
            "checkpoint": checkpoint,
            "onset_snap": snap,
            "snapped_beats": result.snapped,
            "trimmed_edge_beats": result.trimmed,
        },
        "bpm": round(result.bpm, 3),
        "median_ibi_s": round(result.median_ibi_s, 5),
        "meter": result.meter,
        "beats": [round(float(t), 4) for t in result.beats],
        "downbeats": [round(float(t), 4) for t in result.downbeats],
        "interpolated_beats": [int(i) for i in np.flatnonzero(result.interpolated)],
        "warnings": list(result.warnings),
    }
    dest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return dest


def load_current(out_dir: Path | str, checkpoint: str = CHECKPOINT, snap: bool = True) -> BeatResult | None:
    """The saved beats.json as a BeatResult, if it was made from the current
    input.wav with the same settings; otherwise None."""
    out_dir = Path(out_dir)
    path, wav = out_dir / OUTPUT_NAME, out_dir / "input.wav"
    if not (path.is_file() and wav.is_file()):
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        tracker = data["tracker"]
        if (data["input_sha256"] != sha256_of(wav) or tracker["checkpoint"] != checkpoint
                or tracker["onset_snap"] != snap):
            return None
        beats = np.asarray(data["beats"], dtype=float)
        interpolated = np.zeros(len(beats), dtype=bool)
        interpolated[data["interpolated_beats"]] = True
        return BeatResult(
            beats=beats,
            downbeats=np.asarray(data["downbeats"], dtype=float),
            interpolated=interpolated,
            bpm=float(data["bpm"]),
            median_ibi_s=float(data["median_ibi_s"]),
            meter=data["meter"],
            warnings=tuple(data["warnings"]),
            snapped=int(tracker["snapped_beats"]),
            trimmed=int(tracker["trimmed_edge_beats"]),
        )
    except (KeyError, ValueError, TypeError, IndexError):
        return None


def run(out_dir: Path | str, checkpoint: str = CHECKPOINT, snap: bool = True,
        reuse: bool = False) -> tuple[BeatResult, Path]:
    """Step 2 on a run folder that already holds input.wav.

    With `reuse`, a beats.json that is still current is loaded instead of
    running the model again.
    """
    out_dir = Path(out_dir)
    wav = out_dir / "input.wav"
    if not wav.is_file():
        raise BeatError(f"{wav} not found; run step 1 (normalize) first")
    if reuse and (saved := load_current(out_dir, checkpoint, snap)) is not None:
        return saved, out_dir / OUTPUT_NAME
    result = track_beats(wav, checkpoint, snap)
    return result, write_beats_json(result, wav, out_dir / OUTPUT_NAME, checkpoint, snap)
