# character/ (Ahmet)

One original coach per song, designed from the song itself. Plan: [PLAN.md](PLAN.md).

**Each song gets its own coach** (`[coach] mode = "design"` in `config/character.toml`). The website runs `python -m justdance.character runs/<song-id>` in the background as soon as the analysis finishes (log in `coach.log`), replaces a default coach a song had before, and makes renders wait for the coach before the video step. If the design fails, the song falls back to the default coach and the page says why. Set `mode = "default"` to give every song the fixed coach in `assets/coach/` instead (no fal calls); `--design` designs one anyway. An existing coach in the song's folder is kept unless you pass `--reroll`.

**Reads** `runs/<song-id>/analysis.json` and `input.wav` (from the analysis stage)
**Writes** `runs/<song-id>/coach.png` and `character.json` (for the video stage), plus every image tried in `coach_candidates/` with its check results in `scores.json`. While it works it keeps `coach_status.json` up to date (step, message, progress 0–1, image round, candidates checked and passed, error), which the website shows under "Design the coach"; format in `justdance/character/status.py`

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

## Symmetric coach

Left/right moves are made by mirroring the video, so the coach must look the same mirrored: no hair over one shoulder, no band on one wrist, no logo.

- **Design rules** (`listen.py`): hair up and centred or short (image models drape long ponytails and braids over a shoulder), accessories only in pairs or centred, no logos or one-sided prints.
- **Image prompt** (`prompt.py`): the framing comes first, because flux/schnell reads only about 256 tokens. The symmetry is described in details ("nothing over the shoulders", "the same jewellery on both wrists"): the words "symmetric" or "mirror" make flux draw two or three copies of the person.
- **Check** (`symmetry.py`): a vision model (`openrouter/router/vision`, Gemini) lists the one-sided details of each image that passed the pose checks, about $0.01 and 5-15 s per image. If it finds any, the next round changes the hair to a centred bun or drops the accessories. The findings are in `coach_candidates/scores.json` (`one_sided`). If the model can't be reached, the image counts as unchecked rather than failing. Turn the check off with `[symmetry] enabled = false`.

In 4 test designs for one song after these changes, 3 passed on the first image. In the fourth, two images failed the pose checks and the third had different bracelets on each wrist, which is why `max_rounds` is now 4.
