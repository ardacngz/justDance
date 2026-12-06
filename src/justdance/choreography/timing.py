"""Resolve half-open beat spans against the original analyzed beat timestamps."""
from justdance.schemas.analysis import Analysis


def beat_boundary_times(analysis: Analysis) -> list[float]:
    """Each beat starts at its source timestamp; final boundary is grid_end_time."""
    times = [beat.time for beat in analysis.beats]
    if times and analysis.tempo.grid_end_time <= times[-1]:
        raise ValueError("grid_end_time must be later than the final beat timestamp")
    return times + [analysis.tempo.grid_end_time]


def span_times(boundaries: list[float], start_beat: int, end_beat: int) -> tuple[float, float]:
    if start_beat < 0 or end_beat <= start_beat or end_beat >= len(boundaries):
        raise ValueError(f"Invalid half-open beat span [{start_beat}, {end_beat})")
    return boundaries[start_beat], boundaries[end_beat]


def phrase_spans(analysis: Analysis, max_phrases: int | None = None):
    """Use Team 1's count8 regions; make at-most-eight-beat groups if absent."""
    total = len(analysis.beats)
    if analysis.counts8:
        spans = [
            (c.start_beat, min(c.end_beat, total), c.index, c.is_pickup, classify_count_energy(c.energy))
            for c in analysis.counts8 if c.start_beat < total and c.end_beat > c.start_beat
        ]
    else:
        spans = []
        start = 0
        while start < total:
            end = min(start + 8, total)
            spans.append((start, end, None, analysis.beats[start].count_in_8 != 1, None))
            start = end
    if max_phrases is not None:
        spans = spans[:max_phrases]
    return spans


def classify_count_energy(value):
    if isinstance(value, str) and value.lower() in {"low", "medium", "high"}:
        return value.lower()
    if isinstance(value, (int, float)):
        return "low" if value < .34 else "medium" if value < .67 else "high"
    return None
