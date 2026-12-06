"""Single entry point: python -m justdance song.mp3

Runs the four stages in order. Each stage is a stub until its owner fills it in.
"""

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Turn a song into a Just Dance-style video.")
    parser.add_argument("song", type=Path, help="path to the song (mp3 or wav)")
    parser.add_argument("--out", type=Path, default=Path("output"), help="output folder")
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)

    # 1. analysis/   (Arda)  song -> analysis.json + phrase audio slices
    # 2. manifest/   (İrem)  song + analysis.json + moves/moves.json -> manifest.json
    # 3. video/      (Tuna)  manifest.json + phrase slices -> clips/
    # 4. assembly/   (Ahmet) clips/ + song -> just_dance.mp4
    raise NotImplementedError("Pipeline stages are not connected yet. See docs/PLAN.md.")


if __name__ == "__main__":
    main()
