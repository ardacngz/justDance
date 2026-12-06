"""character.json: the character stage's handoff to the video stage (Tuna).

Format described in character/PLAN.md, step 6.
"""

from __future__ import annotations

from pydantic import BaseModel

from justdance.character.spec import CharacterDesign, Heard

SCHEMA_VERSION = "1.0"


class SongRef(BaseModel):
    slug: str
    sha256: str


class ImageChecks(BaseModel):
    one_person: bool
    full_body: bool
    upright: bool
    plain_background: bool
    # left and right side of the look match (mirrored video must show the same coach)
    symmetric_look: bool = True

    @property
    def passed(self) -> bool:
        return self.one_person and self.full_body and self.upright and self.plain_background and self.symmetric_look

    @property
    def score(self) -> int:
        return sum([self.one_person, self.full_body, self.upright, self.plain_background, self.symmetric_look])


class ImageInfo(BaseModel):
    file: str
    prompt: str
    model: str
    seed: int | None
    checks: ImageChecks


class Provenance(BaseModel):
    audio_model: str
    analysis_schema: str


class CharacterFile(BaseModel):
    schema_version: str = SCHEMA_VERSION
    song: SongRef
    heard: Heard
    character: CharacterDesign
    image: ImageInfo
    appearance_prompt: str
    warnings: list[str] = []
    provenance: Provenance
