"""Validate a manifest against the move dictionary.

Usage:
    python -m manifest.validate examples/manifest.json moves/moves.json

Checks:
  1. every move exists in the dictionary
  2. each move's duration matches its beat count at the song's BPM
  3. moves are back to back (no gaps or overlaps)
  4. each move's end pose matches the next move's start pose
"""

import json
import sys

TOLERANCE_S = 0.05  # allowed timing error per move, in seconds


def validate(manifest: dict, dictionary: dict) -> list[str]:
    errors = []
    moves_by_id = {m["id"]: m for m in dictionary["moves"]}
    beat = 60.0 / manifest["bpm"]
    entries = manifest["moves"]

    for i, entry in enumerate(entries):
        label = f"move {i + 1} ({entry['move']})"
        move = moves_by_id.get(entry["move"])
        if move is None:
            errors.append(f"{label}: not in the dictionary")
            continue

        expected = move["beats"] * beat
        actual = entry["end"] - entry["start"]
        if abs(actual - expected) > TOLERANCE_S:
            errors.append(
                f"{label}: lasts {actual:.3f}s, expected {expected:.3f}s "
                f"({move['beats']} beats at {manifest['bpm']} BPM)"
            )

        if i + 1 < len(entries):
            nxt = entries[i + 1]
            if abs(nxt["start"] - entry["end"]) > TOLERANCE_S:
                errors.append(f"{label}: ends at {entry['end']}s but the next move starts at {nxt['start']}s")
            nxt_move = moves_by_id.get(nxt["move"])
            if nxt_move and move["end_pose"] != nxt_move["start_pose"]:
                errors.append(
                    f"{label}: ends in '{move['end_pose']}' but {nxt['move']} "
                    f"starts from '{nxt_move['start_pose']}'"
                )

    return errors


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    with open(sys.argv[1], encoding="utf-8") as f:
        manifest = json.load(f)
    with open(sys.argv[2], encoding="utf-8") as f:
        dictionary = json.load(f)

    errors = validate(manifest, dictionary)
    if errors:
        print(f"{len(errors)} problem(s):")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(f"OK: {len(manifest['moves'])} moves, all valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
