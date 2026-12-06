"""Runs the whole character stage for one song (character/PLAN.md, steps 1-6).

Reads  runs/<song_slug>/analysis.json and input.wav   (from Arda's stage)
Writes runs/<song_slug>/coach.png, character.json     (for Tuna's stage)
       runs/<song_slug>/coach_candidates/             (every image tried, for debugging)

Designing (steps 1-5) has a time limit (limits.py). The design runs in a worker
thread; if it is not done in time, the default coach is written instead and the
worker stops at its next step, before any further fal call. Only the main thread
writes coach.png and character.json, so a late design never overwrites the
default.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from justdance.schemas.character import CharacterFile, ImageInfo, Provenance, SongRef

from .analysis_view import Analysis, load_analysis
from .checks import Assessment, PoseDetector, assess_image
from .config import CharacterConfig
from .excerpt import pick_excerpt
from .fal import FalClient, audio_data_uri
from .generate import Candidate, generate_candidates
from .limits import TIMES_FILE, choose_time_limit, load_default, record_design_time, use_default
from .listen import listen_and_design
from .profile import build_profile
from .prompt import appearance_prompt, image_prompt
from .spec import CharacterSpec

ANALYSIS_FILE = "analysis.json"
AUDIO_FILE = "input.wav"
COACH_FILE = "coach.png"
CHARACTER_FILE = "character.json"
CANDIDATES_DIR = "coach_candidates"

Log = Callable[[str], None]
AUTO = "auto"


class DesignCancelled(Exception):
    """The time limit ran out; the worker stops before its next fal call."""


@dataclass
class Design:
    spec: CharacterSpec
    prompt: str
    chosen: Candidate
    assessment: Assessment
    scored: list[tuple[Candidate, Assessment]]
    warnings: list[str]


def _cached(run_dir: Path, sha256: str) -> CharacterFile | None:
    path = run_dir / CHARACTER_FILE
    if not path.exists() or not (run_dir / COACH_FILE).exists():
        return None
    try:
        existing = CharacterFile.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return existing if existing.song.sha256 == sha256 else None


def _design(run_dir: Path, analysis: Analysis, client: FalClient, detector: PoseDetector,
            config: CharacterConfig, log: Log, audio_uri: str | None, listen_attempts: int,
            cancel: threading.Event | None = None) -> Design:
    """Steps 1-5. Writes only coach_candidates/; raises DesignCancelled once `cancel` is set."""

    def check() -> None:
        if cancel is not None and cancel.is_set():
            raise DesignCancelled

    audio_path = run_dir / AUDIO_FILE

    # Step 1: music profile
    profile = build_profile(analysis)
    log(f"Profile: {profile.bpm:.0f} BPM, {profile.n_counts8} eight-counts")

    # Step 2: listen + design, on an excerpt of the song unless the caller passed audio
    excerpt_note = None
    if audio_uri is None:
        excerpt = pick_excerpt(analysis, audio_path, config.listen.excerpt_seconds)
        if excerpt is None:
            audio_uri, heard = audio_data_uri(audio_path), "the whole song"
        else:
            audio_uri = audio_data_uri(audio_path, start_s=excerpt.start_s, duration_s=excerpt.duration_s)
            excerpt_note = excerpt.note(analysis.song.duration_s)
            heard = (f"a {excerpt.duration_s:.0f} s excerpt ({excerpt.start_s:.1f}-{excerpt.end_s:.1f} s, "
                     f"loudest by {excerpt.source})")
        log(f"Listening to {heard} with {config.listen.model} ...")
    else:
        log(f"Listening with {config.listen.model} ...")
    check()
    step = time.monotonic()
    spec = listen_and_design(client, config.listen, audio_uri, profile,
                             max_attempts=listen_attempts, excerpt_note=excerpt_note)
    log(f"Heard: {spec.heard.genre}, {spec.heard.era}; coach: {spec.character.summary} "
        f"({time.monotonic() - step:.1f} s)")

    # Step 3: image prompt
    prompt = image_prompt(spec.character, config.framing.pose)

    # Steps 4 + 5: generate a round of candidates and check all of them. Of the ones
    # that pass, keep the one closest to the neutral stance; if none pass, try another round.
    candidates_dir = run_dir / CANDIDATES_DIR
    if candidates_dir.exists():
        shutil.rmtree(candidates_dir)
    scored: list[tuple[Candidate, Assessment]] = []
    best: tuple[Candidate, Assessment] | None = None
    for round_index in range(config.image.max_rounds):
        check()
        log(f"Generating {config.image.num_candidates} image(s) with {config.image.endpoint}, "
            f"round {round_index + 1} ...")
        step = time.monotonic()
        round_scored = [
            (candidate, assess_image(candidate.path, detector, config.checks))
            for candidate in generate_candidates(client, config.image, prompt, candidates_dir, round_index)
        ]
        scored.extend(round_scored)
        passing = [pair for pair in round_scored if pair[1].checks.passed]
        log(f"  {len(passing)} of {len(round_scored)} passed the checks ({time.monotonic() - step:.1f} s)")
        if passing:
            best = max(passing, key=lambda pair: pair[1].stance)
            break

    warnings: list[str] = []
    if best is None:
        best = max(scored, key=lambda pair: pair[1].rank)
        failed = [name for name, ok in best[1].checks.model_dump().items() if not ok]
        warnings.append(f"no candidate passed every image check; kept the best one (failed: {', '.join(failed)})")
        log("Warning: " + warnings[-1])
    check()
    return Design(spec, prompt, best[0], best[1], scored, warnings)


def _write(run_dir: Path, analysis: Analysis, config: CharacterConfig, d: Design) -> CharacterFile:
    """Step 6: coach.png, scores.json and character.json from a finished design."""
    chosen_name = d.chosen.path.name
    shutil.copyfile(d.chosen.path, run_dir / COACH_FILE)
    (run_dir / CANDIDATES_DIR / "scores.json").write_text(
        json.dumps(
            {
                c.path.name: {
                    **a.checks.model_dump(),
                    "stance": round(a.stance, 3),
                    "stance_parts": {k: round(v, 3) for k, v in a.stance_parts.items()},
                    "chosen": c.path.name == chosen_name,
                }
                for c, a in d.scored
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    character = CharacterFile(
        song=SongRef(slug=analysis.song.slug, sha256=analysis.song.sha256),
        heard=d.spec.heard,
        character=d.spec.character,
        image=ImageInfo(
            file=COACH_FILE,
            prompt=d.prompt,
            model=config.image.endpoint,
            seed=d.chosen.seed,
            checks=d.assessment.checks,
        ),
        appearance_prompt=appearance_prompt(d.spec.character),
        warnings=d.warnings,
        provenance=Provenance(audio_model=config.listen.model, analysis_schema=analysis.schema_version),
    )
    (run_dir / CHARACTER_FILE).write_text(character.model_dump_json(indent=2), encoding="utf-8")
    return character


def run_character_stage(
    run_dir: Path,
    client: FalClient,
    detector: PoseDetector,
    config: CharacterConfig,
    reroll: bool = False,
    log: Log = print,
    audio_uri: str | None = None,
    listen_attempts: int = 2,
    time_limit_s: float | str | None = AUTO,
) -> CharacterFile:
    """`time_limit_s`: "auto" = from config and recent design times (limits.py);
    a number = that many seconds; None or 0 = no limit."""
    analysis_path = run_dir / ANALYSIS_FILE
    audio_path = run_dir / AUDIO_FILE
    for path in (analysis_path, audio_path):
        if not path.exists():
            raise FileNotFoundError(f"{path} is missing. Run the analysis stage first.")

    analysis = load_analysis(analysis_path)
    song = SongRef(slug=analysis.song.slug, sha256=analysis.song.sha256)

    if not reroll:
        cached = _cached(run_dir, analysis.song.sha256)
        if cached is not None:
            log(f"Using the existing coach for {analysis.song.slug} (pass --reroll for a new one).")
            return cached

    times_file = run_dir.parent / TIMES_FILE
    if time_limit_s == AUTO:
        limit, why = choose_time_limit(times_file, config.limits.design_time_limit_s,
                                       config.limits.design_time_limit_long_s)
    else:
        limit, why = float(time_limit_s or 0), "set by the caller"
    if limit:
        log(f"Time limit for designing the coach: {limit:.0f} s ({why})")

    started = time.monotonic()
    args = (run_dir, analysis, client, detector, config, log, audio_uri, listen_attempts)

    if not limit:
        design = _design(*args)
    else:
        cancel = threading.Event()
        box: dict = {}

        def work() -> None:
            try:
                box["design"] = _design(*args, cancel=cancel)
            except BaseException as e:  # handed to the main thread below
                box["error"] = e

        worker = threading.Thread(target=work, name="coach-design", daemon=True)
        worker.start()
        worker.join(limit)
        if worker.is_alive():
            default_dir = config.limits.default_dir
            if load_default(default_dir) is not None:
                cancel.set()
                record_design_time(times_file, limit, song.slug, timed_out=True)
                reason = f"designing one took longer than the {limit:.0f} s limit"
                log(f"Coach design passed the {limit:.0f} s limit; using the default coach ({default_dir}).")
                character = use_default(run_dir, song, default_dir, reason)
                log(f"Wrote {run_dir / COACH_FILE} and {run_dir / CHARACTER_FILE} (default coach)")
                return character
            log(f"Coach design passed the {limit:.0f} s limit, but there is no default coach in {default_dir} "
                "(make one with --save-as-default); waiting for the design to finish.")
            worker.join()
        if "error" in box:
            raise box["error"]
        design = box["design"]

    seconds = time.monotonic() - started
    record_design_time(times_file, seconds, song.slug)
    log(f"Kept {design.chosen.path.name} (stance {design.assessment.stance:.2f})")
    character = _write(run_dir, analysis, config, design)
    log(f"Wrote {run_dir / COACH_FILE} and {run_dir / CHARACTER_FILE} (total {seconds:.1f} s)")
    return character
