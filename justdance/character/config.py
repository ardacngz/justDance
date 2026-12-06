"""Load config/character.toml. Every setting has a default, so a missing file still works."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "character.toml"


class ListenConfig(BaseModel):
    endpoint: str = "openrouter/router/audio"
    model: str = "google/gemini-3.8-flash"
    temperature: float = 0.9
    max_tokens: int = 8000
    # newer Gemini models refuse requests with reasoning off
    reasoning: bool = True


class ImageConfig(BaseModel):
    endpoint: str = "fal-ai/flux/dev"
    image_size: str = "landscape_16_9"
    output_format: str = "png"
    num_candidates: int = 3
    max_rounds: int = 2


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


class CharacterConfig(BaseModel):
    listen: ListenConfig = ListenConfig()
    image: ImageConfig = ImageConfig()
    framing: FramingConfig = FramingConfig()
    checks: ChecksConfig = ChecksConfig()


def load_config(path: Path | None = None) -> CharacterConfig:
    path = path or DEFAULT_PATH
    if not path.exists():
        return CharacterConfig()
    with open(path, "rb") as f:
        return CharacterConfig.model_validate(tomllib.load(f))
