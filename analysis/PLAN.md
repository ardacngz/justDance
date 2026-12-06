# Team 1 — Audio Analysis Plan

Status: **draft for team review**

## Goal

Turn a song file into a beat grid that Team 2 can choreograph against.
Sync is the success metric, so stage 1 covers only what timing needs: beats,
downbeats, bars and 8-counts. Everything else is listed under
[Extras](#extras-later-stages) at the bottom.

## Stage 1 at a glance

| | |
|---|---|
| **Input** | One song file: MP3 or WAV |
| **Output for Team 2** | `runs/<song_slug>/analysis.json` and `runs/<song_slug>/input.wav` |
| **Output for us** | `debug_clicks.wav`, `analysis_debug.png` |
| **Command** | `justdance analyze <song file>` |
| **Scope limits** | 4/4 songs only, steady tempo, clear beat (pop / EDM). No stems, no fal calls, no paid APIs. |

```
song.mp3 / song.wav
   │
   ▼
[1] Normalize audio ──────────► input.wav
   │
   ▼
[2] Beats + downbeats ────────► beat times, downbeat times
   │
   ▼
[3] Grid (bars, 8-counts) ────► grid in memory
   │
   ▼
[4] Write + validate ─────────► analysis.json
   │
   ▼
[5] Debug outputs ────────────► debug_clicks.wav, analysis_debug.png
```

All files go in `runs/<song_slug>/`. Each step can be re-run on its own.

---

## Step 1 — Normalize the audio

**Tool:** `ffmpeg` (system install), called from Python with `subprocess`

> **Input:** the original song file (MP3 or WAV, any sample rate)
>
> **Output:** `runs/<song_slug>/input.wav`, 16-bit PCM, 44.1 kHz, stereo
> plus `song_slug` (from the file name) and the sha256 of `input.wav`

How:

```bash
ffmpeg -i song.mp3 -ar 44100 -ac 2 -c:a pcm_s16le runs/<song_slug>/input.wav
```

- Every timestamp we produce refers to this file. Team 2 adds this same file to
  the final video, so our timings and their audio can never drift apart.
- MP3s have a short decoder delay. Decoding once and reusing `input.wav`
  everywhere avoids an offset.
- **Do not** normalize loudness or trim silence. Both change timing or dynamics.

Check: the duration read with `soundfile` matches what `ffprobe` reports.

---

## Step 2 — Beats and downbeats

**Tool:** [Beat This!](https://github.com/CPJKU/beat_this) (`beat_this`, installed from
GitHub at a pinned commit), running on `torch` CPU

> **Input:** `input.wav`
>
> **Output:** two arrays of times in seconds: `beats` (every beat) and
> `downbeats` (the "1" of each bar, a subset of `beats`)

How:

```python
from beat_this.inference import File2Beats

f2b = File2Beats(checkpoint_path="final0", device="cpu", dbn=False)
beats, downbeats = f2b("runs/<song_slug>/input.wav")
```

(Confirm this call against the README of the commit we pin.)

Clean-up after tracking:

- **Tempo** = 60 / median gap between beats.
- **Meter** = most common number of beats between downbeats. If it is not 4,
  print a warning (stage 1 supports 4/4 only).
- **Missing beats:** where a gap is about twice the median, insert the missing
  beat and flag it `interpolated: true`.
- **Half / double tempo:** if tempo is outside 70–180 BPM, flag it for a human.
  Do not auto-correct.

---

## Step 3 — Grid: bars and 8-counts

**Tool:** our own code with `numpy` (`src/justdance/analysis/grid.py`)

> **Input:** `beats` and `downbeats` from step 2, song duration from step 1
>
> **Output:** for every beat: `bar`, `beat_in_bar`, `is_downbeat`, `count8`,
> `count_in_8`; lists of bars and 8-counts; `grid_start_time`, `grid_end_time`

Rules:

- Each downbeat starts a bar.
- Beats before the first downbeat are the **pickup**. They form one short phrase
  marked `is_pickup: true`.
- An 8-count is two bars and always starts on a downbeat.
- Beat *i* lasts from its own time until beat *i*+1 starts.
- `grid_end_time` = last beat + median gap between beats.

This is the most important code we write. It gets the most tests.

---

## Step 4 — Write and validate `analysis.json`

**Tool:** `pydantic` v2 models, shared with Team 2 in
`src/justdance/schemas/analysis.py`

> **Input:** results of steps 1–3
>
> **Output:** `runs/<song_slug>/analysis.json` (the handoff to Team 2)

Rules checked on every write. If one fails, the step fails and nothing is
handed over:

1. Beat times strictly increase.
2. Every beat has `bar`, `beat_in_bar`, `count8` and `count_in_8`.
3. Downbeats have `beat_in_bar = 1`.
4. 8-counts cover every beat, with no gaps or overlaps.
5. Every time is given both in seconds and as a beat index.

Times are rounded to 3 decimals (milliseconds).

Stage 1 file:

```json
{
  "schema_version": "1.0",
  "song": { "slug": "my-song", "sha256": "…", "duration_s": 213.47, "sample_rate": 44100 },
  "tempo": { "bpm": 124.0, "meter": 4, "median_ibi_s": 0.484,
             "grid_start_time": 0.512, "grid_end_time": 212.900 },
  "beats": [
    { "index": 0, "time": 0.512, "bar": 0, "beat_in_bar": 1, "is_downbeat": true,
      "count8": 0, "count_in_8": 1, "interpolated": false }
  ],
  "bars":    [ { "index": 0, "start_beat": 0, "n_beats": 4, "start_time": 0.512, "end_time": 2.447 } ],
  "counts8": [ { "index": 0, "start_beat": 0, "end_beat": 8, "start_time": 0.512, "end_time": 4.383,
                 "is_pickup": false } ],
  "warnings": [],
  "provenance": { "beats": "beat_this@<commit>", "checkpoint": "final0" }
}
```

Fields for later stages (`sections`, `accents`, `pauses`, `energy`,
`instruments`) are **optional** in the schema, so adding them later does not
break Team 2.

---

## Step 5 — Debug outputs

**Tools:** `librosa` (`librosa.clicks`), `soundfile`, `matplotlib`

> **Input:** `input.wav` and `analysis.json`
>
> **Output:** `debug_clicks.wav`: the song with a high click on every downbeat
> and a low click on every other beat
> `analysis_debug.png`: waveform with thin lines for beats, thick lines for
> downbeats, shaded 8-counts
> Terminal summary: BPM, number of bars, number of 8-counts, warnings

Listening to `debug_clicks.wav` is the fastest way to catch beat or downbeat
errors. Do it for every new song.

---

## Testing

**Tools:** `numpy` (fixture generator), `pytest`, `mir_eval`

| Test | Input | Output / pass condition |
|---|---|---|
| Synthetic click-track songs: steady tempo, slow tempo drift, pickup beat, off-beat hits | Generated WAV + known beat times | Beats within ±10 ms; grid matches the known answer exactly |
| Grid unit tests | Hand-written beat / downbeat arrays | Correct bars, 8-counts, pickup, `grid_end_time` |
| Schema tests | Valid and broken `analysis.json` files | Broken files are rejected with a clear error |
| Real-song accuracy | 5–10 songs, 30 s of beats hand-marked in Sonic Visualiser or Audacity | `mir_eval.beat.f_measure` report, re-run after any parameter change |

The synthetic songs and their `analysis.json` files are also what we hand Team 2
on day one, so they are not blocked waiting for us.

---

## Stage 1 is done when

- [ ] `justdance analyze <test song>` writes `analysis.json` and it passes validation
- [ ] In `debug_clicks.wav`, clicks land on every beat and downbeat clicks fall on the "1"
- [ ] Synthetic-song tests pass
- [ ] Team 2 has loaded the file and built a plan from it

## Setup

| Tool | Install |
|---|---|
| `uv` | `brew install uv` |
| `ffmpeg` | `brew install ffmpeg` |
| Python 3.11 | `uv python install 3.11` |
| Python packages | `typer`, `pydantic`, `numpy`, `scipy`, `soundfile`, `librosa`, `matplotlib`, `torch` (CPU), `beat_this` (git), `pytest`, `mir_eval` |

## Open questions for review

- Which song is our stage 1 test song?
- Is ±10 ms the right beat tolerance on synthetic songs?
- Are we fine refusing (warning only) on non-4/4 songs in stage 1?

---

## Extras (later stages)

Not needed for sync. Listed in the order we suggest adding them.

### Extra 1 — Loudness per beat and per 8-count (recommended next, ~half a day)

**Tool:** `librosa.feature.rms`, `librosa.amplitude_to_db`

> **Input:** `input.wav`, the beat grid
>
> **Output:** `beats[].energy` and `counts8[].energy` (0–1), plus
> `energy_curve` (20 values per second, for plotting)

Scale per song: 5th percentile → 0, 95th percentile → 1. Gives Team 2 a
"big move vs small move" signal without needing sections.

### Extra 2 — Sections

**Tool:** `allin1` (optional install: needs `natten` and `madmom` from GitHub,
which can be hard on Apple Silicon). Fallback: `librosa` segmentation
(beat-averaged chroma + MFCC, recurrence matrix, `librosa.segment.agglomerative`).

> **Input:** `input.wav`, the beat grid
>
> **Output:** `sections[]`: `label` (intro, verse, chorus, bridge, outro…),
> `start_beat`, `end_beat`, times, `mean_energy`

Snap boundaries to the nearest downbeat, preferring an 8-count start. Restart
8-count numbering at section starts. Mark a section as a "drop" when its energy
jumps sharply compared with the section before.

### Extra 3 — Accents

**Tool:** `librosa.onset.onset_strength`, `librosa.onset.onset_detect`; without
stems, run on the percussive part of the mix from `librosa.effects.hpss`

> **Input:** `input.wav` (or the drum stem once Extra 5 exists), the beat grid
>
> **Output:** `accents[]`: `time`, `strength` (0–1), `beat_pos`,
> `nearest_beat`, `subdivision` (`on_beat` / `eighth` / `sixteenth` / `off_grid`)

`beat_pos = i + (t − tᵢ) / (tᵢ₊₁ − tᵢ)`, rounded to the nearest quarter beat
within about 30 ms. Keep only strong onsets (for example the top 10%).

### Extra 4 — Pauses

**Tool:** RMS from Extra 1

> **Input:** loudness curve, the beat grid
>
> **Output:** `pauses[]`: `start_beat`, `end_beat`, times, `kind`
> (`silence`, later `drum_break`)

Silence = mix below about −40 dBFS for at least 1 beat. Drum breaks need stems.

### Extra 5 — Stems and instrument activity

**Tool:** `fal-client` calling `fal-ai/demucs` (`model: "htdemucs_6s"`,
`output_format: "wav"`; $0.0007 per second, about $0.15 per song). Needs a
`FAL_KEY`.

> **Input:** `input.wav`
>
> **Output:** `stems/{vocals,drums,bass,guitar,piano,other}.wav`, then
> `beats[].instruments` = per-beat level 0–1 for each stem

Unlocks drum-specific accents (kick / snare / hi-hat by frequency band), drum
break detection, and instrument activity for Team 2. Cache by input hash so
each song is paid for once.
