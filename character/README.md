# character/ (Ahmet)

One original coach per song, designed from the song itself. Plan: [PLAN.md](PLAN.md).

**Reads** `runs/<song-id>/analysis.json` and `input.wav` (from the analysis stage)
**Writes** `runs/<song-id>/coach.png` and `character.json` (for the video stage), plus every image tried in `coach_candidates/` with its check results in `scores.json`

## Run

```
python -m justdance.character songs/my-song.mp3                # uses runs/my-song-<hash>/
python -m justdance.character runs/my-song-<hash> --reroll     # make a new coach
```

Needs `FAL_KEY` in `.env` and `ffmpeg` installed. A coach is cached per song (by the song's sha256), so running again costs nothing unless you pass `--reroll`.

## Settings

Models, image size, candidates per round and check thresholds are in [`config/character.toml`](../config/character.toml). Change them there, not in the code.

Speed settings (defaults):

| Setting | Default | Why |
| --- | --- | --- |
| `listen.excerpt_seconds` | `30` | The audio LLM hears only the loudest ~30 s, aligned to 8-counts (by `counts8[].energy` when `analysis.json` has it, else measured from `input.wav`), and is told it is an excerpt. A 4-minute song goes from ~2.5 MB to ~0.3 MB of audio. Songs under 36 s are sent whole; `0` = always whole. |
| `image.endpoint` | `fal-ai/flux/schnell` | 4 steps instead of flux/dev's 28; $0.003 vs $0.025 per megapixel. Set back to `fal-ai/flux/dev` if the images are not good enough. |
| `image.num_candidates` / `max_rounds` | `1` / `3` | One image at a time, stopping at the first that passes the checks; a single-image batch also gets a reproducible seed. Use `3` / `2` to choose the most neutral stance among several. |
| `image.num_inference_steps`, `image.acceleration` | unset | Optional, sent only when set. |

Each step prints how long it took, and the last line gives the total.

## Time limit and default coach

Designing a coach (listening, images, checks) has a time limit, `[limits]` in the config:

- **90 s** by default. Every finished design records its duration in `runs/coach_design_times.jsonl`; when the last designs (at least 3, up to 10) average more than 75% of 90 s, the limit becomes **120 s**. A design that ran out of time counts as taking the whole limit. `--time-limit SECONDS` overrides it for one run; `0` = no limit.
- Past the limit, the **default coach** (`assets/default_coach/coach.png` + `character.json`) is copied in as this song's coach, with a warning in `character.json`, and the design stops before its next fal call. A design that finishes late never overwrites it.
- The default coach is cached like any coach; `--reroll` tries to design a real one again.
- **Make the default coach** from any coach you like: `python -m justdance.character songs/my-song.mp3 --save-as-default`. Until one exists, the stage logs that there is no default and waits for the design to finish.

## Code

| File | Step |
| --- | --- |
| `justdance/character/analysis_view.py` | reads Arda's `analysis.json` (lenient: unknown fields ignored, extras optional) |
| `justdance/character/profile.py` | 1. music profile |
| `justdance/character/listen.py` | 2. audio LLM hears the song and designs the coach |
| `justdance/character/spec.py` | the LLM reply's format + validation |
| `justdance/character/prompt.py` | 3. image prompt: fixed framing + the song's look |
| `justdance/character/generate.py` | 4. candidate images |
| `justdance/character/checks.py` | 5. one person, full body, upright, plain background |
| `justdance/character/stage.py` | runs steps 1-6 with caching |
| `justdance/schemas/character.py` | 6. `character.json` format (the handoff to the video stage) |

## Tests

```
python -m pytest tests/character
```

The tests use a fake fal client and a fake pose detector, so they need no key and no network.
