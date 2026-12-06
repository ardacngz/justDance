"""Step 1: normalize any song file into the reference WAV.

Every later step, and Team 2's final mux, uses the file written here, so all
timings refer to exactly the same audio.

    Input:  a song file (MP3, WAV, or anything ffmpeg can read with an audio track)
    Output: <out_dir>/input.wav  (44.1 kHz, stereo, 16-bit PCM) + an AudioInfo
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import soundfile as sf

SAMPLE_RATE = 44100
CHANNELS = 2
SUBTYPE = "PCM_16"
OUTPUT_NAME = "input.wav"

# Warn when input.wav and the original disagree on duration by more than this.
DURATION_WARN_S = 0.05


class AudioError(RuntimeError):
    """The song could not be turned into a valid input.wav."""


@dataclass(frozen=True)
class AudioInfo:
    source: Path  # the original song file
    path: Path  # the normalized input.wav
    slug: str
    sha256: str  # of input.wav
    duration_s: float
    sample_rate: int
    channels: int
    frames: int
    source_duration_s: float | None  # what ffprobe reports for the original
    warnings: tuple[str, ...] = field(default_factory=tuple)


def slugify(name: str) -> str:
    """'My Song (Remix).mp3' -> 'my-song-remix'."""
    stem = Path(name).stem
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return slug or "song"


def _require(tool: str) -> str:
    path = shutil.which(tool)
    if path is None:
        raise AudioError(f"{tool} not found. Install it with: brew install ffmpeg")
    return path


def probe_duration(path: Path) -> float | None:
    """Duration of a media file according to ffprobe, or None if it can't tell."""
    result = subprocess.run(
        [
            _require("ffprobe"),
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ffmpeg_command(source: Path, dest: Path) -> list[str]:
    return [
        _require("ffmpeg"),
        "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source),
        "-map", "0:a:0",  # first audio track only (also works for video files)
        "-vn",
        "-ar", str(SAMPLE_RATE),
        "-ac", str(CHANNELS),
        "-c:a", "pcm_s16le",
        # No metadata and no encoder tag: re-runs give a byte-identical file.
        "-map_metadata", "-1",
        "-fflags", "+bitexact",
        "-flags:a", "+bitexact",
        "-f", "wav",
        str(dest),
    ]


def normalize_audio(source: Path | str, out_dir: Path | str) -> AudioInfo:
    """Decode `source` into `<out_dir>/input.wav` and check the result.

    No loudness normalization and no silence trimming: both would change
    timing or dynamics.
    """
    source = Path(source)
    out_dir = Path(out_dir)
    if not source.is_file():
        raise AudioError(f"song file not found: {source}")

    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / OUTPUT_NAME
    tmp = out_dir / (OUTPUT_NAME + ".part")

    result = subprocess.run(_ffmpeg_command(source, tmp), capture_output=True, text=True)
    if result.returncode != 0:
        tmp.unlink(missing_ok=True)
        detail = result.stderr.strip() or f"ffmpeg exited with code {result.returncode}"
        raise AudioError(f"could not decode {source}: {detail}")
    tmp.replace(dest)  # only a complete file ever appears as input.wav

    info = sf.info(str(dest))
    if info.samplerate != SAMPLE_RATE or info.channels != CHANNELS or info.subtype != SUBTYPE:
        raise AudioError(
            f"{dest} is {info.samplerate} Hz / {info.channels} ch / {info.subtype}, "
            f"expected {SAMPLE_RATE} Hz / {CHANNELS} ch / {SUBTYPE}"
        )
    if info.frames == 0:
        raise AudioError(f"{source} contains no audio")

    duration = info.frames / info.samplerate
    source_duration = probe_duration(source)
    warnings: list[str] = []
    if source_duration is not None and abs(duration - source_duration) > DURATION_WARN_S:
        warnings.append(
            f"input.wav is {duration:.3f} s but ffprobe reports {source_duration:.3f} s "
            f"for {source.name}"
        )

    return AudioInfo(
        source=source,
        path=dest,
        slug=slugify(source.name),
        sha256=sha256_of(dest),
        duration_s=duration,
        sample_rate=info.samplerate,
        channels=info.channels,
        frames=info.frames,
        source_duration_s=source_duration,
        warnings=tuple(warnings),
    )
