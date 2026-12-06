# Character (Coach) Plan

Owner: Ahmet · Status: **draft for team review**

## Goal

Create one original dancer ("coach") per song whose look fits that song, and hand the video stage one image to start every clip from. Every song gets its own coach, like the real Just Dance.

Nothing about the character is fixed in code: no list of preset characters, no genre-to-outfit table. The look comes from the song each time, so any song we feed in gets a coach that fits it. What *is* fixed is the framing (full body, facing camera, standing pose), because the video model needs that to animate the image.

## At a glance

| | |
|---|---|
| **Input** | `runs/<song_slug>/analysis.json` and `runs/<song_slug>/input.wav` from Arda's stage |
| **Output for Tuna** | `runs/<song_slug>/coach.png` and `runs/<song_slug>/character.json` |
| **Output for us** | `runs/<song_slug>/coach_candidates/` (all generated images + scores) |
| **Command** | `justdance character <song file>` |
| **Depends on** | Arda's stage 1 only. Gets better when his Extras 1, 2 and 5 land (energy, sections, instruments), but never needs them. |
| **Paid calls** | one audio LLM call + a few image generations per song, all on fal |

```
analysis.json + input.wav
   │
   ▼
[1] Music profile ────────────► numbers from the beat grid (code, no AI)
   │
   ▼
[2] Listen + design ──────────► character spec (audio LLM on fal)
   │
   ▼
[3] Image prompt ─────────────► fixed framing rules + the spec's look
   │
   ▼
[4] Generate candidates ──────► 3 images (text-to-image on fal)
   │
   ▼
[5] Check + pick ─────────────► coach.png
   │
   ▼
[6] Write character.json ─────► handoff to Tuna
```

All files go in `runs/<song_slug>/`, next to Arda's. Each step can be re-run on its own.

---

## Step 1 — Music profile from `analysis.json`

**Tool:** our own code (`justdance/character/profile.py`), reading Arda's file through a lenient read-only model (`justdance/character/analysis_view.py`) until his own model lands in `justdance/schemas/analysis.py`

> **Input:** `analysis.json`
>
> **Output:** `music_profile` in memory

What we take from each field, and what happens when it is missing:

| From Arda | Used for | If missing |
|---|---|---|
| `tempo.bpm` | overall pace: calm vs bouncy vs frantic | always present |
| `song.duration_s` | nothing visual; logged | always present |
| `warnings` (non-4/4, half/double tempo) | passed to the LLM as "treat tempo with care" | empty list |
| `counts8[].energy` (Extra 1) | mean energy and range: a quiet ballad vs a song that explodes | skipped |
| `sections[]` (Extra 2) | has a drop? how many choruses? | skipped |
| `beats[].instruments` (Extra 5) | which instruments lead: guitars, synths, brass, vocals | skipped |

Missing optional fields never fail this step. The profile just has fewer facts in it.

---

## Step 2 — Listen and design the character

**Tool:** plain HTTP to fal's `openrouter/router/audio` with a Gemini audio model (the song is sent as a small mono MP3 data URI, so nothing is uploaded first)

> **Input:** `input.wav` + `music_profile`
>
> **Output:** a character spec (JSON), validated with pydantic

Why an audio model: the beat grid says *when* things happen, not *what the song is*. Two songs at 124 BPM can be disco or techno, and they need very different coaches. The model hears genre, era, mood, vocals and cultural style; the profile gives it exact numbers it would otherwise guess.

One call returns two parts:

- **What it heard:** genre, era, mood words, lead instruments, vocal style, any cultural or regional style.
- **The character:** silhouette, outfit, colour palette (3–4 colours), hair, accessories, attitude, and one sentence on *why* this look fits the song.

Rules written into the prompt:

- An **original** character. Never a real person, never "looks like <singer>", never a known character from a film, game or brand.
- An adult.
- Arms and legs must stay visible: no long coats, capes, wide skirts or anything that hides the moves. No props held in the hands.
- Vary the look across songs: the model should not default to the same "neon dancer" every time.

If the reply fails validation, retry once with the error message; then stop with a clear error.

---

## Step 3 — Build the image prompt

**Tool:** our own code (`src/justdance/character/prompt.py`)

> **Input:** the character spec
>
> **Output:** one text-to-image prompt string

The prompt has two halves:

- **Fixed framing** (the only hard-coded part): full body from head to feet, one person, facing the camera, standing upright in the `neutral_stand` pose from Sude's dictionary, arms relaxed at the sides, plain light background, even studio light, sharp focus. Aspect ratio agreed with Tuna (likely 16:9).
- **The look** (from the spec): outfit, colours, hair, accessories, attitude.

Keeping the framing separate means a song can change *who* the coach is but never breaks *what the video model needs*.

---

## Step 4 — Generate candidates

**Tool:** plain HTTP to a text-to-image model on fal

> **Input:** the image prompt
>
> **Output:** `num_candidates` images per round (config, default 3), in `coach_candidates/`

The default of 3 is a starting guess. In week 1, generate about 20 coaches and measure how often a single image passes all four checks: if 90% or more do, set `num_candidates = 1` and rely on the second round for the rest.

Which model: test 2–3 text-to-image models on fal in week 1 with the same five specs, and pick the one that keeps full-body framing most reliably. Write the chosen model ID in a config file, not in the code.

---

## Step 5 — Check and pick

**Tool:** `mediapipe` pose detection (free, runs locally)

> **Input:** the candidates
>
> **Output:** `coach.png` (the best candidate) + a score per candidate

Automatic checks, so a bad image never reaches Tuna:

1. Exactly one person detected.
2. Head and both ankles visible (full body in frame).
3. Standing upright, roughly facing the camera (shoulders level and wide).
4. Background mostly plain (low edge density around the person).

Pick the first candidate that passes all four. If none pass, generate one more round of 3. If that fails too, keep the best-scoring one and add a warning to `character.json`.

---

## Step 6 — Write `character.json`

**Tool:** `pydantic` model in `src/justdance/schemas/character.py`

> **Output:** `runs/<song_slug>/character.json`, the handoff to Tuna

```json
{
  "schema_version": "1.0",
  "song": { "slug": "my-song", "sha256": "…" },
  "heard": {
    "genre": "nu-disco",
    "era": "late 1970s revival",
    "mood": ["joyful", "glamorous", "bouncy"],
    "lead_instruments": ["bass guitar", "strings", "synth"],
    "vocals": "female lead, falsetto chorus"
  },
  "character": {
    "summary": "glam roller-disco dancer with gold and teal sequins",
    "outfit": "fitted gold sequin crop jacket, high-waisted teal flared trousers, white platform sneakers",
    "palette": ["#D4A72C", "#1F8A8A", "#F4F1EA"],
    "hair": "big voluminous curls",
    "accessories": "round tinted sunglasses pushed up on the head",
    "attitude": "confident, playful",
    "why": "the four-on-the-floor bass and string stabs read as 70s disco; the gold and teal match that era's glam"
  },
  "image": {
    "file": "coach.png",
    "prompt": "…",
    "model": "<fal model id>",
    "seed": 123456,
    "checks": { "one_person": true, "full_body": true, "upright": true, "plain_background": true }
  },
  "appearance_prompt": "a dancer in a fitted gold sequin crop jacket, teal flared trousers, white platform sneakers, big curly hair",
  "warnings": [],
  "provenance": { "audio_model": "<model id>", "analysis_schema": "1.0" }
}
```

`appearance_prompt` is one short line Tuna appends to every clip's prompt, so the video model keeps the same look from clip to clip, not just from the first frame.

**Caching:** keyed by the song's `sha256` from Arda's file. Re-running on the same song reuses the coach and costs nothing. `justdance character <song> --reroll` makes a new one.

---

## Testing

| Test | Input | Pass condition |
|---|---|---|
| Profile unit tests | Arda's synthetic `analysis.json` files, with and without the optional fields | Profile builds; missing fields never fail |
| Spec validation | Valid and broken LLM replies | Broken replies are rejected with a clear error |
| Check-and-pick | A small set of hand-picked good and bad images (cropped feet, two people, sitting) | Good ones pass, bad ones fail |
| Variety across songs | 8 songs of different styles: pop, rock, EDM, hip-hop, Latin, a ballad, a Turkish song, an instrumental | 8 clearly different coaches; the team agrees each fits its song |
| Video handoff | 3 coaches given to Tuna's stage | The video model animates them without the look drifting |

## Done when

- [ ] `justdance character <test song>` writes `coach.png` and a valid `character.json`
- [ ] All four image checks pass on the test song without a manual pick
- [ ] The 8-song variety test gives 8 different coaches that fit their songs
- [ ] Tuna has generated at least one clip from a coach and `appearance_prompt`

## Setup

Same environment as Arda's stage (`uv`, Python 3.11), plus: `requests`, `mediapipe`, `opencv-python`, `pillow`, and `FAL_KEY` in `.env`. The mediapipe pose model downloads to `models/` on first run.

## Open questions for review

- **Tuna:** what aspect ratio and resolution does the video model want for the first frame?
- **Sude:** is `neutral_stand` the starting pose of every routine? Are there outfits that would hide any of your moves?
- **Arda:** which of your extras could land first? Energy (Extra 1) and instruments (Extra 5) help this stage the most.
- **Everyone:** should the coach's look ever change mid-song (for example at a drop), or stay fixed for the whole video? Fixed is much simpler; this plan assumes fixed.
