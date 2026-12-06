"""Command line for the analysis stage.

    python -m analysis normalize songs/my-song.mp3            # -> output/my-song/input.wav
    python -m analysis normalize songs/my-song.mp3 --out DIR  # -> DIR/input.wav
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from analysis.audio import AudioError, normalize_audio, slugify

DEFAULT_OUT_ROOT = Path("output")


def _normalize(args: argparse.Namespace) -> int:
    out_dir = args.out or DEFAULT_OUT_ROOT / slugify(args.song.name)
    try:
        info = normalize_audio(args.song, out_dir)
    except AudioError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"{info.path}")
    print(f"  duration     {info.duration_s:.3f} s ({info.frames} frames)")
    print(f"  format       {info.sample_rate} Hz, {info.channels} ch, 16-bit PCM")
    print(f"  sha256       {info.sha256}")
    for w in info.warnings:
        print(f"warning: {w}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m analysis", description="Team 1 audio analysis.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("normalize", help="step 1: song -> input.wav (44.1 kHz stereo 16-bit)")
    p.add_argument("song", type=Path, help="path to the song (mp3, wav, ...)")
    p.add_argument("--out", type=Path, help="output folder (default: output/<song-slug>/)")
    p.set_defaults(func=_normalize)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
