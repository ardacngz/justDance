# analysis/ (Arda)

Song -> beat grid (`analysis.json`) for Team 2. Plan and output format: [PLAN.md](PLAN.md).

## Setup

```bash
brew install ffmpeg python@3.11
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r analysis/requirements.txt
```

## Quick start

```bash
python -m analysis analyze songs/my-song.mp3
```

Runs steps 1–5 and writes `runs/<song-id>/analysis.json` (`<song-id>` is the song's slug plus the first 8 characters of the file's sha256, e.g. `my-song-3f9a2c1d`; see [docs/STORAGE.md](../docs/STORAGE.md)), the file Team 2
uses. To check it, listen to `debug_clicks.wav` and look at
`analysis_debug.png` in the same folder. The commands below run single steps,
for debugging.

For Team 2: the format is defined in [schema.py](schema.py) (JSON Schema:
[analysis.schema.json](analysis.schema.json)), and
[examples/analysis.example.json](examples/analysis.example.json) is a small
real output (8 bars at 118 BPM with a 1-beat pickup).

## Step 1: normalize the audio

Turns any song file into the reference WAV that every later step uses.

> **Input:** a song file (MP3, WAV, or any file with an audio track)
>
> **Output:** `runs/<song-id>/input.wav`, 44.1 kHz, stereo, 16-bit PCM

```bash
python -m analysis normalize songs/my-song.mp3             # -> runs/my-song-<hash>/input.wav
python -m analysis normalize songs/my-song.mp3 --out DIR   # -> DIR/input.wav
```

It prints the duration, format and sha256, and warns if the duration differs
from the original's by more than 50 ms. Re-running gives a byte-identical file.

## Step 2: beats, downbeats and tempo

> **Input:** `runs/<song-id>/input.wav` (the command runs step 1 first)
>
> **Output:** `runs/<song-id>/beats.json` (beat times, downbeat times, BPM,
> meter, warnings) and `runs/<song-id>/debug_clicks.wav`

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
3. **Timing correction:** Beat This! works on a 20 ms grid and on our tests was
   up to ~35 ms late, which is too much for ±1 video frame. For each beat, the
   strongest audio onset within 50 ms before / 20 ms after gives a candidate
   correction. Every beat gets the median correction of its 8 neighbours each
   side, and is snapped exactly onto its own onset only if that agrees with
   the neighbours within 5 ms. (Snapping every beat jittered by ±10% on a real
   song, where syncopated notes sit just before the beat.) `--no-snap` turns
   this off for comparison.
4. Clean-up: spurious extra beats removed (including one that splits a beat's
   gap in two), missing beats filled in (listed in
   `interpolated_beats`), tempo and meter measured, warnings for non-4/4,
   unusual tempo, or unsteady tempo.

Accuracy:

- Synthetic songs (in the tests): every beat within 15 ms of the truth, every
  downbeat found.
- `songs/tralala.mp3` (125 BPM, fixed tempo): in the main 3:10, beats sit
  within a median 2 ms of a perfect 125 BPM grid and all downbeats agree.
  **Known issue:** in the quiet outro (3:10–3:39) the tracker locks onto the
  off-beat, about half a beat early. A steady-tempo lock would fix this; not
  done yet.

## Step 3: the grid (bars and 8-counts)

> **Input:** `beats.json` from step 2 (reused if it was made from the current
> `input.wav`; `--force` re-runs the beat tracker), song duration from step 1
>
> **Output:** `runs/<song-id>/grid.json` and an updated `debug_clicks.wav`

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

## Step 4: write and validate `analysis.json`

> **Input:** results of steps 1–3
>
> **Output:** `runs/<song-id>/analysis.json`

```bash
python -m analysis analyze songs/my-song.mp3
```

```json
{
  "schema_version": "1.0",
  "song":  { "slug", "source", "sha256", "duration_s", "sample_rate" },
  "tempo": { "bpm", "meter", "median_ibi_s", "grid_start_time", "grid_end_time" },
  "beats":   [ { "index", "time", "bar", "beat_in_bar", "is_downbeat",
                 "count8", "count_in_8", "interpolated" } ],
  "bars":    [ { "index", "start_beat", "end_beat", "n_beats", "start_time", "end_time" } ],
  "counts8": [ { …same as bars…, "is_pickup" } ],
  "warnings": [ "…" ],
  "provenance": { "beat_tracker", "checkpoint", "beats_algorithm_version", "onset_snap" }
}
```

- Times in seconds, rounded to milliseconds. `end_beat` is exclusive.
- The file is validated against [schema.py](schema.py) before it is written:
  the grid checks from step 3, plus every span's times match its beats, every
  beat sits inside its bar and 8-count, the grid ends before the song does, and
  `bpm` = 60 / `median_ibi_s`. If anything fails, nothing is written.
- Team 2 can load it with full validation:
  `AnalysisFile.model_validate_json(Path("analysis.json").read_text())`.
- Versioning: new optional fields (sections, accents, energy, …) bump the minor
  version and old readers keep working (unknown fields are ignored). Anything
  else bumps the major version.
- `python -m analysis schema --write` regenerates
  [analysis.schema.json](analysis.schema.json); a test fails if it is out of date.

## Step 5: debug outputs

> **Input:** `input.wav` and `analysis.json`
>
> **Output:** `runs/<song-id>/debug_clicks.wav` and
> `runs/<song-id>/analysis_debug.png` (both written by `analyze`)

**`debug_clicks.wav`**: the song with a low click on every beat, a high click on
every downbeat and an extra-high, longer click at the start of every 8-count.
If the clicks drift off the music, or the high clicks aren't on the "1", the
analysis is wrong.

**`analysis_debug.png`**:

- Header: song, BPM, beats, bars, 8-counts, pickup, and all warnings.
- **Beat gaps** for the whole song: one dot per beat at its gap to the next
  beat, with the median as a dashed line. Dots far from the line mean extra,
  missing or shifted beats (▲ = off the scale). On tralala the steady main part
  and the unreliable outro after 3:10 are obvious at a glance.
- **Waveform** in 30-second rows (one row for short clips): thin gray lines =
  beats, thick blue = downbeats, dashed violet = filled-in beats, alternating
  blue shading = 8-counts (labelled `8c N`, with the beat count if short),
  orange = pickup, dotted line = grid end.

## Tests

```bash
python -m pytest analysis              # everything (~10 s once the model is downloaded)
python -m pytest analysis -m "not model"   # skip the tests that run Beat This!
```

Tests generate their own audio; no song files are needed.
