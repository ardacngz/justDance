# Choreography generation

## Data flow

`analysis.json + unchanged input.wav + moves.json → rule-based baseline → optional Gemini proposal → local reconstruction and validation → choreography.json`

The engine consumes Team 1's Pydantic analysis schema. The WAV is validated for SHA256, PCM details, sample rate and duration. Beat timestamps come directly from analysis; no constant-BPM timeline is synthesized. Gemini audio mode is restricted to 30 seconds and passes the unchanged WAV inline in one request. Text mode passes the same analysis, filtered semantic library catalog and baseline without audio.

## Canonical moves schema

The root `moves.json` is the only movement source. It contains numeric IDs, definitions, posture, start/end poses, `counts`, and generation/flip metadata. All current moves occupy 8 counts. Video-specific fields such as `motion_prompt`, `style`, and rendering defaults are excluded from the model payload. The engine does not edit the shared file. Local difficulty is derived from balance, fine finger control and high impact because no canonical difficulty field exists; the derivation and mapping preferences are in `assets/choreography/mapping_rules.json`.

Pose equality is the only available transition check. The library does not state supporting-foot, orientation or displacement data, so those properties are not claimed to be validated. Partial phrases use explicit neutral holds rather than truncating a canonical move.

## Refinement contract

The model response contains each phrase and its sequence of `{move_id, start_beat, end_beat, rationale}` items, optional library suggestions, and an overall rationale. It cannot supply timestamps, movement definitions, or actions. The local adapter verifies the response schema, exact phrase list, canonical ID, posture, difficulty, contiguous intervals, canonical duration, full phrase coverage, and cross-phrase pose transitions. It then reconstructs all semantic data and timestamps from `moves.json` and the source analysis. Suggestions remain advisory.

`llm-text` and `llm-audio` share the same structured output contract. The latter adds the exact source WAV as inline native audio; no transcription or upload is done. The call uses the Google GenAI SDK, low thinking, and a bounded output token limit. Run mode is opt-in via `--run`; the implementation does not retry failed model requests.

## Local evaluation

The JSON evaluation report includes beat coverage, gaps/overlaps, beat-grid timestamp error, pose transition violations, move frequency/diversity, motifs, configured difficulty and warnings. These are structural metrics only. Dance quality, musical appropriateness, learnability and video reproducibility require human review. Compare the baseline and refined timeline and listen to the source audio during evaluation.

## CLI

```bash
python -m justdance choreograph runs/song/analysis.json --audio runs/song/input.wav --difficulty easy --seed 42
python -m justdance refine runs/song/analysis.json --audio runs/song/input.wav --mode llm-text
python -m justdance refine runs/song/analysis.json --audio runs/song/input.wav --mode llm-audio --run
python -m justdance compare runs/song/analysis.json --audio runs/song/input.wav --difficulty easy --seed 42
```

Install `requirements.txt`; configure `FAL_KEY` and optional `FAL_GEMINI_MODEL` in the ignored `.env` file. Refinement defaults to fal.ai's OpenRouter-backed Gemini text/audio endpoints. For direct Google access, set `GEMINI_PROVIDER=google`, plus `GEMINI_API_KEY` and optional `GEMINI_MODEL`. The refiner dry-run does not make network requests. Keep input audio, credentials and generated outputs private.

The comparison command writes one uniquely timestamped directory per invocation and computes the baseline once. Both Gemini strategies receive the exact same baseline, seed, analysis, and canonical library. Dry-run prepares all strategy folders and a Markdown comparison without calling the model. Add `--run` to submit one request for each Gemini mode. Per-strategy request/response, choreography, metadata, failures, and the combined comparison are kept separate. fal-backed runs record fal/OpenRouter's reported request cost; direct Google runs estimate cost from returned token usage.
