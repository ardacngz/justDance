"""Time limit for designing a coach, and the default coach used when it runs out.

Time limit: design_time_limit_s (90 s) unless recent designs are too slow for it.
Every finished design records how long it took in runs/coach_design_times.jsonl;
when the last HISTORY designs average more than HEADROOM of the limit, the
longer design_time_limit_long_s (120 s) is used instead. A design that ran out
of time counts as taking the whole limit, so repeated timeouts also move the
limit up. With fewer than MIN_HISTORY recorded designs the short limit is used.

Default coach: coach.png + character.json in default_coach_dir
(assets/default_coach/). Make one from any coach you like with
`python -m justdance.character <song> --save-as-default`.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from statistics import mean

from justdance.schemas.character import CharacterFile, SongRef

TIMES_FILE = "coach_design_times.jsonl"
HISTORY = 10
MIN_HISTORY = 3
HEADROOM = 0.75
DEFAULT_WARNING = "used the default coach"
COACH_FILE = "coach.png"
CHARACTER_FILE = "character.json"


# ------------------------------------------------------------ time limit


def recent_design_times(times_file: Path) -> list[float]:
    try:
        lines = times_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    times = []
    for line in lines[-HISTORY:]:
        try:
            times.append(float(json.loads(line)["seconds"]))
        except (ValueError, KeyError, TypeError):
            continue
    return times


def choose_time_limit(times_file: Path, short_s: float, long_s: float) -> tuple[float, str]:
    """(limit in seconds, why). 0 means no limit."""
    if short_s <= 0:
        return 0.0, "no time limit set"
    times = recent_design_times(times_file)
    if not times:
        return short_s, "no design times recorded yet"
    avg = mean(times)
    if len(times) >= MIN_HISTORY and avg > HEADROOM * short_s:
        return long_s, (f"the last {len(times)} designs averaged {avg:.0f} s, "
                        f"too close to {short_s:.0f} s")
    return short_s, f"the last {len(times)} design(s) averaged {avg:.0f} s"


def record_design_time(times_file: Path, seconds: float, song: str, timed_out: bool = False) -> None:
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "song": song,
             "seconds": round(seconds, 1), "timed_out": timed_out}
    try:
        times_file.parent.mkdir(parents=True, exist_ok=True)
        with open(times_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # timing history is a nice-to-have


# ------------------------------------------------------------ default coach


def load_default(default_dir: Path) -> CharacterFile | None:
    """The default coach's character.json, if the default coach is complete."""
    png, js = default_dir / COACH_FILE, default_dir / CHARACTER_FILE
    if not (png.is_file() and js.is_file()):
        return None
    try:
        return CharacterFile.model_validate_json(js.read_text(encoding="utf-8"))
    except ValueError:
        return None


def use_default(run_dir: Path, song: SongRef, default_dir: Path, reason: str) -> CharacterFile:
    """Copy the default coach into run_dir as this song's coach."""
    default = load_default(default_dir)
    if default is None:
        raise FileNotFoundError(f"no default coach in {default_dir}")
    shutil.copyfile(default_dir / COACH_FILE, run_dir / COACH_FILE)
    character = default.model_copy(update={
        "song": song,
        "warnings": [f"{DEFAULT_WARNING}: {reason}; run again with --reroll to design one"],
    })
    (run_dir / CHARACTER_FILE).write_text(character.model_dump_json(indent=2), encoding="utf-8")
    return character


def is_default(character: CharacterFile) -> bool:
    return any(w.startswith(DEFAULT_WARNING) for w in character.warnings)


def save_as_default(run_dir: Path, default_dir: Path) -> Path:
    """Make run_dir's coach the default coach."""
    js = run_dir / CHARACTER_FILE
    if not (js.is_file() and (run_dir / COACH_FILE).is_file()):
        raise FileNotFoundError(f"{run_dir} has no coach yet")
    character = CharacterFile.model_validate_json(js.read_text(encoding="utf-8"))
    if is_default(character):
        raise ValueError(f"the coach in {run_dir} is already the default coach")
    default_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(run_dir / COACH_FILE, default_dir / COACH_FILE)
    shutil.copyfile(js, default_dir / CHARACTER_FILE)
    return default_dir
