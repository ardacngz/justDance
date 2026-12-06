"""Step 1: turn analysis.json into a small music profile for the LLM.

Plain code, no AI. Optional fields that are missing are left out of the
profile; they never cause a failure.
"""

from __future__ import annotations

from statistics import mean

from pydantic import BaseModel

from .analysis_view import Analysis


class MusicProfile(BaseModel):
    bpm: float
    meter: int | None
    duration_s: float
    n_counts8: int
    tempo_warnings: list[str]
    energy_mean: float | None = None
    energy_range: float | None = None
    section_labels: list[str] | None = None
    has_drop: bool | None = None
    lead_instruments: list[str] | None = None

    def as_prompt_facts(self) -> str:
        """The profile as short lines for the LLM prompt. Only facts we actually have."""
        lines = [
            f"- Tempo: {self.bpm:.0f} BPM" + (f", {self.meter} beats per bar" if self.meter else ""),
            f"- Length: {self.duration_s:.0f} seconds, {self.n_counts8} eight-counts",
        ]
        if self.tempo_warnings:
            lines.append("- Tempo may be unreliable: " + "; ".join(self.tempo_warnings))
        if self.energy_mean is not None:
            lines.append(
                f"- Loudness (0 = quietest, 1 = loudest part of this song): average {self.energy_mean:.2f}, "
                f"range {self.energy_range:.2f}"
            )
        if self.section_labels:
            lines.append("- Sections in order: " + ", ".join(self.section_labels))
        if self.has_drop:
            lines.append("- The song has at least one drop (a sudden jump in energy)")
        if self.lead_instruments:
            lines.append("- Most active instruments: " + ", ".join(self.lead_instruments))
        return "\n".join(lines)


def _lead_instruments(analysis: Analysis, top: int = 3) -> list[str] | None:
    totals: dict[str, float] = {}
    for beat in analysis.beats:
        for name, level in (beat.instruments or {}).items():
            totals[name] = totals.get(name, 0.0) + level
    if not totals:
        return None
    ranked = sorted(totals, key=totals.get, reverse=True)
    return ranked[:top]


def build_profile(analysis: Analysis) -> MusicProfile:
    energies = [c.energy for c in analysis.counts8 if c.energy is not None]
    sections = analysis.sections or []

    return MusicProfile(
        bpm=analysis.tempo.bpm,
        meter=analysis.tempo.meter,
        duration_s=analysis.song.duration_s,
        n_counts8=len(analysis.counts8),
        tempo_warnings=analysis.warnings,
        energy_mean=round(mean(energies), 3) if energies else None,
        energy_range=round(max(energies) - min(energies), 3) if energies else None,
        section_labels=[s.label for s in sections] or None,
        has_drop=any(s.is_drop for s in sections) if sections else None,
        lead_instruments=_lead_instruments(analysis),
    )
