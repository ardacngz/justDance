# justDance

Turn a song into a Just Dance-style video of a dancer performing a solo routine. The song is the only input.

## How it works

1. **Analyze the song** (`analysis/`): BPM, beats, 8-beat phrases and energy, with librosa → `analysis.json`
2. **Choreograph the routine** (`python -m justdance choreograph` / `refine`, code in `src/justdance/choreography/`): a beat-aligned planner picks moves from the dictionary for each phrase, optionally refined by Gemini on fal → `choreography.json`
3. **Design the coach** (`character/`): listen to the song, design an original coach and generate/check its reference image → `coach.png`, `character.json`
4. **Render the moves** (`video/`): one clip per move on fal, every clip starting from the coach image → `clips/`
5. **Assemble** (`assembly/`): ffmpeg joins the clips and lays the original song over them → `just_dance.mp4`

Every stage saves its files under `runs/<song-id>/`, one folder per song, with one `renders/<render-id>/` folder per trim: see [docs/STORAGE.md](docs/STORAGE.md).

```bash
python -m analysis analyze songs/my-song.mp3          # writes runs/<song-id>/
python -m justdance character runs/<song-id>
```

The character stage uses fal.ai and image candidates can incur charges. `--reroll` bypasses its cache. Do not use that command as part of a dry-run.

The routine only uses moves from the dictionary in the root `moves.json`. Hand-written examples of every shared file are in `examples/`.

## Website

```
python -m web    # http://localhost:8000
```

Upload an MP3, trim it with the handles, and start a render. See [web/README.md](web/README.md).

## Team

| Stage | Folder | Owner |
| --- | --- | --- |
| Audio analysis | `analysis/` | Arda |
| Move dictionary | `moves.json` | Sude |
| Routine (choreography) generator + validator | `routine/`, `src/justdance/choreography/` | İrem |
| Character (coach) per song | `character/` | Ahmet |
| Video generation | `video/` | Tuna |
| Assembly, integration, lead | `assembly/`, `justdance/` | Ahmet |

Full plan: [docs/PLAN.md](docs/PLAN.md)

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Configure `FAL_KEY` in the ignored `.env`. By default, choreography refinement uses fal.ai's OpenRouter-backed Gemini endpoints (`openrouter/router` for text and `openrouter/router/audio` for audio), so no Google `GEMINI_API_KEY` is required. `FAL_GEMINI_MODEL` defaults to `google/gemini-3.8-flash`; fal reports per-request usage cost. Set `GEMINI_PROVIDER=google` and `GEMINI_API_KEY` only if you want direct Google Gemini access; `GEMINI_MODEL` then defaults to `gemini-3.5-flash-lite`. Never commit or print keys.

## Deterministic choreography baseline

```bash
python -m justdance choreograph runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --difficulty easy --seed 42
```

The command validates the WAV SHA256, PCM format, sample rate and duration. It uses the shared root `moves.json` as the movement source; current canonical moves all last 8 counts. Difficulty is a documented local heuristic because the shared schema has no difficulty field. Unsupported partial phrases are held neutrally rather than shortening a move.

## Gemini choreography refinement

Text mode uses analysis, the canonical semantic move catalog and the deterministic baseline:

```bash
python -m justdance refine runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --mode llm-text --difficulty easy --seed 42
```

Audio mode includes the same inputs plus the unchanged WAV (maximum 30 seconds):

```bash
python -m justdance refine runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --mode llm-audio --difficulty easy --seed 42
```

Refinement is a dry-run by default. Add `--run` to submit one Gemini request. The model may propose canonical move IDs and beat spans only; all timestamps and action descriptions are rebuilt and validated locally.

## Strategy comparison

Prepare a new, non-overwriting comparison directory without model calls:

```bash
python -m justdance compare runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --difficulty easy --seed 42
```

This shares one initial choreography and seed across Rule-based, Gemini Text and Gemini Audio, then writes `comparison.md` with movements, beat spans, transitions, repetitions, reasoning, latency and token-based cost estimates when available. Add `--run` to submit exactly one request for each Gemini mode. Result folders are timestamped and git-ignored to avoid overwrites and accidental commits of private experiment data.

## Limitations

The movement library currently defines 8-count moves and lacks supporting-foot, body-orientation, beat-level-action and spatial-displacement metadata. The engine cannot validate those properties. Structural validation does not prove subjective musicality, biomechanical feasibility or future video reproducibility. The character stage generates an image for a neutral full-body coach; it does not edit existing images in-place.

See [docs/choreography_generation.md](docs/choreography_generation.md), [character/README.md](character/README.md), and [analysis/README.md](analysis/README.md) for stage details.
