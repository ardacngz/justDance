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

  1.0  beat grid: song, tempo, beats, bars, counts8
  1.1  + loudness (Extra 1): beats[].energy, counts8[].energy, energy_curve
  1.2  + pauses (Extra 4): pauses[] (null = not analysed, [] = none found)
  1.3  + instruments (Extra 5): beats[].instruments, provenance.stems;
       pauses may be kind "drum_break"
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, NonNegativeFloat, NonNegativeInt, model_validator

from analysis.grid import check_grid

SCHEMA_VERSION = "1.3"
TIME_TOLERANCE_S = 0.0011  # times are rounded to ms

Unit = Annotated[float, Field(ge=0, le=1)]
StemName = Literal["vocals", "drums", "bass", "guitar", "piano", "other"]
ENERGY_DOC = "loudness 0-1, scaled per song (0 = energy_curve.db_at_0, 1 = db_at_1)"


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
    energy: Unit | None = Field(default=None, description=ENERGY_DOC + "; from this beat to the next")
    instruments: dict[StemName, Unit] | None = Field(
        default=None, description="level 0-1 per stem during this beat, each stem scaled to its own loud level")


class Bar(BaseModel):
    index: NonNegativeInt
    start_beat: NonNegativeInt
    end_beat: NonNegativeInt = Field(description="exclusive")
    n_beats: int = Field(ge=1)
    start_time: NonNegativeFloat
    end_time: NonNegativeFloat


class Count8(Bar):
    is_pickup: bool
    energy: Unit | None = Field(default=None, description=ENERGY_DOC)


class Pause(BaseModel):
    start_beat: NonNegativeInt
    end_beat: NonNegativeInt = Field(description="exclusive; equals len(beats) if the pause runs to grid_end_time")
    n_beats: int = Field(ge=1)
    start_time: NonNegativeFloat
    end_time: NonNegativeFloat
    kind: Literal["silence", "drum_break"] = Field(description="drum_break needs stems (Extra 5)")
    level_db: float = Field(description="mean loudness of the pause, dBFS")


class EnergyCurve(BaseModel):
    hop_s: float = Field(gt=0, description="seconds between values; value k covers [k*hop_s, (k+1)*hop_s)")
    db_at_0: float = Field(description="dBFS that maps to 0 (5th percentile of beat loudness)")
    db_at_1: float = Field(description="dBFS that maps to 1 (95th percentile of beat loudness)")
    mix: list[Unit] = Field(description="loudness of the full mix, 0-1, from t = 0 to the end of the song")


class Provenance(BaseModel):
    beat_tracker: str
    checkpoint: str
    beats_algorithm_version: int
    onset_snap: bool
    stems: str | None = Field(default=None, description='where the stems came from, e.g. "fal-ai/demucs htdemucs_6s"')


class AnalysisFile(BaseModel):
    schema_version: str = SCHEMA_VERSION
    song: Song
    tempo: Tempo
    beats: list[Beat] = Field(min_length=1)
    bars: list[Bar] = Field(min_length=1)
    counts8: list[Count8] = Field(min_length=1)
    energy_curve: EnergyCurve | None = None
    pauses: list[Pause] | None = Field(default=None, description="null = not analysed, [] = none found")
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

        # Loudness (1.1): all or nothing, and the curve covers the song.
        for name, items in (("beats", self.beats), ("counts8", self.counts8)):
            have = sum(x.energy is not None for x in items)
            if 0 < have < len(items):
                errors.append(f"{name}: energy is set on {have} of {len(items)}; set it on all or none")
        if self.energy_curve is not None:
            c = self.energy_curve
            expected = self.song.duration_s / c.hop_s
            if abs(len(c.mix) - expected) > 1.5:
                errors.append(f"energy_curve.mix has {len(c.mix)} values; the song needs about {expected:.0f}")
            if c.db_at_1 < c.db_at_0:
                errors.append("energy_curve.db_at_1 is below db_at_0")

        # Instruments (1.3): all beats or none, with the same stems on every beat.
        with_inst = [b for b in self.beats if b.instruments is not None]
        if 0 < len(with_inst) < n:
            errors.append(f"beats: instruments is set on {len(with_inst)} of {n}; set it on all or none")
        elif with_inst and len({frozenset(b.instruments) for b in with_inst}) > 1:
            errors.append("beats: instruments do not have the same stems on every beat")

        # Pauses (1.2): inside the grid, in order, not overlapping, times on beats.
        prev_end = 0
        for i, p in enumerate(self.pauses or []):
            if not (0 <= p.start_beat < p.end_beat <= n):
                errors.append(f"pauses[{i}]: beats {p.start_beat}-{p.end_beat} are outside the grid")
                continue
            if p.n_beats != p.end_beat - p.start_beat:
                errors.append(f"pauses[{i}]: n_beats is wrong")
            if p.start_beat < prev_end:
                errors.append(f"pauses[{i}] overlaps or is out of order")
            prev_end = p.end_beat
            for which, beat, t in (("start", p.start_beat, p.start_time), ("end", p.end_beat, p.end_time)):
                if abs(time_of(beat) - t) > TIME_TOLERANCE_S:
                    errors.append(f"pauses[{i}].{which}_time {t} does not match beat {beat} ({time_of(beat)})")

        if errors:
            raise ValueError("analysis.json failed its checks:\n  " + "\n  ".join(errors[:20])
                             + (f"\n  ... and {len(errors) - 20} more" if len(errors) > 20 else ""))
        return self
