"""Write the routine for one render (one trim of a song).

    runs/<song-id>/input.wav, analysis.json            (analysis stage)
    runs/<song-id>/renders/<render-id>/render.json     (website: the trim)
 -> renders/<render-id>/input.wav, analysis.json        the trim only, times from 0
 -> renders/<render-id>/routine.json                    the choreography
 -> render.json stages.routine                          running / done / failed

The moves come from the choreography code in src/justdance/choreography:
a rule-based plan over moves.json, then one Gemini call (fal, with the trimmed
audio) that may improve it. If Gemini fails or proposes something invalid, the
rule-based plan is kept, so the routine never waits on Gemini.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[2]
MOVES = ROOT / "moves.json"
MAPPING = ROOT / "assets" / "choreography" / "mapping_rules.json"
PROMPT = ROOT / "prompts" / "choreography_refiner.txt"
RENDER_FILE = "render.json"
ROUTINE_FILE = "routine.json"
DIFFICULTY = "easy"
SEED = 42


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def set_stage(render_dir: Path, **entry) -> None:
    """Update stages.routine in render.json (the website's progress screen reads it)."""
    path = Path(render_dir) / RENDER_FILE
    render = json.loads(path.read_text(encoding="utf-8"))
    stage = render.setdefault("stages", {}).setdefault("routine", {})
    stage.update(entry, updated_at=now())
    _write_json(path, render)


def cut_wav(src: Path, dest: Path, start_s: float, end_s: float) -> tuple[float, str]:
    """Copy [start_s, end_s) of a WAV, sample-exact. Returns (duration_s, sha256)."""
    with wave.open(str(src), "rb") as w:
        params, rate = w.getparams(), w.getframerate()
        # Round outwards so the clip is never shorter than the beat grid it carries.
        first = max(0, math.floor(start_s * rate))
        last = min(w.getnframes(), math.ceil(end_s * rate))
        w.setpos(first)
        frames = w.readframes(last - first)
    with wave.open(str(dest), "wb") as out:
        out.setparams(params)
        out.writeframes(frames)
    return (last - first) / rate, hashlib.sha256(dest.read_bytes()).hexdigest()


def trim_analysis(analysis: dict, start_beat: int, end_beat: int, start_s: float,
                  duration_s: float, sha256: str) -> dict:
    """analysis.json for beats [start_beat, end_beat) only, with times from the trim's start."""
    def t(value: float) -> float:
        return round(value - start_s, 6)

    beats = analysis["beats"][start_beat:end_beat]
    first_count8 = beats[0].get("count8", 0)
    bar_shift = next((b["bar"] for b in beats if b.get("bar", -1) >= 0), 0)
    out_beats = [{**b, "index": b["index"] - start_beat, "time": t(b["time"]),
                  "count8": max(0, b.get("count8", 0) - first_count8),
                  "bar": b["bar"] - bar_shift if b.get("bar", -1) >= 0 else -1} for b in beats]
    beat_times = [b["time"] for b in analysis["beats"]]
    end_time = beat_times[end_beat] if end_beat < len(beat_times) else analysis["tempo"]["grid_end_time"]

    def spans(items: list[dict]) -> list[dict]:
        kept = []
        for item in items:
            s = item["start_beat"]
            e = item.get("end_beat", s + item.get("n_beats", 0))
            s, e = max(s, start_beat), min(e, end_beat)
            if e <= s:
                continue
            kept.append({**item, "index": len(kept), "start_beat": s - start_beat, "end_beat": e - start_beat,
                         "n_beats": e - s, "start_time": t(beat_times[s]),
                         "end_time": t(beat_times[e] if e < len(beat_times) else end_time)})
        return kept

    song = dict(analysis["song"], duration_s=round(duration_s, 6), sha256=sha256)
    tempo = dict(analysis["tempo"], grid_start_time=0.0 if not out_beats else out_beats[0]["time"],
                 grid_end_time=min(t(end_time), song["duration_s"]))
    trimmed = {**analysis, "song": song, "tempo": tempo, "beats": out_beats,
               "bars": spans(analysis.get("bars", [])), "counts8": spans(analysis.get("counts8", [])),
               "trim": {"start_beat": start_beat, "end_beat": end_beat, "start_s": start_s}}
    for key in ("sections", "accents", "pauses"):
        trimmed.pop(key, None)  # beat/time references would point outside the trim
    return trimmed


def run_routine_stage(song_dir: Path, render_dir: Path, *, refine: bool = True,
                      log: Callable[[str], None] = print, refiner=None) -> dict:
    """Make routine.json for the render. Returns it. Marks the stage failed on errors."""
    song_dir, render_dir = Path(song_dir), Path(render_dir)
    started = now()
    set_stage(render_dir, status="running", started_at=started, finished_at=None, error=None,
              message="Cutting the trim")
    try:
        routine = _make_routine(song_dir, render_dir, refine, log, refiner)
    except BaseException as exc:
        set_stage(render_dir, status="failed", error=str(exc) or type(exc).__name__, finished_at=now())
        raise
    moves = sum(len(p["moves"]) for p in routine["phrases"])
    by = "Gemini" if routine["generation"]["strategy"] == "rule_based+gemini_refinement" else "the rule-based planner"
    set_stage(render_dir, status="done", finished_at=now(), moves=moves, strategy=routine["generation"]["strategy"],
              message=f"{moves} move{'s' if moves != 1 else ''} picked by {by}")
    return routine


def _make_routine(song_dir: Path, render_dir: Path, refine: bool, log, refiner) -> dict:
    from justdance.choreography.library import load_library
    from justdance.choreography.loader import load_analysis, validate_audio
    from justdance.choreography.mapping import load_mapping
    from justdance.choreography.planner import plan_choreography
    from justdance.choreography.refiner import apply_refinement, proposal_payload

    trim = json.loads((render_dir / RENDER_FILE).read_text(encoding="utf-8"))["trim"]
    full = json.loads((song_dir / "analysis.json").read_text(encoding="utf-8"))
    wav = render_dir / "input.wav"
    beats = [b["time"] for b in full["beats"]]
    start_s = beats[trim["start_beat"]]
    end_s = beats[trim["end_beat"]] if trim["end_beat"] < len(beats) else full["tempo"]["grid_end_time"]
    duration, sha = cut_wav(song_dir / "input.wav", wav, start_s, end_s)
    _write_json(render_dir / "analysis.json",
                trim_analysis(full, trim["start_beat"], trim["end_beat"], start_s, duration, sha))

    analysis = load_analysis(render_dir / "analysis.json")
    audio_info = validate_audio(analysis, wav)
    library, mapping = load_library(MOVES), load_mapping(MAPPING)
    set_stage(render_dir, message="Planning the moves")
    baseline = plan_choreography(analysis, library, mapping, DIFFICULTY, SEED, wav_metadata=audio_info)
    log(f"Rule-based plan: {sum(len(p.moves) for p in baseline.phrases)} moves")
    result = baseline
    if refine:
        set_stage(render_dir, message="Gemini is listening and refining the moves")
        try:
            if refiner is None:
                from dotenv import load_dotenv
                load_dotenv(ROOT / ".env")
                from justdance.choreography.gemini_client import refine_with_gemini as refiner
            payload = proposal_payload(analysis, library, baseline, DIFFICULTY, baseline.generation["posture"])
            raw, meta = refiner(payload, mode="llm-audio", audio_path=wav, provider="fal",
                                model=os.getenv("FAL_GEMINI_MODEL", "google/gemini-3.8-flash"),
                                system_prompt_path=str(PROMPT), max_output_tokens=4096)
            result = apply_refinement(raw, analysis, library, baseline, mapping)
            result.generation["gemini"] = {k: v for k, v in meta.items() if k != "usage"} | {"usage": meta.get("usage")}
            log("Gemini refined the routine")
        except Exception as exc:  # keep the valid rule-based plan
            result = baseline.model_copy(deep=True)
            result.warnings.append(f"Gemini refinement not used; kept the rule-based plan: {exc}")
            log(f"Gemini refinement not used ({exc}); kept the rule-based plan")
    routine = result.model_dump(mode="json")
    routine["trim"] = trim
    _write_json(render_dir / ROUTINE_FILE, routine)
    return routine
