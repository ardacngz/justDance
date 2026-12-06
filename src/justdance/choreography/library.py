"""Versioned JSON movement library with strict semantic validation."""
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

_ENERGIES = {"low", "medium", "high"}
_SUPPORTS = {"left", "right", "both", "none", "alternating"}

class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offset_beats: int = Field(ge=0)
    duration_beats: int = Field(gt=0)
    feet: str
    arms: str
    torso: str
    weight_transfer: str
    accent: bool = False


class Move(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    duration_beats: int = Field(gt=0)
    category: str
    energy: str
    difficulty: int = Field(ge=1, le=3)
    supported_bpm: dict[str, float]
    mirrorable: bool
    mirror_id: str | None
    repeatable: bool
    start_pose: str
    end_pose: str
    start_support: str
    end_support: str
    start_orientation: str
    end_orientation: str
    net_displacement: dict[str, float]
    compatible_with: list[str]
    steps: list[Step]

    @model_validator(mode="after")
    def check_steps(self):
        if self.energy not in _ENERGIES:
            raise ValueError(f"{self.id}: energy must be low, medium, or high")
        if set(self.supported_bpm) != {"min", "max"} or self.supported_bpm["min"] <= 0 or self.supported_bpm["max"] < self.supported_bpm["min"]:
            raise ValueError(f"{self.id}: invalid supported BPM range")
        if self.start_support not in _SUPPORTS or self.end_support not in _SUPPORTS:
            raise ValueError(f"{self.id}: invalid support-foot state")
        if set(self.net_displacement) != {"x_steps", "y_steps"}:
            raise ValueError(f"{self.id}: net_displacement requires x_steps and y_steps")
        cursor = 0
        for step in self.steps:
            if step.weight_transfer not in _SUPPORTS:
                raise ValueError(f"{self.id}: invalid action weight_transfer {step.weight_transfer}")
            if step.offset_beats != cursor:
                raise ValueError(f"{self.id}: actions have gap/overlap at beat {cursor}")
            cursor += step.duration_beats
        if cursor != self.duration_beats:
            raise ValueError(f"{self.id}: actions cover {cursor}, expected {self.duration_beats} beats")
        if self.mirrorable != (self.mirror_id is not None):
            raise ValueError(f"{self.id}: mirrorable and mirror_id must agree")
        return self


class MoveLibrary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str
    description: str
    moves: list[Move]

    @model_validator(mode="after")
    def unique_and_reciprocal(self):
        ids = [m.id for m in self.moves]
        if len(ids) != len(set(ids)):
            raise ValueError("move IDs must be unique")
        by_id = {m.id: m for m in self.moves}
        for move in self.moves:
            if move.mirror_id and (move.mirror_id not in by_id or by_id[move.mirror_id].mirror_id != move.id):
                raise ValueError(f"{move.id}: mirror pair must exist and be reciprocal")
        return self


def load_library(path: str | Path) -> MoveLibrary:
    return MoveLibrary.model_validate_json(Path(path).read_text(encoding="utf-8"))


def mirror_move(move: Move, library: MoveLibrary) -> Move:
    if not move.mirrorable or not move.mirror_id:
        raise ValueError(f"Move {move.id} has no defined mirrored version")
    return next(item for item in library.moves if item.id == move.mirror_id)
