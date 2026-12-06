"""Analysis JSON and source WAV validation."""
import hashlib
import json
import wave
from pathlib import Path

from pydantic import ValidationError

from justdance.schemas.analysis import Analysis

# Team 1 serializes analysis timestamps and duration to milliseconds. Its
# shared validator accepts a 1.1 ms tolerance, so comparing the rounded value
# to exact PCM frame duration at one-sample precision rejects valid outputs.
ANALYSIS_TIME_ROUNDING_TOLERANCE_S = 0.0011


def load_analysis(path: str | Path) -> Analysis:
    try:
        return Analysis.model_validate_json(Path(path).read_text(encoding="utf-8"))
    except (ValidationError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid Team 1 analysis JSON: {exc}") from exc


def validate_audio(analysis: Analysis, audio_path: str | Path) -> dict:
    path = Path(audio_path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    actual_hash = digest.hexdigest()
    if actual_hash.lower() != analysis.song.sha256.lower():
        raise ValueError(f"WAV SHA256 mismatch: analysis={analysis.song.sha256}, file={actual_hash}")
    try:
        with wave.open(str(path), "rb") as wav:
            channels, width, sample_rate, frames = wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()
    except (wave.Error, EOFError) as exc:
        raise ValueError(f"Cannot read WAV metadata: {exc}") from exc
    duration = frames / sample_rate
    if channels != 2 or width != 2:
        raise ValueError("input WAV must be stereo 16-bit PCM")
    if sample_rate != analysis.song.sample_rate:
        raise ValueError(f"WAV sample rate mismatch: analysis={analysis.song.sample_rate}, file={sample_rate}")
    if abs(duration - analysis.song.duration_s) > ANALYSIS_TIME_ROUNDING_TOLERANCE_S:
        raise ValueError(f"WAV duration mismatch: analysis={analysis.song.duration_s:.6f}s, file={duration:.6f}s")
    return {"sha256": actual_hash, "duration_s": duration, "sample_rate": sample_rate, "channels": channels, "sample_width_bytes": width}
