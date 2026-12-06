"""Versioned structured choreography and LLM proposal schemas."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class OutputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Action(OutputModel):
    start_beat: int = Field(ge=0)
    end_beat: int = Field(gt=0)
    start_time: float = Field(ge=0)
    end_time: float = Field(gt=0)
    description: str
    body_parts: list[str] = Field(default_factory=list)


class HoldInterval(OutputModel):
    start_beat: int = Field(ge=0)
    end_beat: int = Field(gt=0)
    start_time: float = Field(ge=0)
    end_time: float = Field(gt=0)
    pose: str
    reason: str


class MoveInstance(OutputModel):
    move_id: int
    name: str
    definition: str
    category: str
    side: str | None = None
    body_parts: list[str]
    mirrored: bool = False
    start_beat: int
    end_beat: int
    start_time: float
    end_time: float
    duration_beats: int
    start_pose: str
    end_pose: str
    posture: str
    impact: str
    quality: str
    difficulty_level: int
    refinement_rationale: str | None = Field(default=None, max_length=160)
    actions: list[Action]


class Phrase(OutputModel):
    phrase_id: int
    source_count8_index: int | None
    motif_id: str
    start_beat: int
    end_beat: int
    start_time: float
    end_time: float
    energy: str | float | None = None
    is_pickup: bool = False
    moves: list[MoveInstance]
    holds: list[HoldInterval] = Field(default_factory=list)


class LibrarySuggestion(OutputModel):
    move_id: int
    issue: str = Field(max_length=160)
    suggestion: str = Field(max_length=240)


class Choreography(OutputModel):
    schema_version: str = "1.1"
    song: dict[str, Any]
    generation: dict[str, Any]
    source_provenance: dict[str, Any]
    leading_hold: dict[str, float] | None = None
    trailing_hold: dict[str, float] | None = None
    partial: bool = False
    phrases: list[Phrase]
    library_suggestions: list[LibrarySuggestion] = Field(default_factory=list)
    overall_rationale: str | None = Field(default=None, max_length=500)
    warnings: list[str] = Field(default_factory=list)
    validation: dict[str, Any] = Field(default_factory=dict)


class RefinedMove(OutputModel):
    move_id: int
    start_beat: int = Field(ge=0)
    end_beat: int = Field(gt=0)
    rationale: str = Field(max_length=160)


class RefinedPhrase(OutputModel):
    phrase_id: int = Field(ge=0)
    moves: list[RefinedMove]


class RefinementResponse(OutputModel):
    phrases: list[RefinedPhrase]
    library_suggestions: list[LibrarySuggestion] = Field(default_factory=list)
    overall_rationale: str = Field(max_length=500)
