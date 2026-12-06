"""Adapter for the team's canonical root ``moves.json`` file.

This module validates and reads the shared schema as-is. It deliberately does
not manufacture beat actions, energy labels, foot support, or displacement data
that the canonical library does not provide.
"""
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MoveGeneration(BaseModel):
    model_config = ConfigDict(extra="allow")
    mode: Literal["generate", "generate_and_flip", "flip"]
    flip_of: int | None = None


class Move(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: int = Field(gt=0)
    name: str = Field(min_length=1)
    category: str
    side: Literal["left", "right"] | None = None
    definition: str = Field(min_length=1)
    body_parts: list[str]
    seated_ok: Literal["yes", "no", "partial"]
    fine_finger_control: bool
    balance_needed: bool
    impact: Literal["low", "medium", "high"]
    quality: str
    reference_image: Literal["seated", "standing"]
    start_pose: str
    end_pose: str
    counts: int = Field(gt=0)
    generation: MoveGeneration
    status: str

    @property
    def duration_beats(self) -> int:
        return self.counts

    @property
    def derived_difficulty(self) -> int:
        """Conservative local difficulty tier derived from available metadata.

        The canonical file has no difficulty field. The rule is documented in
        mapping_rules.json and is used only for configured difficulty filtering.
        """
        score = int(self.balance_needed) + int(self.fine_finger_control) + int(self.impact == "high")
        return 1 if score == 0 else 2 if score == 1 else 3


class MoveLibrary(BaseModel):
    model_config = ConfigDict(extra="allow")
    version: str
    conventions: dict[str, Any]
    moves: list[Move]

    @model_validator(mode="after")
    def unique_and_valid_flip_targets(self):
        ids = [move.id for move in self.moves]
        if len(ids) != len(set(ids)):
            raise ValueError("moves.json must contain unique numeric movement IDs")
        known = set(ids)
        for move in self.moves:
            if move.generation.flip_of is not None and move.generation.flip_of not in known:
                raise ValueError(f"Move {move.id} references unknown flip_of ID {move.generation.flip_of}")
        return self

    def by_id(self) -> dict[int, Move]:
        return {move.id: move for move in self.moves}

    def mirror_id(self, move_id: int) -> int | None:
        move = self.by_id()[move_id]
        if move.generation.mode == "flip":
            return move.generation.flip_of
        return next((m.id for m in self.moves if m.generation.mode == "flip" and m.generation.flip_of == move_id), None)

    def motif_root_id(self, move_id: int) -> int:
        move = self.by_id()[move_id]
        return move.generation.flip_of if move.generation.mode == "flip" and move.generation.flip_of else move_id


def load_library(path: str | Path = "moves.json") -> MoveLibrary:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return MoveLibrary.model_validate(data)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not load canonical moves.json: {exc}") from exc


def movement_catalog(library: MoveLibrary, *, posture: str, max_difficulty: int) -> list[dict[str, Any]]:
    """Return semantic movement metadata only; omit render prompts/style fields."""
    return [
        {
            "id": move.id,
            "name": move.name,
            "duration_beats": move.counts,
            "category": move.category,
            "side": move.side,
            "definition": move.definition,
            "body_parts": move.body_parts,
            "posture": move.reference_image,
            "start_pose": move.start_pose,
            "end_pose": move.end_pose,
            "impact": move.impact,
            "quality": move.quality,
            "derived_difficulty": move.derived_difficulty,
            "balance_needed": move.balance_needed,
            "fine_finger_control": move.fine_finger_control,
            "generation_mode": move.generation.mode,
            "flip_of": move.generation.flip_of,
        }
        for move in library.moves
        if move.reference_image == posture and move.derived_difficulty <= max_difficulty
    ]
