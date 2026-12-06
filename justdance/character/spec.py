"""What the audio LLM must return: what it heard + the character it designed."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

HEX_COLOUR = re.compile(r"^#[0-9A-Fa-f]{6}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class Heard(_Strict):
    genre: str = Field(min_length=1)
    era: str = Field(min_length=1)
    mood: list[str] = Field(min_length=1, max_length=6)
    lead_instruments: list[str] = Field(min_length=1, max_length=6)
    vocals: str = Field(min_length=1)
    cultural_style: str | None = None


class CharacterDesign(_Strict):
    # who the dancer is: gender, age, skin tone, build (drawn by person.py, not from the song)
    person: str = ""
    summary: str = Field(min_length=1, max_length=160)
    outfit: str = Field(min_length=1)
    palette: list[str] = Field(min_length=3, max_length=4)
    hair: str = Field(min_length=1)
    accessories: str = ""
    attitude: str = Field(min_length=1)
    why: str = Field(min_length=1)

    @field_validator("palette")
    @classmethod
    def _hex_colours(cls, palette: list[str]) -> list[str]:
        bad = [c for c in palette if not HEX_COLOUR.match(c)]
        if bad:
            raise ValueError(f"palette colours must look like #RRGGBB, got {bad}")
        return [c.upper() for c in palette]


class CharacterSpec(_Strict):
    heard: Heard
    character: CharacterDesign


class SpecError(ValueError):
    """The LLM reply is not a valid CharacterSpec. The message is fed back to the LLM on retry."""


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def parse_spec(reply: str) -> CharacterSpec:
    text = reply.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    else:
        # tolerate a sentence before or after the JSON object
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise SpecError(f"reply is not valid JSON: {e}") from e
    try:
        return CharacterSpec.model_validate(data)
    except ValidationError as e:
        raise SpecError(f"reply does not match the schema: {e}") from e
