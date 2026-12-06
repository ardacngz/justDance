"""Configurable, non-instrument-specific feature-to-preference mapping."""
import json
from pathlib import Path


def load_mapping(path: str | Path) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    required = {"default_energy", "max_difficulty", "weights", "energy_to_move_energy", "bpm_fallback_policy"}
    missing = required - config.keys()
    if missing:
        raise ValueError(f"Mapping rules missing: {', '.join(sorted(missing))}")
    return config


def classify_energy(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.lower()
        return value if value in {"low", "medium", "high"} else None
    return "low" if value < 0.34 else "medium" if value < 0.67 else "high"
