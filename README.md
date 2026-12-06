# justDance

Turn a song into a Just Dance-style video of a dancer performing a solo routine. The song is the only input.

The currently implemented `choreograph` command consumes Team 1's beat analysis and exact source WAV, and writes a structured, beat-aligned movement plan. It does not generate a video prompt or video. See [choreography engine documentation](docs/choreography_generation.md).

```
python -m justdance song.mp3
```

## How it works

1. **Analyze the song** (`analysis/`): BPM, beats, 8-beat phrases and energy, with librosa → `analysis.json`
2. **Write the routine** (`manifest/`): an audio LLM (Gemini via fal's `openrouter/router/audio`) picks moves from the move dictionary for each phrase → `manifest.json`
3. **Render the moves** (`video/`): one clip per manifest entry on fal, every clip starting from the same "coach" dancer image → `clips/`
4. **Assemble** (`assembly/`): ffmpeg joins the clips and lays the original song over them → `just_dance.mp4`

The routine only uses moves from the dictionary in `moves/moves.json`. Hand-written examples of every shared file are in `examples/`.

## Team

| Stage | Folder | Owner |
| --- | --- | --- |
| Audio analysis | `analysis/` | Arda |
| Move dictionary | `moves/` | Sude |
| Manifest generator + validator | `manifest/` | İrem |
| Character (coach) per song | `character/` | Ahmet |
| Video generation | `video/` | Tuna |
| Assembly, integration, lead | `assembly/`, `justdance/` | Ahmet |

Full plan: [docs/PLAN.md](docs/PLAN.md)

## Setup

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then put your FAL_KEY in .env
```

You also need `ffmpeg` installed.

## Working rules

- Work on a branch, open a pull request, and get one teammate's review before merging into `main`.
- Changing a shared file format needs everyone's agreement; update `examples/` in the same pull request.
- Keep `FAL_KEY` in `.env` only, never in a commit.

## Beat-aligned choreography

Use Team 1's `runs/<song_slug>/analysis.json` and matching, unmodified `input.wav`:

```bash
python -m justdance choreograph runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --difficulty easy --seed 42
```

The command validates the WAV SHA256, PCM format, sample rate and duration before writing structured choreography, a timeline, a text summary and a structural evaluation report. Add `--debug` to create a separate click-track diagnostic WAV. A synthetic example can be recreated with `python -m tests.choreography.create_synthetic_run` and generated with the same CLI command under `runs/synthetic-demo/`.
