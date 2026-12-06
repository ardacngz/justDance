"""The default coach: one fixed coach for every song, instead of designing one per song.

assets/coach/coach.png and assets/coach/character.json are copied into the song's
folder, so the stages after this one find coach.png and character.json as usual.
No fal calls, no cost. Standard library only, so the website server can use it.

Turn per-song design back on with `mode = "design"` in config/character.toml,
or `python -m justdance.character <song> --design`.
"""

from __future__ import annotations

import json
import shutil
import tomllib
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "assets" / "coach"
CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "character.toml"
COACH_FILE = "coach.png"
CHARACTER_FILE = "character.json"
STATUS_FILE = "coach_status.json"
ANALYSIS_FILE = "analysis.json"
MESSAGE = "Using the default coach"


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def use_default_coach(run_dir: Path, default_dir: Path = DEFAULT_DIR) -> dict:
    """Copy the default coach into run_dir. Returns the character.json it wrote.

    character.json gets this song's slug and sha256 from analysis.json when it exists.
    """
    run_dir = Path(run_dir)
    character = json.loads((default_dir / CHARACTER_FILE).read_text(encoding="utf-8"))
    try:
        analysis = json.loads((run_dir / ANALYSIS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        analysis = {}
    song = analysis.get("song") or {}
    character["song"] = {"slug": song.get("slug") or run_dir.name, "sha256": song.get("sha256", "")}
    character["provenance"]["analysis_schema"] = str(analysis.get("schema_version", ""))

    shutil.copyfile(default_dir / COACH_FILE, run_dir / COACH_FILE)
    (run_dir / CHARACTER_FILE).write_text(json.dumps(character, indent=2, ensure_ascii=False), encoding="utf-8")
    now = _now()
    (run_dir / STATUS_FILE).write_text(json.dumps({
        "status": "done", "step": "done", "message": MESSAGE, "progress": 1.0,
        "round": None, "max_rounds": 0, "candidates": {"generated": 0, "checked": 0, "passed": 0},
        "started_at": now, "updated_at": now, "finished_at": now, "error": None,
        "default": True,
    }, indent=2), encoding="utf-8")
    return character


def default_mode_on(config_path: Path = CONFIG_PATH) -> bool:
    """True unless config/character.toml says `[coach] mode = "design"`."""
    try:
        with open(config_path, "rb") as f:
            return tomllib.load(f).get("coach", {}).get("mode", "default") != "design"
    except (OSError, tomllib.TOMLDecodeError):
        return True


def has_coach(run_dir: Path) -> bool:
    return (Path(run_dir) / COACH_FILE).exists() and (Path(run_dir) / CHARACTER_FILE).exists()
