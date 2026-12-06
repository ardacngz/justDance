# analysis/ (Arda)

Song -> beat grid (`analysis.json`) for Team 2. Plan and output format: [PLAN.md](PLAN.md).

## Setup

```bash
brew install ffmpeg python@3.11
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r analysis/requirements.txt
```

## Step 1: normalize the audio

Turns any song file into the reference WAV that every later step uses.

> **Input:** a song file (MP3, WAV, or any file with an audio track)
>
> **Output:** `output/<song-slug>/input.wav`, 44.1 kHz, stereo, 16-bit PCM

```bash
python -m analysis normalize songs/my-song.mp3             # -> output/my-song/input.wav
python -m analysis normalize songs/my-song.mp3 --out DIR   # -> DIR/input.wav
```

It prints the duration, format and sha256, and warns if the duration differs
from the original's by more than 50 ms. Re-running gives a byte-identical file.

## Tests

```bash
python -m pytest analysis
```

Tests generate their own audio; no song files are needed.
