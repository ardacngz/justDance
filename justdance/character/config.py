"""Load config/character.toml. Every setting has a default, so a missing file still works."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = REPO_ROOT / "config" / "character.toml"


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
    max_rounds: int = 3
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


class LimitsConfig(BaseModel):
    # seconds allowed for designing a coach; past it the default coach is used (0 = no limit)
    design_time_limit_s: float = 90.0
    # used instead when recent designs average more than 75% of the limit above
    design_time_limit_long_s: float = 120.0
    # coach.png + character.json used when the limit runs out (relative to the repo root)
    default_coach_dir: str = "assets/default_coach"

    @property
    def default_dir(self) -> Path:
        p = Path(self.default_coach_dir)
        return p if p.is_absolute() else REPO_ROOT / p


class CharacterConfig(BaseModel):
    listen: ListenConfig = ListenConfig()
    image: ImageConfig = ImageConfig()
    framing: FramingConfig = FramingConfig()
    checks: ChecksConfig = ChecksConfig()
    limits: LimitsConfig = LimitsConfig()


def load_config(path: Path | None = None) -> CharacterConfig:
    path = path or DEFAULT_PATH
    if not path.exists():
        return CharacterConfig()
    with open(path, "rb") as f:
        return CharacterConfig.model_validate(tomllib.load(f))
