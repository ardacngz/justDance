"""coach_status.json: where the coach stage is right now, for the website's progress screen.

Written next to coach.png (runs/<song-id>/coach_status.json) at every step:

    {
      "status": "running",                      running | done | failed
      "step": "checking",                       preparing | listening | generating | checking | saving | done
      "message": "Checking image 2 of 3 (round 1 of 2)",
      "progress": 0.52,                         0..1, for a progress bar
      "round": 1, "max_rounds": 2,              image rounds (null before the first)
      "candidates": {"generated": 3, "checked": 2, "passed": 1},
      "started_at": "...", "updated_at": "...", "finished_at": null,
      "error": null
    }

Writing the file must never break the stage, so write errors are ignored.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STATUS_FILE = "coach_status.json"

# Share of the progress bar each part of the stage takes.
LISTEN_START, LISTEN_END = 0.05, 0.35
IMAGES_END = 0.95


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class CoachStatus:
    def __init__(self, run_dir: Path, max_rounds: int):
        self.path = Path(run_dir) / STATUS_FILE
        self.max_rounds = max(1, max_rounds)
        self.data: dict[str, Any] = {
            "status": "running",
            "step": "preparing",
            "message": "Reading the song's tempo",
            "progress": 0.0,
            "round": None,
            "max_rounds": self.max_rounds,
            "candidates": {"generated": 0, "checked": 0, "passed": 0},
            "started_at": _now(),
            "updated_at": None,
            "finished_at": None,
            "error": None,
        }
        self._write()

    def _write(self) -> None:
        self.data["updated_at"] = _now()
        tmp = self.path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def _set(self, step: str, message: str, progress: float, **extra: Any) -> None:
        self.data.update(step=step, message=message, progress=round(min(1.0, max(0.0, progress)), 3), **extra)
        self._write()

    def _round_progress(self, round_index: int, within: float) -> float:
        span = (IMAGES_END - LISTEN_END) / self.max_rounds
        return LISTEN_END + span * (round_index + within)

    # -- steps, in the order the stage calls them ------------------------------

    def listening(self, heard: str) -> None:
        self._set("listening", f"Listening to {heard} and designing the coach", LISTEN_START)

    def generating(self, round_index: int, count: int) -> None:
        self.data["candidates"] = {"generated": 0, "checked": 0, "passed": 0}
        self._set("generating", f"Generating {count} image{'s' if count != 1 else ''}{self._round(round_index)}",
                  self._round_progress(round_index, 0.0), round=round_index + 1)

    def checking(self, round_index: int, index: int, total: int, passed: int) -> None:
        """Before checking image `index` (0-based) of `total`; `passed` so far this round."""
        self.data["candidates"] = {"generated": total, "checked": index, "passed": passed}
        self._set("checking", f"Checking image {index + 1} of {total}{self._round(round_index)}",
                  self._round_progress(round_index, 0.5 + 0.5 * index / max(1, total)))

    def round_checked(self, round_index: int, total: int, passed: int) -> None:
        self.data["candidates"] = {"generated": total, "checked": total, "passed": passed}
        message = (f"{passed} of {total} images passed the checks" if passed
                   else f"No image passed the checks{self._round(round_index)}")
        self._set("checking", message, self._round_progress(round_index, 1.0))

    def saving(self) -> None:
        self._set("saving", "Saving the coach", 0.97)

    def done(self, warning: str | None = None) -> None:
        self.data["status"] = "done"
        self.data["finished_at"] = _now()
        self._set("done", warning or "Coach ready", 1.0)

    def failed(self, error: str) -> None:
        self.data["status"] = "failed"
        self.data["finished_at"] = _now()
        self.data["error"] = error
        self._write()

    def _round(self, round_index: int) -> str:
        return f" (round {round_index + 1} of {self.max_rounds})" if self.max_rounds > 1 else ""
