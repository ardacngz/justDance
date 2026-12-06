"""Command line for the analysis stage.

    python -m analysis normalize songs/my-song.mp3            # step 1 -> output/my-song/input.wav
    python -m analysis beats songs/my-song.mp3                # steps 1-2 -> output/my-song/beats.json
    python -m analysis normalize songs/my-song.mp3 --out DIR  # any command: write to DIR/ instead
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from analysis.audio import AudioError, normalize_audio, slugify

DEFAULT_OUT_ROOT = Path("output")


def _out_dir(args: argparse.Namespace) -> Path:
    return args.out or DEFAULT_OUT_ROOT / slugify(args.song.name)


def _step1(args: argparse.Namespace):
    info = normalize_audio(args.song, _out_dir(args))
    print(f"{info.path}")
    print(f"  duration     {info.duration_s:.3f} s ({info.frames} frames)")
    print(f"  format       {info.sample_rate} Hz, {info.channels} ch, 16-bit PCM")
    print(f"  sha256       {info.sha256}")
    for w in info.warnings:
        print(f"warning: {w}", file=sys.stderr)
    return info


def _normalize(args: argparse.Namespace) -> int:
    try:
        _step1(args)
    except AudioError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def _beats(args: argparse.Namespace) -> int:
    from analysis import beats as step2
    from analysis.debug import write_click_track

    try:
        info = _step1(args)
        result, path = step2.run(info.path.parent, checkpoint=args.checkpoint, snap=not args.no_snap)
    except (AudioError, step2.BeatError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    clicks = write_click_track(info.path, result.beats, result.downbeats, info.path.parent / "debug_clicks.wav")
    first_down = f"{result.downbeats[0]:.3f} s" if len(result.downbeats) else "none"
    print(f"{path}")
    print(f"  tempo        {result.bpm:.2f} BPM (median beat gap {result.median_ibi_s * 1000:.1f} ms)")
    print(f"  beats        {len(result.beats)} ({int(result.interpolated.sum())} filled in, "
          f"{result.snapped} snapped to onsets, {result.trimmed} silent edge beats dropped)")
    print(f"  downbeats    {len(result.downbeats)}, meter {result.meter}")
    print(f"  first beat   {result.beats[0]:.3f} s, first downbeat {first_down}")
    print(f"{clicks}  <- listen to check")
    for w in result.warnings:
        print(f"warning: {w}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m analysis", description="Team 1 audio analysis.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("normalize", help="step 1: song -> input.wav (44.1 kHz stereo 16-bit)")
    p.add_argument("song", type=Path, help="path to the song (mp3, wav, ...)")
    p.add_argument("--out", type=Path, help="output folder (default: output/<song-slug>/)")
    p.set_defaults(func=_normalize)

    p = sub.add_parser("beats", help="steps 1-2: song -> beats.json + debug_clicks.wav")
    p.add_argument("song", type=Path, help="path to the song (mp3, wav, ...)")
    p.add_argument("--out", type=Path, help="output folder (default: output/<song-slug>/)")
    p.add_argument("--checkpoint", default="final0", help="Beat This! checkpoint (default: final0)")
    p.add_argument("--no-snap", action="store_true", help="keep the model's beat times (no onset snapping)")
    p.set_defaults(func=_beats)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
