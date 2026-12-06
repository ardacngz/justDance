# justDance — Team Plan

## Overview

justDance turns a song into a Just Dance-style video of a dancer performing a solo routine. The song is the only input. The routine is written first as a text manifest built from a fixed move dictionary, then rendered to video on fal.ai.

1. **Analyze the song**: beats, BPM, 8-beat phrases and energy, with librosa.
2. **Write the routine**: an audio LLM (Gemini via fal's `openrouter/router/audio`) picks moves from the dictionary for each phrase and outputs `manifest.json`.
3. **Render the moves**: one clip per manifest entry on fal (LTX-2.3 audio-to-video, or Kling Motion Control with a reference clip per move), starting every clip from the same dancer: one fixed "coach" image generated once for the project, so the dancer looks the same in every song.
4. **Assemble**: ffmpeg joins the clips, lays the original song back over them, and the player shows upcoming moves on screen.

## Shared file formats

The stages talk to each other only through these files. Examples of each are in `examples/`; everyone builds against them until the real versions exist.

| File | Produced by | Used by | Contents |
| --- | --- | --- | --- |
| `analysis.json` | Arda | Sude, İrem | BPM, beat times, phrases `[{id, start, end, energy}]`, one audio slice per phrase |
| `moves.json` | Sude | İrem, Tuna, Ahmet | The move dictionary: every move the routine may use |
| `manifest.json` | İrem | Tuna, Ahmet | The routine: dictionary moves with start and end times |
| `clips/move_XX.mp4` | Tuna | Ahmet | One video clip per manifest entry |
| `just_dance.mp4` | Ahmet | everyone | Final video with the original song |

### Move dictionary entry

```json
{
  "id": "arm_wave_right",
  "name": "Right Arm Wave",
  "beats": 4,
  "energy": "medium",
  "body_parts": ["arms"],
  "start_pose": "neutral_stand",
  "end_pose": "neutral_stand",
  "mirror": "arm_wave_left",
  "prompt": "dancer raises right arm to the side and ripples it in a smooth wave from shoulder to fingertips, feet planted, facing camera"
}
```

`prompt` is the text the video model receives. `start_pose` and `end_pose` let the manifest only chain moves that flow into each other. `mirror` gives left/right variants for free.

### Manifest

```json
{
  "song": "song.mp3",
  "bpm": 118,
  "moves": [
    {"start": 0.00, "end": 2.03, "move": "intro_pose"},
    {"start": 2.03, "end": 4.07, "move": "step_touch"},
    {"start": 4.07, "end": 6.10, "move": "arm_wave_right"}
  ]
}
```

The validator (`manifest/validate.py`) rejects a manifest if a move is not in the dictionary, a duration does not match the move's beat count, or one move's end pose differs from the next move's start pose.

## Team and responsibilities

Each person owns one stage and one folder. Ahmet leads, owns integration, and is the point of contact between stages.

### Arda — audio analysis (`analysis/`)

- [ ] Detect BPM, beats and downbeats with librosa
- [ ] Group beats into 8-beat phrases and mark section changes (verse, chorus)
- [ ] Label each phrase's energy (low, medium, high)
- [ ] Cut the song into one audio file per phrase
- [ ] Check results on 4–5 test songs of different tempos

### Sude — move dictionary (`moves/`)

- [ ] Define the dictionary schema with the team
- [ ] Write the first 30–40 moves across low, medium and high energy
- [ ] Define the pose set used by `start_pose` and `end_pose`
- [ ] Test each move's `prompt` on fal and rewrite or drop moves the model can't perform
- [ ] Add mirrored left/right variants

### İrem — manifest generator (`manifest/`)

- [ ] Send the song, `analysis.json` and `moves.json` to Gemini via fal's `openrouter/router/audio`
- [ ] Write the prompt: match energy, limit repeats, repeat the chorus routine like a real Just Dance song
- [ ] Extend the validator (move exists, durations match beats, poses chain)
- [ ] Retry or repair when the LLM returns an invalid manifest

### Tuna — video generation (`video/`)

- [ ] Generate one clip per manifest entry with LTX-2.3 audio-to-video on fal
- [ ] Generate the coach image once on fal, start every clip from it, and chain each clip's last frame into the next
- [ ] Cache clips and track the cost of each run
- [ ] Compare against Kling Motion Control with one reference clip per move

### Ahmet — integration, assembly and lead (repo root, `assembly/`)

- [ ] Day 1: repo skeleton, example files, `.env` for `FAL_KEY`, `requirements.txt`
- [ ] Join clips and add the song with ffmpeg, with short crossfades
- [ ] Single command: `python -m justdance song.mp3`
- [ ] Just Dance-style player that shows the upcoming move on screen
- [ ] Weekly check-in and keeping the stages working together

## Timeline

| Week | Phase | Gate at the end |
| --- | --- | --- |
| 1 | Build in parallel: skeleton + examples on day 1, each stage built against the example files | Every stage runs on the example files |
| 2 | Connect the stages: real files flow from song to manifest to clips, fix format mismatches | **First full video from one song** |
| 3 | Improve quality: better prompts and moves, less drift between clips, Just Dance-style player | Demo on three songs of different tempos |

## Repo structure

```
justDance/
├── analysis/      Arda: beats, phrases, audio slices
├── moves/         Sude: moves.json + pose list
├── manifest/      İrem: LLM prompt + validator
├── video/         Tuna: fal calls, caching, coach image
├── assembly/      Ahmet: ffmpeg + player
├── examples/      hand-written example of every shared file
├── songs/         test songs
└── justdance/     single entry point: python -m justdance song.mp3
```
