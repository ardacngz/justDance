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

## Step 2: beats, downbeats and tempo

> **Input:** `output/<song-slug>/input.wav` (the command runs step 1 first)
>
> **Output:** `output/<song-slug>/beats.json` (beat times, downbeat times, BPM,
> meter, warnings) and `output/<song-slug>/debug_clicks.wav`

```bash
python -m analysis beats songs/my-song.mp3
```

**Listen to `debug_clicks.wav`**: high click on every downbeat, low click on the
other beats. If the clicks drift off the music or the high click isn't on the
"1", the beats are wrong.

How it works:

1. [Beat This!](https://github.com/CPJKU/beat_this) finds beats and downbeats.
   The model checkpoint (`final0`) downloads to `~/.cache/torch/hub/` on first
   use.
2. Beats in silence before the music starts or after it ends are dropped.
3. **Onset snapping:** Beat This! works on a 20 ms grid and on our tests was
   up to ~35 ms late, which is too much for ±1 video frame. Each beat is moved
   onto the strongest audio onset within 50 ms before / 20 ms after it. Beats
   with no clear onset are shifted by their neighbours' median correction.
   `--no-snap` turns this off for comparison.
4. Clean-up: spurious extra beats removed, missing beats filled in (listed in
   `interpolated_beats`), tempo and meter measured, warnings for non-4/4,
   unusual tempo, or unsteady tempo.

Accuracy on synthetic songs (in the tests): every beat within 10 ms of the truth,
15 ms in a drumless intro; every downbeat found. Not yet measured on real songs.

## Step 3: the grid (bars and 8-counts)

> **Input:** `beats.json` from step 2 (reused if it was made from the current
> `input.wav`; `--force` re-runs the beat tracker), song duration from step 1
>
> **Output:** `output/<song-slug>/grid.json` and an updated `debug_clicks.wav`

```bash
python -m analysis grid songs/my-song.mp3
```

`grid.json` numbers every beat:

```json
{ "index": 5, "time": 3.753, "bar": 1, "beat_in_bar": 1, "is_downbeat": true,
  "count8": 1, "count_in_8": 5, "interpolated": false }
```

and lists `bars` and `counts8` (each with `start_beat`, `end_beat` (exclusive),
`n_beats`, `start_time`, `end_time`), plus `grid_start_time` and
`grid_end_time` (last beat + one beat gap, capped at the song's end).

Rules:

- Each downbeat starts a bar; an 8-count is two bars starting on a downbeat.
- Beats before the first downbeat are the **pickup**: `bar: -1`, counted so the
  last one is beat 4 / count 8, in a short first count with `is_pickup: true`.
- The tracker's downbeats are checked as a pattern: missing ones are filled in,
  a lone one that disagrees with its neighbours is ignored, and the pattern is
  extended back to the start of the song.
- A real shift in the bar pattern (e.g. an inserted 2-beat bar) keeps that bar
  short, stands alone as its own count, and 8-counting restarts after it. A
  warning says where.
- An odd number of bars ends with a 4-beat count; a song ending mid-bar ends
  with a short bar and count (warning).

The checks in `check_grid` run before `grid.json` is written: beats strictly
increase, counts and bars cover every beat without gaps or overlaps, bars start
exactly on downbeats, and every count starts on a downbeat except the pickup.

In `debug_clicks.wav` an extra-high, longer click now marks the start of each
8-count.

## Tests

```bash
python -m pytest analysis              # everything (~10 s once the model is downloaded)
python -m pytest analysis -m "not model"   # skip the tests that run Beat This!
```

Tests generate their own audio; no song files are needed.
