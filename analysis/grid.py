"""Step 3: the beat grid — bars and 8-counts.

    Input:  beats and downbeats from step 2 (beats.json), song duration from step 1
    Output: <out_dir>/grid.json  (every beat numbered by bar and 8-count,
            plus lists of bars and 8-counts)

Rules (see PLAN.md):
  - Each downbeat starts a bar. Beats before the first downbeat are the pickup.
  - An 8-count is two bars and starts on a downbeat. The pickup is its own short
    count, marked `is_pickup`.
  - Beat i lasts until beat i+1 starts; the last beat ends at
    grid_end_time = last beat + median beat gap (capped at the song's end).

The tracker's downbeats are not trusted one by one. Consecutive downbeats that
agree on the bar pattern form a "run"; missing downbeats inside a run are filled
in, a lone downbeat that disagrees with its neighbours is ignored, and the first
run is extended back to the start of the song. Where two runs disagree (a real
phase change, e.g. an inserted 2-beat bar) the bar between them is kept short
and a warning is written.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

METER = 4  # stage 1 assumes 4/4
COUNT_BEATS = 2 * METER  # an 8-count
OUTPUT_NAME = "grid.json"


class GridError(RuntimeError):
    """The grid could not be built."""


@dataclass(frozen=True)
class Beat:
    index: int
    time: float
    bar: int  # -1 for pickup beats
    beat_in_bar: int  # 1..4; pickup beats count up to 4
    is_downbeat: bool
    count8: int  # index into counts8
    count_in_8: int  # 1..8; pickup beats count up to 8
    interpolated: bool


@dataclass(frozen=True)
class Span:
    index: int
    start_beat: int
    end_beat: int  # exclusive
    start_time: float
    end_time: float

    @property
    def n_beats(self) -> int:
        return self.end_beat - self.start_beat


@dataclass(frozen=True)
class Count8(Span):
    is_pickup: bool = False


@dataclass(frozen=True)
class Grid:
    beats: list[Beat]
    bars: list[Span]
    counts8: list[Count8]
    grid_start_time: float
    grid_end_time: float
    meter: int = METER
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        def span(s: Span) -> dict:
            d = asdict(s)
            d["n_beats"] = s.n_beats
            d["start_time"], d["end_time"] = round(s.start_time, 4), round(s.end_time, 4)
            return d

        return {
            "meter": self.meter,
            "grid_start_time": round(self.grid_start_time, 4),
            "grid_end_time": round(self.grid_end_time, 4),
            "beats": [{**asdict(b), "time": round(b.time, 4)} for b in self.beats],
            "bars": [span(b) for b in self.bars],
            "counts8": [span(c) for c in self.counts8],
            "warnings": list(self.warnings),
        }


# ------------------------------------------------------------ downbeats


def infer_downbeats(n_beats: int, detected: list[int], meter: int = METER) -> tuple[list[int], list[str]]:
    """Turn the tracker's downbeat beat-indices into a consistent bar pattern.

    Returns the beat indices where bars start, and warnings.
    """
    warnings: list[str] = []
    idx = sorted({int(i) for i in detected if 0 <= i < n_beats})
    if not idx:
        warnings.append("no downbeats detected; assuming the first beat is a downbeat")
        idx = [0]

    def make_runs(points: list[int]) -> list[list[int]]:
        runs: list[list[int]] = []
        for i in points:
            if runs and (i - runs[-1][-1]) % meter == 0:
                runs[-1].append(i)
            else:
                runs.append([i])
        return runs

    runs = make_runs(idx)
    if any(len(r) >= 2 for r in runs):
        kept = [i for r in runs if len(r) >= 2 for i in r]
    else:  # no run agrees with another: take the most common phase
        phase = Counter(i % meter for i in idx).most_common(1)[0][0]
        kept = [i for i in idx if i % meter == phase]
    dropped = len(idx) - len(kept)
    if dropped:
        warnings.append(f"ignored {dropped} downbeat(s) that did not fit the bar pattern")
    runs = make_runs(kept)  # re-merge runs that now line up

    downbeats: list[int] = []
    for r, run in enumerate(runs):
        start = run[0] % meter if r == 0 else run[0]  # extend the first run back
        end = runs[r + 1][0] if r + 1 < len(runs) else n_beats
        downbeats.extend(range(start, end, meter))
        if r + 1 < len(runs):
            short = (end - start) % meter
            warnings.append(
                f"bar pattern shifts at beat {end}: the bar before it has {short} beat(s)"
            )
    return downbeats, warnings


# ------------------------------------------------------------ the grid


def build_grid(beat_times, downbeat_times, median_ibi: float, duration: float | None = None,
               interpolated=None, meter: int = METER) -> Grid:
    times = np.asarray(beat_times, dtype=float)
    n = len(times)
    if n < meter:
        raise GridError(f"only {n} beats; need at least {meter}")
    if np.any(np.diff(times) <= 0):
        raise GridError("beat times must strictly increase")
    interp = np.zeros(n, dtype=bool) if interpolated is None else np.asarray(interpolated, dtype=bool)

    detected = [int(np.argmin(np.abs(times - d))) for d in np.asarray(downbeat_times, float)]
    downs, warnings = infer_downbeats(n, detected, meter)

    end_time = times[-1] + median_ibi
    if duration is not None:
        end_time = min(end_time, duration)

    def t(i: int) -> float:
        return float(times[i]) if i < n else float(end_time)

    bars = [
        Span(k, d, downs[k + 1] if k + 1 < len(downs) else n, t(d), t(downs[k + 1] if k + 1 < len(downs) else n))
        for k, d in enumerate(downs)
    ]

    # 8-counts: pickup alone, then pairs of full bars; a short bar stands alone.
    counts: list[Count8] = []
    if downs[0] > 0:
        counts.append(Count8(0, 0, downs[0], t(0), t(downs[0]), is_pickup=True))
    k = 0
    while k < len(bars):
        b = bars[k]
        pair = b.n_beats == meter and k + 1 < len(bars) and bars[k + 1].n_beats == meter
        end = bars[k + 1].end_beat if pair else b.end_beat
        counts.append(Count8(len(counts), b.start_beat, end, t(b.start_beat), t(end)))
        k += 2 if pair else 1

    bar_starts = np.array([b.start_beat for b in bars])
    count_starts = np.array([c.start_beat for c in counts])
    down_set = set(downs)
    beats: list[Beat] = []
    for i in range(n):
        if i < downs[0]:  # pickup
            bar, beat_in_bar = -1, meter - (downs[0] - i) + 1
        else:
            bar = int(np.searchsorted(bar_starts, i, side="right") - 1)
            beat_in_bar = i - bars[bar].start_beat + 1
        c = counts[int(np.searchsorted(count_starts, i, side="right") - 1)]
        count_in_8 = COUNT_BEATS - (c.end_beat - i) + 1 if c.is_pickup else i - c.start_beat + 1
        beats.append(Beat(i, float(times[i]), bar, beat_in_bar, i in down_set, c.index, count_in_8, bool(interp[i])))

    last = bars[-1]
    if last.n_beats < meter:
        warnings.append(f"the song ends {last.n_beats} beat(s) into its last bar")

    return Grid(beats, bars, counts, float(times[0]), float(end_time), meter, tuple(warnings))


# ------------------------------------------------------------ checks


def check_grid(grid: dict) -> list[str]:
    """The grid invariants from PLAN.md. Returns a list of problems (empty = OK)."""
    errors: list[str] = []
    beats, bars, counts = grid["beats"], grid["bars"], grid["counts8"]
    n = len(beats)
    meter = grid["meter"]

    times = [b["time"] for b in beats]
    if any(b <= a for a, b in zip(times, times[1:])):
        errors.append("beat times do not strictly increase")
    if [b["index"] for b in beats] != list(range(n)):
        errors.append("beat indices are not 0..N-1")
    if grid["grid_end_time"] <= times[-1]:
        errors.append("grid_end_time is not after the last beat")

    for b in beats:
        if b["is_downbeat"] != (b["beat_in_bar"] == 1 and b["bar"] >= 0):
            errors.append(f"beat {b['index']}: is_downbeat disagrees with beat_in_bar")
        if not 1 <= b["beat_in_bar"] <= max(meter, max(x["n_beats"] for x in bars)):
            errors.append(f"beat {b['index']}: beat_in_bar {b['beat_in_bar']} out of range")
        if not 1 <= b["count_in_8"] <= COUNT_BEATS:
            errors.append(f"beat {b['index']}: count_in_8 {b['count_in_8']} out of range")

    def tiles(spans: list[dict], start: int, name: str) -> None:
        if not spans:
            errors.append(f"no {name}")
            return
        if spans[0]["start_beat"] != start:
            errors.append(f"{name} start at beat {spans[0]['start_beat']}, expected {start}")
        for a, b in zip(spans, spans[1:]):
            if b["start_beat"] != a["end_beat"]:
                errors.append(f"{name}: gap or overlap between beat {a['end_beat']} and {b['start_beat']}")
        if spans[-1]["end_beat"] != n:
            errors.append(f"{name} end at beat {spans[-1]['end_beat']}, expected {n}")
        for k, s in enumerate(spans):
            if s["index"] != k:
                errors.append(f"{name}[{k}] has index {s['index']}")
            if s["n_beats"] != s["end_beat"] - s["start_beat"] or s["n_beats"] <= 0:
                errors.append(f"{name}[{k}]: n_beats is wrong")

    tiles(counts, 0, "counts8")
    first_down = next((b["index"] for b in beats if b["is_downbeat"]), None)
    if first_down is None:
        errors.append("no downbeats")
    else:
        tiles(bars, first_down, "bars")
        downs = [b["index"] for b in beats if b["is_downbeat"]]
        if [s["start_beat"] for s in bars] != downs:
            errors.append("bars do not start exactly on the downbeats")
    for c in counts:
        if c["is_pickup"] and c["index"] != 0:
            errors.append("only the first count can be the pickup")
        if c["n_beats"] > COUNT_BEATS:
            errors.append(f"count {c['index']} has {c['n_beats']} beats")
        if not c["is_pickup"] and not beats[c["start_beat"]]["is_downbeat"]:
            errors.append(f"count {c['index']} does not start on a downbeat")
    return errors


# ------------------------------------------------------------ step runner


def write_grid_json(grid: Grid, dest: Path, input_sha256: str) -> Path:
    errors = check_grid(grid.to_dict())
    if errors:
        raise GridError("grid failed its checks:\n  " + "\n  ".join(errors))
    data = {"input_sha256": input_sha256, **grid.to_dict()}
    dest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return dest


def run(out_dir: Path | str, beat_result, duration: float, input_sha256: str) -> tuple[Grid, Path]:
    """Step 3 from a step-2 BeatResult."""
    out_dir = Path(out_dir)
    grid = build_grid(
        beat_result.beats,
        beat_result.downbeats,
        beat_result.median_ibi_s,
        duration=duration,
        interpolated=beat_result.interpolated,
    )
    return grid, write_grid_json(grid, out_dir / OUTPUT_NAME, input_sha256)
