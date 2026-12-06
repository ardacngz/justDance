"""Load config/character.toml. Every setting has a default, so a missing file still works."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "character.toml"


class ListenConfig(BaseModel):
    endpoint: str = "openrouter/router/audio"
    model: str = "google/gemini-3.8-flash"
    temperature: float = 0.9
    max_tokens: int = 8000
    # newer Gemini models refuse requests with reasoning off
    reasoning: bool = True
    # seconds of the song the model hears (the loudest 8-count-aligned stretch); 0 = whole song
    excerpt_seconds: float = 30.0


class ImageConfig(BaseModel):
    endpoint: str = "fal-ai/flux/schnell"
    image_size: str = "landscape_16_9"
    output_format: str = "png"
    num_candidates: int = 1
    max_rounds: int = 4
    # optional model settings; only sent when set (None = the model's default)
    num_inference_steps: int | None = None
    acceleration: str | None = None


class FramingConfig(BaseModel):
    pose: str = "neutral_stand"


class ChecksConfig(BaseModel):
    pose_model_path: str = "models/pose_landmarker_lite.task"
    pose_model_url: str = (
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
        "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"
    )
    min_visibility: float = 0.5
    max_background_edges: float = 0.06


class SymmetryConfig(BaseModel):
    # a vision LLM checks each image that passed the pose checks for one-sided details
    enabled: bool = True
    endpoint: str = "openrouter/router/vision"
    model: str = "google/gemini-3.8-flash"
    max_tokens: int = 4000
    reasoning: bool = True


class CoachConfig(BaseModel):
    # "default": copy the fixed coach in assets/coach/ (no fal calls).
    # "design": listen to each song and design a new coach for it.
    mode: Literal["default", "design"] = "default"
    # who the designed coach is, e.g. "a woman in her 30s with medium brown skin and an athletic build".
    # Empty: a different person is drawn at random for every design (person.py).
    person: str = ""


class CharacterConfig(BaseModel):
    coach: CoachConfig = CoachConfig()
    listen: ListenConfig = ListenConfig()
    image: ImageConfig = ImageConfig()
    framing: FramingConfig = FramingConfig()
    checks: ChecksConfig = ChecksConfig()
    symmetry: SymmetryConfig = SymmetryConfig()


def load_config(path: Path | None = None) -> CharacterConfig:
    path = path or DEFAULT_PATH
    if not path.exists():
        return CharacterConfig()
    with open(path, "rb") as f:
        return CharacterConfig.model_validate(tomllib.load(f))
