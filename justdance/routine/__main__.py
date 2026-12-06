"""python -m justdance.routine runs/<song-id>/renders/<render-id> [--no-refine]"""

import argparse
from pathlib import Path

from .stage import run_routine_stage


def main() -> None:
    parser = argparse.ArgumentParser(description="Write routine.json for one render (trim) of a song")
    parser.add_argument("render_dir", type=Path, help="runs/<song-id>/renders/<render-id>")
    parser.add_argument("--no-refine", action="store_true", help="rule-based plan only, no Gemini call")
    args = parser.parse_args()
    routine = run_routine_stage(args.render_dir.parents[1], args.render_dir, refine=not args.no_refine)
    moves = [m["move_id"] for p in routine["phrases"] for m in p["moves"]]
    print(f"Wrote {args.render_dir / 'routine.json'}: {len(moves)} moves {moves}")


if __name__ == "__main__":
    main()
