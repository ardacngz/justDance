# justDance

Turn a song into a Just Dance-style video of a dancer performing a solo routine. The song is the only input.

```
python -m justdance song.mp3
```

## How it works

1. **Analyze the song** (`analysis/`): BPM, beats, 8-beat phrases and energy, with librosa → `analysis.json`
2. **Write the routine** (`routine/`): an audio LLM (Gemini via fal's `openrouter/router/audio`) picks moves from the move dictionary for each phrase → `routine.json`
3. **Render the moves** (`video/`): one clip per routine entry on fal, every clip starting from the same "coach" dancer image → `clips/`
4. **Assemble** (`assembly/`): ffmpeg joins the clips and lays the original song over them → `just_dance.mp4`

Every stage saves its files under `runs/<song-id>/`, one folder per song, with one `renders/<render-id>/` folder per trim: see [docs/STORAGE.md](docs/STORAGE.md).

The routine only uses moves from the dictionary in `moves/moves.json`. Hand-written examples of every shared file are in `examples/`.

## Website

```
python -m web    # http://localhost:8000
```

Upload an MP3, trim it with the handles, and start a render. See [web/README.md](web/README.md).

## Team

| Stage | Folder | Owner |
| --- | --- | --- |
| Audio analysis | `analysis/` | Arda |
| Move dictionary | `moves/` | Sude |
| Routine generator + validator | `routine/` | İrem |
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
