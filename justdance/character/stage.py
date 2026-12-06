"""Runs the whole character stage for one song (character/PLAN.md, steps 1-6).

Reads  runs/<song_slug>/analysis.json and input.wav   (from Arda's stage)
Writes runs/<song_slug>/coach.png, character.json     (for Tuna's stage)
       runs/<song_slug>/coach_candidates/             (every image tried, for debugging)
       runs/<song_slug>/coach_status.json             (progress, for the website; see status.py)
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Callable

from justdance.schemas.character import CharacterFile, ImageInfo, Provenance, SongRef

from .analysis_view import load_analysis
from .checks import Assessment, PoseDetector, assess_image
from .config import CharacterConfig
from .default import use_default_coach
from .excerpt import pick_excerpt
from .fal import FalClient, audio_data_uri
from .generate import Candidate, generate_candidates
from .listen import listen_and_design
from .person import draw_person
from .profile import build_profile
from .prompt import appearance_prompt, image_prompt
from .status import CoachStatus
from .symmetry import judge_symmetry

ANALYSIS_FILE = "analysis.json"
AUDIO_FILE = "input.wav"
COACH_FILE = "coach.png"
CHARACTER_FILE = "character.json"
CANDIDATES_DIR = "coach_candidates"

Log = Callable[[str], None]


def _cached(run_dir: Path, sha256: str) -> CharacterFile | None:
    path = run_dir / CHARACTER_FILE
    if not path.exists() or not (run_dir / COACH_FILE).exists():
        return None
    try:
        existing = CharacterFile.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return existing if existing.song.sha256 == sha256 else None


def run_character_stage(
    run_dir: Path,
    client: FalClient,
    detector: PoseDetector,
    config: CharacterConfig,
    reroll: bool = False,
    log: Log = print,
    audio_uri: str | None = None,
    listen_attempts: int = 2,
    design: bool | None = None,
) -> CharacterFile:
    """Give the song its coach. With `coach.mode = "default"` (and `design` not True) this
    copies the fixed default coach; otherwise it designs a new one with fal.
    `client` and `detector` are only used when designing, so they may be None otherwise."""
    analysis_path = run_dir / ANALYSIS_FILE
    audio_path = run_dir / AUDIO_FILE
    for path in (analysis_path, audio_path):
        if not path.exists():
            raise FileNotFoundError(f"{path} is missing. Run the analysis stage first.")

    analysis = load_analysis(analysis_path)

    if not (design if design is not None else config.coach.mode == "design"):
        if not reroll and (run_dir / COACH_FILE).exists() and (run_dir / CHARACTER_FILE).exists():
            try:
                existing = CharacterFile.model_validate_json((run_dir / CHARACTER_FILE).read_text(encoding="utf-8"))
                log(f"Using the existing coach for {analysis.song.slug} (pass --reroll for the default one).")
                return existing
            except ValueError:
                pass
        log("Using the default coach (assets/coach/); no design, no fal calls.")
        return CharacterFile.model_validate(use_default_coach(run_dir))

    if not reroll:
        cached = _cached(run_dir, analysis.song.sha256)
        if cached is not None:
            log(f"Using the existing coach for {analysis.song.slug} (pass --reroll for a new one).")
            return cached

    status = CoachStatus(run_dir, config.image.max_rounds)
    try:
        return _design(run_dir, client, detector, config, log, audio_uri, listen_attempts, analysis, status)
    except KeyboardInterrupt:
        status.failed("Stopped before the coach was finished")
        raise
    except BaseException as e:
        status.failed(str(e) or type(e).__name__)
        raise


HAIR_WORDS = ("hair", "ponytail", "braid", "plait", "bun", "fringe", "bang", "part", "lock", "strand", "curl")
SAFE_HAIR = "tied up in a neat round bun centred on top of the head, nothing hanging down"
# image models give men side-swept hair; a bun is ignored, a buzz cut is not
SAFE_SHORT_HAIR = "very short even buzz cut, no parting, nothing on the forehead"


def safer_design(design, one_sided: list[str]):
    """After a one-sided image: change what the check complained about for the next round.

    Hair complaints -> a centred bun; anything else (bands, jewellery, prints) -> no accessories.
    Returns the same object when there is nothing left to change."""
    if not one_sided:
        return design
    update = {}
    safe_hair = SAFE_SHORT_HAIR if design.person.lower().startswith("a man") else SAFE_HAIR
    if any(word in item.lower() for item in one_sided for word in HAIR_WORDS) and design.hair != safe_hair:
        update["hair"] = safe_hair
    if any(not any(word in item.lower() for word in HAIR_WORDS) for item in one_sided) and design.accessories:
        update["accessories"] = ""
    return design.model_copy(update=update) if update else design


def _design(run_dir, client, detector, config, log, audio_uri, listen_attempts, analysis, status) -> CharacterFile:
    audio_path = run_dir / AUDIO_FILE
    started = time.monotonic()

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
        status.listening("the whole song" if excerpt is None else "an excerpt of the song")
    else:
        log(f"Listening with {config.listen.model} ...")
        status.listening("the song")
    step = time.monotonic()
    person = config.coach.person or draw_person()
    log(f"Coach: {person}")
    spec = listen_and_design(client, config.listen, audio_uri, profile,
                             max_attempts=listen_attempts, excerpt_note=excerpt_note, person=person)
    log(f"Heard: {spec.heard.genre}, {spec.heard.era}; coach: {spec.character.summary} "
        f"({time.monotonic() - step:.1f} s)")

    # Step 3: image prompt
    design = spec.character
    prompt = image_prompt(design, config.framing.pose)
    prompts: dict[Path, tuple[str, object]] = {}  # candidate -> the prompt and design it was made from

    # Steps 4 + 5: generate a round of candidates and check all of them. Of the ones
    # that pass, keep the one closest to the neutral stance; if none pass, try another round.
    candidates_dir = run_dir / CANDIDATES_DIR
    if candidates_dir.exists():
        shutil.rmtree(candidates_dir)
    scored: list[tuple[Candidate, Assessment]] = []
    best: tuple[Candidate, Assessment] | None = None
    for round_index in range(config.image.max_rounds):
        log(f"Generating {config.image.num_candidates} image(s) with {config.image.endpoint}, "
            f"round {round_index + 1} ...")
        step = time.monotonic()
        status.generating(round_index, config.image.num_candidates)
        candidates = generate_candidates(client, config.image, prompt, candidates_dir, round_index)
        round_scored = []
        for index, candidate in enumerate(candidates):
            prompts[candidate.path] = (prompt, design)
            status.checking(round_index, index, len(candidates), sum(a.checks.passed for _, a in round_scored))
            assessment = assess_image(candidate.path, detector, config.checks)
            if assessment.checks.passed and config.symmetry.enabled:
                # Step 5b: one-sided details would jump sides in mirrored moves (symmetry.py)
                verdict = judge_symmetry(client, config.symmetry, candidate.path)
                assessment.checks.symmetric_look = verdict.symmetric
                assessment.one_sided, assessment.symmetry_checked = verdict.one_sided, verdict.checked
                if verdict.one_sided:
                    log(f"  {candidate.path.name} is one-sided: {'; '.join(verdict.one_sided)}")
                elif not verdict.checked:
                    log(f"  symmetry not checked ({verdict.error})")
            round_scored.append((candidate, assessment))
        scored.extend(round_scored)
        passing = [pair for pair in round_scored if pair[1].checks.passed]
        status.round_checked(round_index, len(round_scored), len(passing))
        log(f"  {len(passing)} of {len(round_scored)} passed the checks ({time.monotonic() - step:.1f} s)")
        if passing:
            best = max(passing, key=lambda pair: pair[1].stance)
            break
        safer = safer_design(design, [item for _, a in round_scored for item in a.one_sided])
        if safer is not design and round_index + 1 < config.image.max_rounds:
            log(f"  next image: hair {safer.hair!r}, accessories {safer.accessories or 'none'!r}")
            design = safer
            prompt = image_prompt(design, config.framing.pose)

    warnings: list[str] = []
    if best is None:
        best = max(scored, key=lambda pair: pair[1].rank)
        failed = [name for name, ok in best[1].checks.model_dump().items() if not ok]
        warnings.append(f"no candidate passed every image check; kept the best one (failed: {', '.join(failed)})")
        log("Warning: " + warnings[-1])

    status.saving()
    chosen, assessment = best
    checks = assessment.checks
    prompt, design = prompts[chosen.path]
    log(f"Kept {chosen.path.name} (stance {assessment.stance:.2f})")
    shutil.copyfile(chosen.path, run_dir / COACH_FILE)
    (candidates_dir / "scores.json").write_text(
        json.dumps(
            {
                c.path.name: {
                    **a.checks.model_dump(),
                    "stance": round(a.stance, 3),
                    "one_sided": a.one_sided,
                    "symmetry_checked": a.symmetry_checked,
                    "stance_parts": {k: round(v, 3) for k, v in a.stance_parts.items()},
                    "chosen": c is chosen,
                }
                for c, a in scored
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # Step 6: character.json
    character = CharacterFile(
        song=SongRef(slug=analysis.song.slug, sha256=analysis.song.sha256),
        heard=spec.heard,
        character=design,
        image=ImageInfo(
            file=COACH_FILE,
            prompt=prompt,
            model=config.image.endpoint,
            seed=chosen.seed,
            checks=checks,
        ),
        appearance_prompt=appearance_prompt(design),
        warnings=warnings,
        provenance=Provenance(audio_model=config.listen.model, analysis_schema=analysis.schema_version),
    )
    (run_dir / CHARACTER_FILE).write_text(character.model_dump_json(indent=2), encoding="utf-8")
    status.done("Coach ready, but no image passed every check" if warnings else None)
    log(f"Wrote {run_dir / COACH_FILE} and {run_dir / CHARACTER_FILE} (total {time.monotonic() - started:.1f} s)")
    return character
