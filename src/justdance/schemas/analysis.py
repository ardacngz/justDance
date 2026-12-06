"""Temporary Pydantic adapter for Team 1 analysis.json schema v1.

Replace this adapter with Team 1's shared schema import when it lands.
Unknown fields are retained so optional/new analysis features remain usable.
"""
from typing import Any
import re

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FlexibleModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class SongInfo(FlexibleModel):
    slug: str
    sha256: str
    duration_s: float = Field(gt=0)
    sample_rate: int = 44100


class TempoInfo(FlexibleModel):
    bpm: float = Field(gt=0)
    meter: int = Field(gt=0)
    median_ibi_s: float = Field(gt=0)
    grid_start_time: float = Field(ge=0)
    grid_end_time: float = Field(gt=0)


class Beat(FlexibleModel):
    index: int = Field(ge=0)
    time: float = Field(ge=0)
    # Team 1's current schema marks pickup beats with bar=-1.
    bar: int = Field(ge=-1)
    beat_in_bar: int = Field(ge=1)
    is_downbeat: bool
    count8: int = Field(ge=0)
    count_in_8: int = Field(ge=1, le=8)
    interpolated: bool = False
    energy: float | str | None = None
    instruments: Any = None


class Bar(FlexibleModel):
    index: int = Field(ge=0)
    start_beat: int = Field(ge=0)
    n_beats: int = Field(gt=0)
    start_time: float = Field(ge=0)
    end_time: float = Field(gt=0)


class Count8(FlexibleModel):
    index: int = Field(ge=0)
    start_beat: int = Field(ge=0)
    end_beat: int = Field(gt=0)
    start_time: float = Field(ge=0)
    end_time: float = Field(gt=0)
    is_pickup: bool = False
    energy: float | str | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if self.end_beat <= self.start_beat or self.end_time <= self.start_time:
            raise ValueError("count8 end must follow start")
        return self
class Analysis(FlexibleModel):
    schema_version: str
    song: SongInfo
    tempo: TempoInfo
    beats: list[Beat]
    bars: list[Bar] = Field(default_factory=list)
    counts8: list[Count8] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    sections: list[dict[str, Any]] | None = None
    accents: list[dict[str, Any]] | None = None
    pauses: list[dict[str, Any]] | None = None

    @model_validator(mode="after")
    def validate_grid(self):
        if not re.fullmatch(r"[0-9a-fA-F]{64}", self.song.sha256):
            raise ValueError("song.sha256 must be a 64-character SHA256 hex digest")
        if not self.beats:
            raise ValueError("analysis must contain at least one beat")
        previous = -1.0
        for i, beat in enumerate(self.beats):
            if beat.index != i:
                raise ValueError("beat indices must be contiguous and zero-based")
            if beat.time <= previous:
                raise ValueError("beat timestamps must be strictly increasing")
            if beat.time > self.song.duration_s:
                raise ValueError("beat timestamp exceeds song duration")
            previous = beat.time
        if self.tempo.grid_end_time <= self.tempo.grid_start_time:
            raise ValueError("invalid beat grid bounds")
        if self.tempo.grid_end_time > self.song.duration_s + 1e-6:
            raise ValueError("grid_end_time exceeds song duration")
        if abs(self.beats[0].time-self.tempo.grid_start_time) > 1e-6:
            raise ValueError("grid_start_time must match the first source beat timestamp")
        for count in self.counts8:
            if count.start_beat >= len(self.beats) or count.end_beat > len(self.beats):
                raise ValueError(f"count8 {count.index} exceeds source beat range")
            expected_start = self.beats[count.start_beat].time
            expected_end = self.beats[count.end_beat].time if count.end_beat < len(self.beats) else self.tempo.grid_end_time
            if abs(count.start_time-expected_start) > 1e-6 or abs(count.end_time-expected_end) > 1e-6:
                raise ValueError(f"count8 {count.index} times do not match source beat boundaries")
        return self
