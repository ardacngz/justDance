# justDance choreography POC

This repository contains a deterministic beat-aligned choreography planner and an optional Gemini choreography refinement stage. It consumes Team 1's `analysis.json`, its exact matching WAV, and the shared root `moves.json`. The output is structured movement choreography. This branch does not analyze audio, create video prompts, or generate videos.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `GEMINI_API_KEY` in `.env` only when you intend to run the Gemini refiner. `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`. Credentials are never written to output artifacts. The default `refine` command is a local dry-run; one model request is sent only with `--run`.

## Deterministic baseline

```bash
python -m justdance choreograph runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --difficulty easy --seed 42
```

The CLI validates the WAV SHA256, PCM encoding, sample rate and duration. The canonical movement library has 100 numeric-ID entries in `moves.json`. Its schema uses a single `counts` duration (currently 8 for every move), semantic definitions, neutral start/end poses and posture. No competing move definitions are maintained. Difficulty is a documented local heuristic because the shared file has no difficulty field. Physical support-foot and spatial transition claims are not made because those fields are absent.

## Gemini refinement

Text only (analysis, canonical semantic move catalog and baseline choreography):

```bash
python -m justdance refine runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --mode llm-text --difficulty easy --seed 42
```

Audio aware (same payload plus original WAV inline, unchanged):

```bash
python -m justdance refine runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --mode llm-audio --difficulty easy --seed 42
```

Both modes accept clips up to 30 seconds, `--model`, `--max-phrases`, `--library`, `--mapping`, `--output`, and `--max-output-tokens`. Add `--run` to submit exactly one request. The input WAV is checked against analysis metadata in either mode; only `llm-audio` sends its bytes to Gemini. No transcription step is performed.

Example explicit submission:

```bash
python -m justdance refine runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --mode llm-audio --difficulty easy --seed 42 --run
```

The refiner can select only canonical movement IDs. The program checks every phrase for exact beat coverage, allowed duration, difficulty, posture, source-grid timing and defined pose transitions. All timestamps and movement semantics are rebuilt locally. Invalid proposals are rejected and the deterministic baseline remains available. Library suggestions are recorded separately and never applied. The prompt is versioned at `prompts/choreography_refiner.txt`.

## Compare strategies on the same clip

Prepare a timestamped, non-overwriting comparison folder without sending Gemini requests:

```bash
python -m justdance compare runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --difficulty easy --seed 42
```

This saves the shared baseline, both sanitized request payloads, and a side-by-side `comparison.md` with beat ranges, movement transitions, repetitions, model rationale fields, latency and token-based cost estimates when available. To submit one Gemini Text and one Gemini Audio request using that same baseline, add `--run`. Each invocation gets a new folder under `runs/<song>/comparisons/`; those potentially private experiment outputs are git-ignored.

Outputs are written alongside the analysis by default: `choreography_baseline.json`, final `choreography.json`, `choreography_refinement_response.json`, metadata, timeline PNG and text summary. Dry-run writes only the deterministic baseline and describes the would-be request without contacting Gemini.

## Limitations

The shared move library currently defines only 8-count moves. A partial phrase becomes an explicit neutral hold. Its current `moves.json` does not define support foot, orientation, detailed beat actions or spatial displacement. Those aspects cannot be validated. Structural correctness is not proof of dance quality, physical feasibility, or that a future video model will reproduce the routine. Audio-aware model quality is subjective and must be evaluated by listening and human review.

See [docs/choreography_generation.md](docs/choreography_generation.md) for the architecture and evaluation boundaries.
