"""python -m justdance.assembly runs/<song-id>/renders/<render-id>"""

import argparse
from pathlib import Path

from .stage import run_assembly_stage


def main() -> None:
    parser = argparse.ArgumentParser(description="Add the song to raw_video.mp4 -> just_dance.mp4")
    parser.add_argument("render_dir", type=Path, help="runs/<song-id>/renders/<render-id>")
    run_assembly_stage(parser.parse_args().render_dir)


if __name__ == "__main__":
    main()
