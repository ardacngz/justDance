"""python -m justdance.character <song file or run folder> [--reroll]

Examples:
    python -m justdance.character songs/my-song.mp3                # uses runs/my-song-<hash>/
    python -m justdance.character runs/my-song-<hash> --reroll     # force a new coach
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from justdance.runs import RUNS_ROOT, song_dir


def resolve_run_dir(target: Path, runs_root: Path) -> Path:
    """A song folder is used as is; a song file maps to runs/<song-id>/, as in the analysis stage."""
    if target.is_dir():
        return target
    return song_dir(target, runs_root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m justdance.character", description="Create the coach for one song.")
    parser.add_argument("target", type=Path, help="song file, or its runs/<song-id> folder")
    parser.add_argument("--runs-root", type=Path, default=RUNS_ROOT, help="where song folders live (default: runs)")
    parser.add_argument("--config", type=Path, default=None, help="config file (default: config/character.toml)")
    parser.add_argument("--reroll", action="store_true", help="make a new coach even if one exists")
    parser.add_argument("--design", action="store_true",
                        help="design a new coach for this song with fal, even if the config says mode = \"default\"")
    args = parser.parse_args(argv)

    # Keep --help and missing-input checks usable before optional image/pose
    # dependencies have been installed.
    try:
        from .checks import MediapipePoseDetector
        from .config import load_config
        from .fal import FalError, FalHttpClient
        from .spec import SpecError
        from .stage import ANALYSIS_FILE, AUDIO_FILE, run_character_stage
    except ImportError as e:
        print(f"Error: character dependencies are not installed ({e}). Run `python -m pip install -r requirements.txt`.", file=sys.stderr)
        return 1

    run_dir = resolve_run_dir(args.target, args.runs_root)
    missing = [p for p in (run_dir / ANALYSIS_FILE, run_dir / AUDIO_FILE) if not p.exists()]
    if missing:
        print(f"Error: {', '.join(map(str, missing))} missing. Run the analysis stage first.", file=sys.stderr)
        return 1

    config = load_config(args.config)
    designing = args.design or config.coach.mode == "design"
    try:
        run_character_stage(
            run_dir,
            client=FalHttpClient() if designing else None,
            detector=MediapipePoseDetector(config.checks) if designing else None,
            config=config,
            reroll=args.reroll,
            design=designing,
        )
    except (FileNotFoundError, FalError, SpecError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
