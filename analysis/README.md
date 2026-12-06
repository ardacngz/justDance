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

Runs steps 1–5 plus the extras (loudness, pauses) and writes `output/<song-slug>/analysis.json`, the file Team 2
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

## Step 4: write and validate `analysis.json`

> **Input:** results of steps 1–3
>
> **Output:** `output/<song-slug>/analysis.json`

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
  "energy_curve": { "hop_s", "db_at_0", "db_at_1", "mix": [ … ] },   // 1.1, see Extra 1
  "pauses": [ { "start_beat", "end_beat", "n_beats", "start_time", "end_time",
                "kind", "level_db" } ],                               // 1.2, see Extra 4
  // 1.3: beats[].instruments = { "drums": 0.8, "bass": 0.6, … } and
  //      provenance.stems, see Extra 5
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
> **Output:** `output/<song-slug>/debug_clicks.wav` and
> `output/<song-slug>/analysis_debug.png` (both written by `analyze`)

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

## Extra 1: loudness per beat and 8-count (schema 1.1)

> **Input:** `input.wav`, the beat grid
>
> **Output (in `analysis.json`):** `beats[].energy`, `counts8[].energy` (0–1)
> and `energy_curve` (20 values per second)

Runs as part of `analyze`. It gives Team 2 a "big move vs small move" signal per
8-count (the coach stage already reads `counts8[].energy`).

- Loudness = mean power of the samples in each beat (until the next beat) or
  8-count, in dB. Computed exactly from the samples, not from framed RMS:
  46 ms frames let a loud beat bleed into the quiet beat before it.
- **Scaled per song:** the 5th percentile of the beats' loudness → 0, the 95th
  → 1, clipped. So 1 means "as loud as this file gets". `energy_curve.db_at_0`
  and `db_at_1` give the dBFS behind 0 and 1, for comparing songs. A clip and
  the full song it comes from score differently (tralala's loud middle is
  0.86–0.97 in the full song, 0.57–0.82 in the 10 s clip).
- If the whole song has under 1 dB of range, every value is 0.5.
- `energy_curve.mix[k]` covers `[k × 0.05 s, (k + 1) × 0.05 s)` from the start
  of the file (not the grid), for plots.
- The debug plot gets a loudness panel: blue steps per 8-count over the
  50 ms curve.

On tralala: fade-in 0.14, intro 0.65–0.79, main part 0.80–0.98, outro
0.29–0.36, fade-out 0. The song is mastered loud, so loudness alone separates
intro, outro and breaks but not verse from chorus.

Schema 1.1 only adds optional fields: 1.0 files still load, and readers that
ignore unknown fields (like the coach stage's) keep working. Energy must be set
on all beats/8-counts or none.

## Extra 4: pauses (schema 1.2)

> **Input:** the loudness curve from Extra 1 (dBFS every 50 ms), the beat grid
>
> **Output (in `analysis.json`):** `pauses[]`, each with `start_beat`,
> `end_beat` (exclusive), `n_beats`, `start_time`, `end_time`, `kind`,
> `level_db`

Runs as part of `analyze`. A pause is where the full mix stays below
**−40 dBFS for at least one beat**: a place for a freeze or a held pose.

- Found on the 50 ms curve, so a stop that starts mid-beat is still found,
  then snapped **inward** to the beats it fully covers (within 60 ms): every beat
  in a pause is silent. Snapping to the nearest beat turned the short gaps
  between staccato hits in tralala's outro into one-beat "pauses" that
  contained the hits.
- At least 1 beat and at least ¾ of a typical beat long, so a beat cut short at
  the end of a clip doesn't count.
- Only inside the grid: silence before the first beat or after the grid ends
  is the lead-in / tail, not a pause.
- A pause may run to the end of the grid; then `end_beat` = number of beats and
  `end_time` = `tempo.grid_end_time`.
- `pauses: null` = not analysed (older files), `[]` = analysed, none found.
- `kind` is `"silence"`, or `"drum_break"` when stems are available (Extra 5):
  at least 8 beats (2 bars) where the drums are silent but the mix is not.
- The debug plot marks pauses with gray hatching and a `pause (N)` label.

On tralala: one pause, the last 4 beats of the fade-out (217.26–219.14 s,
−50.7 dBFS). The main part has no silence of 0.25 s or more. The 10 s clip has
none.

## Extra 5: stems and instrument activity (schema 1.3)

> **Input:** `input.wav`, the beat grid, and stems from one of the sources below
>
> **Output:** `output/<song-slug>/stems/<stem>.wav` (aligned with `input.wav`)
> and, in `analysis.json`, `beats[].instruments` (0–1 per stem) and
> `provenance.stems`; drum breaks in `pauses`

Where the stems come from:

| Command | Stems | Calls fal? |
| --- | --- | --- |
| `analyze` | earlier cached fal result for this exact `input.wav`, if any | no |
| `analyze --stems-dir DIR` | WAVs already on disk: `DIR/<stem>.wav` (any of vocals, drums, bass, guitar, piano, other) | no |
| `analyze --stems --dry-run` | none; prints and logs the estimated cost | no |
| `analyze --stems` | `fal-ai/demucs` (`htdemucs_6s`, all 6 stems, WAV), needs `FAL_KEY` in `.env` | **yes, paid** (~$0.0007/s, $0.16 for tralala) |

- The fal call is cached in `stems/manifest.json` by a hash of `input.wav` and
  the parameters, so a song is paid for once. Every call (and dry run) is
  logged to `output/<song-slug>/costs.jsonl` with its estimated cost.
- Parameters are from the model page
  (`https://fal.ai/models/fal-ai/demucs/llms.txt`). The song is sent as a
  320 kbps MP3 data URI (a WAV would be ~4x larger), using the same plain-HTTP
  pattern as the coach stage's fal client. **Not yet run against real fal**:
  whether `fal-ai/demucs` accepts a data URI for `audio_url` is unverified.
- Stems from any source are re-aligned to `input.wav` by cross-correlation
  (up to ±100 ms), because MP3 decoders can shift audio by a few ms.
- **Instrument levels:** each stem is measured per beat (stopping 30 ms before
  the next beat, so the next hit doesn't leak in) and scaled to its own loud
  level: 0 = 30 dB below its 95th percentile, 1 = that percentile. Demucs
  leaks a little of every instrument into every stem, so a stem that never
  gets above −45 dBFS is absent (all 0), and levels under 0.1 are 0.
- The debug plot gets an instruments panel: one row per stem, white = silent,
  dark blue = at its loudest.
- Tests never reach fal: they use a fake client, and creating the real client
  inside a test fails.

## Tests

```bash
python -m pytest analysis              # everything (~10 s once the model is downloaded)
python -m pytest analysis -m "not model"   # skip the tests that run Beat This!
```

Tests generate their own audio; no song files are needed.
