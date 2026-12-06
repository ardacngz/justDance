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
