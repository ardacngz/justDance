# justDance — context for Claude Code

Read this first. It is the handoff from the planning chat where this repo was set up, so a new session can continue without re-explaining.

## The project

A 5-person student team builds a pipeline that turns **a song (the only input)** into a **Just Dance-style video**: one original dancer ("coach") performing a solo routine on the beat.

Pipeline:

1. **Audio analysis** → beat grid (`analysis.json`) + normalized `input.wav`
2. **Coach** → one original character per song that fits the music (`coach.png`, `character.json`)
3. **Routine** → an LLM picks moves from a fixed move dictionary for each 8-count (`routine.json`)
4. **Video** → one clip per move on fal.ai, every clip starting from the coach image
5. **Assembly** → ffmpeg joins the clips and lays the original song back over them

All generation runs on **fal.ai** (`FAL_KEY` in `.env`, never committed). The team chose fal; prefer its models and endpoints.

## Team and ownership

| Person | Owns | Folder | Status |
| --- | --- | --- | --- |
| Arda | Audio analysis | `analysis/` | Plan in `analysis/PLAN.md` (stage 1 = beat grid only). No code yet. |
| Sude | Move dictionary | `moves.json` (repo root) | 100 moves, v0.3. Supersedes the 7-move starter in `moves/moves.json`. |
| İrem | Routine generator + validator | `routine/` | Starter validator in `routine/validate.py` (written for the old starter format). |
| Tuna | Video generation | `video/` | Not started. |
| Ahmet (user) | Coach stage, assembly, integration, team lead | `character/`, `assembly/`, `justdance/` | Coach stage implemented in PR #3 (not merged). |

The user of this repo is usually **Ahmet**, the team lead. He prefers short, direct answers and wants things implemented, not just planned.

## Working rules

- Branch → pull request → one teammate's review → merge to `main`. Don't commit to `main` directly.
- Changing a file format that another stage reads needs the team's agreement.
- Keep secrets out of commits. `runs/` and `models/` are git-ignored.
- In PR descriptions and comments, write teammates' plain names (Arda, Sude…). Their GitHub logins are not known, and `@Name` would notify strangers.

## Key files

| Path | What |
| --- | --- |
| `docs/PLAN.md` | Original team plan (roles, formats, 3-week timeline). Partly outdated: tango was dropped, song is the only input, Sude's dictionary replaced the starter. |
| `analysis/PLAN.md` | Arda's stage plan, including the exact `analysis.json` format (beats, bars, `counts8`, optional extras: energy, sections, accents, instruments). |
| `character/PLAN.md` | Coach stage plan. |
| `moves.json` | Sude's dictionary: conventions (8-count clips: 7 beats of move + 1 held beat; tempo comes from the song's `analysis.json`, and `motion_prompt` has `{bpm}`/`{beat_seconds}`… placeholders to fill per song), style block, video prompt template, 100 moves with `motion_prompt`, `start_pose`/`end_pose`, `reference_image` (standing/seated), `generation.mode` (generate / flip / generate_and_flip). |
| `config/character.toml` | Coach stage settings: models, image size, candidates, check thresholds (on the PR #3 branch). |

## Coach stage (PR #3, branch `character-impl`)

`python -m justdance.character <song file | runs/<slug>> [--reroll] [--design]`

**Coach mode (current setting: design):** `config/character.toml` `[coach] mode = "design"` designs a coach per song with the steps below; the website starts it right after the analysis and renders wait for it before the video step (a failed design falls back to the default coach). `mode = "default"` copies the fixed, symmetric coach from `assets/coach/` instead (no fal calls; `justdance/character/default.py`).

Reads `runs/<slug>/analysis.json` + `input.wav`, writes `runs/<slug>/coach.png`, `character.json`, `coach_candidates/` (+ `scores.json`).

Steps: music profile from `analysis.json` (lenient reader `justdance/character/analysis_view.py`, extras optional) → one Gemini audio call via fal `openrouter/router/audio` (only the loudest ~30 s, aligned to 8-counts, sent as a mono MP3 data URI; one retry on invalid JSON) → image prompt = fixed framing first (flux/schnell reads only ~256 tokens) + the song's look (no preset characters) → candidates from `fal-ai/flux/schnell`, one at a time (was 3 per round from flux/dev; see the speed table in `character/README.md`) → checks with mediapipe pose (one person, full body, upright/facing camera) + background edge density + the symmetry check → first passing image, else another round (up to 4), else best + warning. Cached by song sha256.

Tests: `python -m pytest tests/character` (35 tests, fake fal client + fake pose detector; no key or network needed). Needs Python 3.11+.

**Never run against real fal yet.** The planning environment had no network. First real run, with a real song and the test analysis file:

```
mkdir -p runs/test-song
ffmpeg -i <song.mp3> -ar 44100 -ac 2 runs/test-song/input.wav
cp tests/character/fixtures/analysis_stage1.json runs/test-song/analysis.json
python -m justdance.character runs/test-song
```

The mediapipe pose model downloads to `models/` on first run.

## Next for the coach stage (from Sude's `moves.json`, not yet done)

1. **Pose name:** her standing pose is `standing_neutral` (described as "feet hip-width apart, arms relaxed at her sides, facing the camera"). Config and `prompt.py` still use `neutral_stand`. Read pose descriptions from `moves.json` `conventions.neutral_poses` instead of hard-coding them.
2. **Seated reference image:** 64 of 100 moves start from `seated_neutral` (sitting upright on a plain stool). The coach stage must output **two** images of the same character: standing and seated. Plan: generate standing, then make the seated one with an image-edit model (her `fal_defaults.image_edit_model`), and check it with its own pose rules (seated, full body, stool visible).
3. **Symmetry:** done. Left/right moves are made by mirroring video, so the coach must look the same mirrored. The design rules ask for it (hair up and centred, no long ponytails/braids, accessories only in pairs or centred, no logos); the image prompt describes it in details (the words "symmetric"/"mirror" make flux draw copies of the person); a vision check (`justdance/character/symmetry.py`, fal `openrouter/router/vision`, about $0.01 per image) lists one-sided details of each image that passed the pose checks, and the next round changes the hair to a centred bun or drops the accessories (`safer_design` in `stage.py`). `[symmetry] enabled` in the config.
4. **Output paths:** her `style.reference_images` expects `assets/avatar_standing.png` and `assets/avatar_seated.png`. Agree with Sude and Tuna on per-song paths (e.g. `runs/<slug>/avatar_standing.png`).
5. **Open team decision:** her style block assumes **one fixed female avatar**; the coach stage makes **a new coach per song**. Decide which. If per song, the coach stage should fill `style.avatar` and `style.outfit` per run.
6. **Timing conventions:** done in v0.3. `moves.json` is not tied to any song: no fixed BPM, and `motion_prompt` timing uses placeholders filled from `analysis.json`. Keep it that way; the program must work for any song.

## Other open items

- Storage: every stage saves under `runs/<song-id>/` (slug + first 8 hex of the file's sha256), one `renders/<render-id>/` per trim. Helpers in `justdance/runs.py`, layout in `docs/STORAGE.md`. Analysis and coach use it; routine, video and assembly should too.
- Website: `python -m web` (stdlib server in `web/server.py`, page in `web/static/`). Uploads to `runs/<song-id>/source.mp3`, runs the analysis in the background, trims on 8-counts, writes `render.json`. Routine/video/assembly must update their `render.json` stage entries for the progress screen.
- Image size: `landscape_16_9` by default; Sude's defaults mention 768p video. Confirm with Tuna.
- `examples/` and `moves/moves.json` are the old starter formats; replace them once Arda's and Sude's formats settle.
- Render stages (website, per trim): `justdance/routine` (rule-based plan from `src/justdance/choreography` + one Gemini refinement on fal; falls back to the plan), `justdance/video` (one `minimax/h3-max/reference-to-video` call for the whole trim: coach.png + trimmed audio + timed prompt, about $0.05/s; same request as İrem's `scripts/run_example_video.py`), `justdance/assembly` (ffmpeg, song over the video → `just_dance.mp4`). The server runs them in order on Generate. This is one video per trim, not one clip per move as `docs/PLAN.md` planned; Tuna's per-move clips can replace `justdance/video` later.
- `justdance/__main__.py` is a stub; the full `python -m justdance song.mp3` pipeline is not wired up (the website is the way to run everything).
