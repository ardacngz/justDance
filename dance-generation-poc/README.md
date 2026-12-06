# dance-generation-poc

A small Python 3.11+ proof of concept for evaluating fal.ai MiniMax H3 Max video generation for timestamped dance prompts. This repository covers only video generation; music analysis and automatic choreography generation are out of scope.

## Setup

```bash
cd dance-generation-poc
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Add your key to .env as FAL_KEY=... (never commit the file)
```

Place a character image under `assets/characters/` and an MP3/WAV under `assets/audio/`. The image and audio are uploaded to fal storage only for a `--run` invocation.

## Experiments

Dry-run is the safe default in intent; explicitly select one mode. Dry-run does not upload files or make API calls.

```bash
python main.py --experiment 01 --dry-run
python main.py --experiment 01 --run
python main.py --experiment 02 --image assets/characters/dancer.png --run
python main.py --experiment 03 --image assets/characters/dancer.png --audio assets/audio/song.mp3 --run
python main.py --experiment 04 --image assets/characters/dancer.png --audio assets/audio/song.mp3 --run
```

`--duration`, `--resolution`, `--seed`, `--prompt-expansion`, and `--max-cost` configure a single invocation. Default duration is 6 seconds, resolution 768P, prompt expansion disabled, and estimated maximum cost $1.00. Seed is omitted unless provided. Image-to-video follows the input image canvas ratio; the endpoint does not accept `aspect_ratio`. Experiment 04 uses separate reference image/audio lists; never combine reference audio with `target_audio_url`.

Experiment 05 is not run by the CLI. Use `src.media_utils.extract_last_frame` to prepare the next clip's initial frame and `concatenate_videos` to join clips after separately reviewing each generation. FFmpeg must be installed. This experiment can incur one generation charge per clip.

## Costs

Video cost estimates use fal's published output rates: 480P $0.05/s, 768P $0.08/s, 1080P $0.16/s. A 6-second 768P clip is estimated at $0.48. Reference-to-video may add reference-token charges beyond the first 4,096 tokens, so the CLI's displayed estimate covers video output only and is a lower bound for that endpoint. Prices change; re-check the official [H3 Max model pricing](https://fal.ai/models/minimax/h3-max/text-to-video) before paid runs. The per-invocation `--max-cost` is a guard against estimated video cost; it cannot know final reference-token charges.

The CLI never retries failed generation requests automatically. It saves prompt, request, response, choreography and metadata with downloaded `video.mp4` under `outputs/<experiment>_<timestamp>/`. Credentials and uploaded media URLs are excluded from metadata. Do not share `request.json` without reviewing it because it contains transient uploaded media URLs.

## Limitations

Prompt timestamp instructions are requests to a generative model, not frame-accurate motion controls. `target_audio_url` pins/replaces the output soundtrack but does not guarantee that movement follows its beat. Reference audio is a distinct conditioning route. H3 Max currently documents outputs up to 15 seconds; consecutive generations may show identity, background, pose or motion discontinuities. Review each output using [EVALUATION.md](EVALUATION.md).

## Tests

```bash
pytest
```
