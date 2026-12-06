"""python -m justdance.video runs/<song-id>/renders/<render-id>   (one paid fal call)"""

import argparse
from pathlib import Path

from .stage import run_video_stage


def main() -> None:
    parser = argparse.ArgumentParser(description="Make raw_video.mp4 for one render on fal")
    parser.add_argument("render_dir", type=Path, help="runs/<song-id>/renders/<render-id>")
    args = parser.parse_args()
    print(f"Wrote {run_video_stage(args.render_dir.parents[1], args.render_dir)}")


if __name__ == "__main__":
    main()
