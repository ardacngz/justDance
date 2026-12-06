"""Configurable, non-instrument-specific feature-to-preference mapping."""
import json
from pathlib import Path


def load_mapping(path: str | Path) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    required = {"default_posture", "difficulty_levels", "difficulty_derivation", "weights", "transition_policy", "spatial_policy"}
    missing = required - config.keys()
    if missing:
        raise ValueError(f"Mapping rules missing: {', '.join(sorted(missing))}")
    if config["default_posture"] not in {"standing", "seated"}:
        raise ValueError("default_posture must be standing or seated")
    return config


def classify_energy(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.lower()
        return value if value in {"low", "medium", "high"} else None
    return "low" if value < 0.34 else "medium" if value < 0.67 else "high"
