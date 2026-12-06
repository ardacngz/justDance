"""Load and validate timestamped choreography JSON."""
import json
from pathlib import Path
from typing import Any


def validate_choreography(data: dict[str, Any]) -> dict[str, Any]:
    for key in ("duration", "character", "scene", "choreography"):
        if key not in data:
            raise ValueError(f"Missing required field: {key}")
    duration = data["duration"]
    if not isinstance(duration, (int, float)) or duration <= 0:
        raise ValueError("duration must be a positive number")
    for obj, fields, label in ((data["character"], ("style", "outfit"), "character"), (data["scene"], ("background", "camera", "dancer_count"), "scene")):
        if not isinstance(obj, dict) or any(not obj.get(f) for f in fields):
            raise ValueError(f"{label} must include {', '.join(fields)}")
    if not isinstance(data["scene"]["dancer_count"], int) or data["scene"]["dancer_count"] < 1:
        raise ValueError("scene.dancer_count must be a positive integer")
    moves = data["choreography"]
    if not isinstance(moves, list) or not moves:
        raise ValueError("choreography must be a non-empty list")
    ordered = sorted(moves, key=lambda m: m.get("start", -1))
    previous_end = 0
    for i, move in enumerate(ordered):
        if any(k not in move for k in ("start", "end", "movement")) or not str(move.get("movement", "")).strip():
            raise ValueError(f"choreography item {i} requires start, end, and movement")
        start, end = move["start"], move["end"]
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or start < 0 or end <= start or end > duration:
            raise ValueError(f"Invalid timestamp range in choreography item {i}")
        if start < previous_end:
            raise ValueError("Choreography movements must not overlap")
        previous_end = end
    return data


def load_choreography(path: str | Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return validate_choreography(json.load(f))
