"""The analysis.json format: Team 1's handoff to Team 2.

Team 2 can load a file with full validation:

    from analysis.schema import AnalysisFile
    analysis = AnalysisFile.model_validate_json(Path("analysis.json").read_text())

A JSON Schema version for non-Python tools is in analysis/analysis.schema.json
(regenerate with `python -m analysis schema`).

Conventions:
  - Times are in seconds, rounded to milliseconds.
  - Beat i lasts from beats[i].time until beats[i+1].time; the last beat ends
    at tempo.grid_end_time. Spans (bars, counts8) use end_beat EXCLUSIVE.
  - Pickup beats (before the first downbeat) have bar = -1 and sit in
    counts8[0] with is_pickup = true.

Versioning: new optional fields bump the minor version (1.0 -> 1.1) and old
readers keep working, because unknown fields are ignored. Any other change bumps
the major version.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, NonNegativeFloat, NonNegativeInt, model_validator

from analysis.grid import check_grid

SCHEMA_VERSION = "1.0"
TIME_TOLERANCE_S = 0.0011  # times are rounded to ms


class Song(BaseModel):
    slug: str
    source: str = Field(description="file name of the original song")
    sha256: str = Field(description="sha256 of the normalized input.wav")
    duration_s: NonNegativeFloat
    sample_rate: int


class Tempo(BaseModel):
    bpm: float = Field(gt=0, description="60 / median_ibi_s")
    meter: int = Field(ge=1, description="beats per bar; stage 1 is always 4")
    median_ibi_s: float = Field(gt=0, description="median gap between beats")
    grid_start_time: NonNegativeFloat = Field(description="time of the first beat")
    grid_end_time: NonNegativeFloat = Field(description="end of the last beat")


class Beat(BaseModel):
    index: NonNegativeInt
    time: NonNegativeFloat
    bar: int = Field(ge=-1, description="-1 for pickup beats")
    beat_in_bar: int = Field(ge=1)
    is_downbeat: bool
    count8: NonNegativeInt = Field(description="index into counts8")
    count_in_8: int = Field(ge=1, le=8)
    interpolated: bool = Field(description="filled in by clean-up, not detected")


class Bar(BaseModel):
    index: NonNegativeInt
    start_beat: NonNegativeInt
    end_beat: NonNegativeInt = Field(description="exclusive")
    n_beats: int = Field(ge=1)
    start_time: NonNegativeFloat
    end_time: NonNegativeFloat


class Count8(Bar):
    is_pickup: bool


class Provenance(BaseModel):
    beat_tracker: str
    checkpoint: str
    beats_algorithm_version: int
    onset_snap: bool


class AnalysisFile(BaseModel):
    schema_version: str = SCHEMA_VERSION
    song: Song
    tempo: Tempo
    beats: list[Beat] = Field(min_length=1)
    bars: list[Bar] = Field(min_length=1)
    counts8: list[Count8] = Field(min_length=1)
    warnings: list[str] = []
    provenance: Provenance

    @model_validator(mode="after")
    def _check(self) -> "AnalysisFile":
        errors = check_grid({
            "meter": self.tempo.meter,
            "grid_end_time": self.tempo.grid_end_time,
            "beats": [b.model_dump() for b in self.beats],
            "bars": [b.model_dump() for b in self.bars],
            "counts8": [c.model_dump() for c in self.counts8],
        })

        major = self.schema_version.split(".")[0]
        if major != SCHEMA_VERSION.split(".")[0]:
            errors.append(f"schema_version {self.schema_version} is not compatible with {SCHEMA_VERSION}")

        times = [b.time for b in self.beats]
        n = len(times)

        def time_of(beat: int) -> float:
            return times[beat] if beat < n else self.tempo.grid_end_time

        for name, spans in (("bars", self.bars), ("counts8", self.counts8)):
            for s in spans:
                if s.end_beat > n:
                    continue  # check_grid reports it
                for which, beat, t in (("start", s.start_beat, s.start_time), ("end", s.end_beat, s.end_time)):
                    if abs(time_of(beat) - t) > TIME_TOLERANCE_S:
                        errors.append(f"{name}[{s.index}].{which}_time {t} does not match beat {beat} ({time_of(beat)})")
        for b in self.beats:
            if b.count8 >= len(self.counts8):
                errors.append(f"beat {b.index}: count8 {b.count8} does not exist")
            elif not self.counts8[b.count8].start_beat <= b.index < self.counts8[b.count8].end_beat:
                errors.append(f"beat {b.index} is not inside counts8[{b.count8}]")
            if b.bar >= len(self.bars):
                errors.append(f"beat {b.index}: bar {b.bar} does not exist")
            elif b.bar >= 0 and not self.bars[b.bar].start_beat <= b.index < self.bars[b.bar].end_beat:
                errors.append(f"beat {b.index} is not inside bars[{b.bar}]")

        if abs(self.tempo.grid_start_time - times[0]) > TIME_TOLERANCE_S:
            errors.append("tempo.grid_start_time is not the first beat's time")
        if self.tempo.grid_end_time > self.song.duration_s + TIME_TOLERANCE_S:
            errors.append("tempo.grid_end_time is after the end of the song")
        if abs(self.tempo.bpm - 60.0 / self.tempo.median_ibi_s) > 0.01:
            errors.append("tempo.bpm does not equal 60 / median_ibi_s")

        if errors:
            raise ValueError("analysis.json failed its checks:\n  " + "\n  ".join(errors[:20])
                             + (f"\n  ... and {len(errors) - 20} more" if len(errors) > 20 else ""))
        return self
