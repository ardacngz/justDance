"""Versioned output data contracts."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class OutputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Action(OutputModel):
    start_beat: int
    end_beat: int
    start_time: float
    end_time: float
    feet: str
    arms: str
    torso: str
    weight_transfer: str
    accent: bool = False


class MoveInstance(OutputModel):
    move_id: str
    name: str
    mirrored: bool = False
    start_beat: int
    end_beat: int
    start_time: float
    end_time: float
    duration_beats: int
    start_pose: str
    end_pose: str
    start_support: str
    end_support: str
    start_orientation: str
    end_orientation: str
    net_displacement: dict[str, float]
    energy: str
    difficulty: int
    actions: list[Action]


class Phrase(OutputModel):
    phrase_id: int
    source_count8_index: int | None
    motif_id: str
    start_beat: int
    end_beat: int
    start_time: float
    end_time: float
    energy: str | float | None
    is_pickup: bool = False
    moves: list[MoveInstance]


class Choreography(OutputModel):
    schema_version: str = "1.0"
    song: dict[str, Any]
    generation: dict[str, Any]
    source_provenance: dict[str, Any]
    leading_hold: dict[str, float] | None = None
    trailing_hold: dict[str, float] | None = None
    partial: bool = False
    phrases: list[Phrase]
    warnings: list[str] = Field(default_factory=list)
    validation: dict[str, Any] = Field(default_factory=dict)
