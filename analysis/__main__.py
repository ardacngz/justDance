"""Command line for the analysis stage.

    python -m analysis analyze songs/my-song.mp3              # steps 1-5 + extras -> output/my-song/analysis.json
    python -m analysis analyze songs/my-song.mp3 --stems-dir DIR   # + instrument levels from stems on disk
    python -m analysis analyze songs/my-song.mp3 --stems --dry-run # show the fal cost, send nothing
    python -m analysis analyze songs/my-song.mp3 --stems      # PAID: stems via fal-ai/demucs (cached)
    python -m analysis normalize songs/my-song.mp3            # step 1 only -> input.wav
    python -m analysis beats songs/my-song.mp3                # steps 1-2 -> beats.json
    python -m analysis grid songs/my-song.mp3                 # steps 1-3 -> grid.json
    python -m analysis schema                                 # print the analysis.json JSON Schema
    python -m analysis analyze songs/my-song.mp3 --out DIR    # write to DIR/ instead of output/<slug>/
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from analysis.audio import AudioError, normalize_audio, slugify

DEFAULT_OUT_ROOT = Path("output")
SCHEMA_FILE = Path(__file__).parent / "analysis.schema.json"


def _out_dir(args: argparse.Namespace) -> Path:
    return args.out or DEFAULT_OUT_ROOT / slugify(args.song.name)


def _warn(warnings) -> None:
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)


def _step1(args: argparse.Namespace, quiet: bool = False):
    info = normalize_audio(args.song, _out_dir(args))
    if not quiet:
        print(f"{info.path}")
        print(f"  duration     {info.duration_s:.3f} s ({info.frames} frames)")
        print(f"  format       {info.sample_rate} Hz, {info.channels} ch, 16-bit PCM")
        print(f"  sha256       {info.sha256}")
        _warn(info.warnings)
    return info


def _steps_1_to_3(args: argparse.Namespace):
    """Run steps 1-3 and write the click track. Raises the steps' errors."""
    from analysis import beats as step2
    from analysis import grid as step3
    from analysis.debug import write_click_track

    info = _step1(args, quiet=True)
    result, _ = step2.run(info.path.parent, checkpoint=args.checkpoint,
                          snap=not args.no_snap, reuse=not args.force)
    grid, grid_path = step3.run(info.path.parent, result, info.duration_s, info.sha256)
    starts = [grid.beats[c.start_beat].time for c in grid.counts8 if not c.is_pickup]
    clicks = write_click_track(info.path, result.beats, result.downbeats,
                               info.path.parent / "debug_clicks.wav", count8_starts=starts)
    return info, result, grid, grid_path, clicks


def _print_grid_summary(info, result, grid) -> None:
    from analysis.grid import COUNT_BEATS

    full = sum(1 for c in grid.counts8 if c.n_beats == COUNT_BEATS)
    short = [c for c in grid.counts8 if c.n_beats != COUNT_BEATS and not c.is_pickup]
    pickup = grid.counts8[0].n_beats if grid.counts8[0].is_pickup else 0
    print(f"  duration     {info.duration_s:.3f} s")
    print(f"  tempo        {result.bpm:.2f} BPM, {len(grid.beats)} beats")
    print(f"  bars         {len(grid.bars)}")
    print(f"  8-counts     {full} full"
          + (f", {len(short)} short ({', '.join(str(c.n_beats) for c in short)} beats)" if short else "")
          + (f", pickup of {pickup} beat(s)" if pickup else ""))
    print(f"  grid         {grid.grid_start_time:.3f} s to {grid.grid_end_time:.3f} s")


def _errors() -> tuple[type[Exception], ...]:
    from analysis.beats import BeatError
    from analysis.grid import GridError

    return (AudioError, BeatError, GridError, ValueError)


# ---------------------------------------------------------------- commands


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
        result, path = step2.run(info.path.parent, checkpoint=args.checkpoint,
                                 snap=not args.no_snap, reuse=not args.force)
    except _errors() as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    clicks = write_click_track(info.path, result.beats, result.downbeats, info.path.parent / "debug_clicks.wav")
    first_down = f"{result.downbeats[0]:.3f} s" if len(result.downbeats) else "none"
    print(f"{path}")
    print(f"  tempo        {result.bpm:.2f} BPM (median beat gap {result.median_ibi_s * 1000:.1f} ms)")
    print(f"  beats        {len(result.beats)} ({int(result.interpolated.sum())} filled in, "
          f"{result.snapped} snapped exactly to onsets, {result.trimmed} silent edge beats dropped)")
    print(f"  downbeats    {len(result.downbeats)}, meter {result.meter}")
    print(f"  first beat   {result.beats[0]:.3f} s, first downbeat {first_down}")
    print(f"{clicks}  <- listen to check")
    _warn(result.warnings)
    return 0


def _grid(args: argparse.Namespace) -> int:
    try:
        info, result, grid, path, clicks = _steps_1_to_3(args)
    except _errors() as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"{path}")
    _print_grid_summary(info, result, grid)
    print(f"{clicks}  <- listen to check (extra-high click = start of an 8-count)")
    _warn((*info.warnings, *result.warnings, *grid.warnings))
    return 0


def _analyze(args: argparse.Namespace) -> int:
    from analysis import build as step4
    from analysis import energy as extra1
    from analysis import instruments as extra5
    from analysis import pauses as extra4
    from analysis import stems as stems_mod
    from analysis.debug import write_analysis_plot
    from analysis.fal import FalError

    try:
        info, result, grid, _, clicks = _steps_1_to_3(args)
        out_dir = info.path.parent

        # Extra 5 stems: a local folder, the paid fal call (only with --stems), or an earlier cached result.
        if args.stems_dir:
            stems = stems_mod.from_dir(args.stems_dir, out_dir)
        elif args.stems:
            cost = stems_mod.estimate_cost(info.duration_s)
            if args.dry_run and stems_mod.load_cached(out_dir) is None:
                print(f"dry run: {stems_mod.ENDPOINT} would cost about ${cost:.2f} for this song; nothing sent")
            stems = stems_mod.separate(out_dir, dry_run=args.dry_run)
        else:
            stems = stems_mod.load_cached(out_dir)

        energy = extra1.run(info.path, grid)
        levels = extra5.run(stems, grid) if stems else None
        pauses = extra4.run(energy, grid, drum_levels=levels.get("drums") if levels else None)
        analysis, path = step4.run(out_dir, info, result, grid, checkpoint=args.checkpoint,
                                   snap=not args.no_snap, energy=energy, pauses=pauses,
                                   instruments=levels, stems_source=stems.source if stems else None)
    except (*_errors(), stems_mod.StemsError, FalError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    plot = write_analysis_plot(info.path, analysis, info.path.parent / "analysis_debug.png")
    print(f"{path}  (schema {analysis.schema_version}, validated)")
    _print_grid_summary(info, result, grid)
    quiet = int(np.argmin(energy.counts8))
    loud = int(np.argmax(energy.counts8))
    print(f"  loudness     0 = {energy.db_at_0:.1f} dBFS, 1 = {energy.db_at_1:.1f} dBFS; "
          f"quietest 8-count #{quiet} ({energy.counts8[quiet]:.2f}), loudest #{loud} ({energy.counts8[loud]:.2f})")
    if pauses:
        listed = ", ".join(f"{p.start_time:.2f}-{p.end_time:.2f} s ({p.n_beats} beats)" for p in pauses[:6])
        print(f"  pauses       {len(pauses)}: {listed}" + (", ..." if len(pauses) > 6 else ""))
    else:
        print("  pauses       none (no silence of a beat or more inside the grid)")
    if levels:
        active = ", ".join(f"{k} {np.mean(v > 0):.0%}" for k, v in levels.items())
        how = "cached" if stems.cached else stems.source
        print(f"  instruments  share of beats each stem plays ({how}): {active}")
    else:
        print("  instruments  not analysed (add --stems-dir DIR, or --stems for the paid fal call)")
    print(f"{clicks}  <- listen to check (extra-high click = start of an 8-count)")
    print(f"{plot}  <- look to check")
    _warn((*analysis.warnings, *(stems.warnings if stems else ())))
    return 0


def _schema(args: argparse.Namespace) -> int:
    from analysis.build import json_schema

    text = json.dumps(json_schema(), indent=2) + "\n"
    if args.write:
        SCHEMA_FILE.write_text(text, encoding="utf-8")
        print(SCHEMA_FILE)
    else:
        sys.stdout.write(text)
    return 0


# ---------------------------------------------------------------- parser


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m analysis", description="Team 1 audio analysis.")
    sub = parser.add_subparsers(dest="command", required=True)

    def song_command(name: str, help: str, func, tracking: bool = True) -> None:
        p = sub.add_parser(name, help=help)
        p.add_argument("song", type=Path, help="path to the song (mp3, wav, ...)")
        p.add_argument("--out", type=Path, help="output folder (default: output/<song-slug>/)")
        if tracking:
            p.add_argument("--checkpoint", default="final0", help="Beat This! checkpoint (default: final0)")
            p.add_argument("--no-snap", action="store_true", help="no onset-based timing correction")
            p.add_argument("--force", action="store_true", help="re-run beat tracking even if beats.json is current")
        p.set_defaults(func=func)

    song_command("analyze", "steps 1-5 + extras: song -> analysis.json (the handoff to Team 2)", _analyze)
    p = sub.choices["analyze"]
    stems_opt = p.add_mutually_exclusive_group()
    stems_opt.add_argument("--stems", action="store_true",
                           help="separate stems with fal-ai/demucs (PAID, about $0.0007/s; needs FAL_KEY; cached)")
    stems_opt.add_argument("--stems-dir", type=Path, help="use stem WAVs already on disk (<stem>.wav)")
    p.add_argument("--dry-run", action="store_true", help="with --stems: log the cost estimate, send nothing")
    song_command("normalize", "step 1: song -> input.wav (44.1 kHz stereo 16-bit)", _normalize, tracking=False)
    song_command("beats", "steps 1-2: song -> beats.json + debug_clicks.wav", _beats)
    song_command("grid", "steps 1-3: song -> grid.json (bars, 8-counts) + debug_clicks.wav", _grid)

    p = sub.add_parser("schema", help="print the JSON Schema of analysis.json")
    p.add_argument("--write", action="store_true", help=f"write it to {SCHEMA_FILE.name} instead")
    p.set_defaults(func=_schema)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
