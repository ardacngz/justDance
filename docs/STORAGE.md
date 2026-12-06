# Storage: the `runs/` folder

Everything the pipeline and the website make is saved under `runs/` at the repo root. `runs/` is already in `.gitignore`, so songs and outputs are never committed.

## Layout

```
runs/
  <song-id>/                     one folder per uploaded song
    source.mp3                   the upload, unchanged
    song.json                    original file name, upload time, analysis status (website)
    analysis.log                 the analysis command's output (website)
    input.wav                    the whole song, normalized (analysis step 1)
    beats.json                   analysis step 2
    grid.json                    analysis step 3
    analysis.json                whole-song beat grid: BPM, beats, 8-count phrases
    debug_clicks.wav             analysis debug files
    analysis_debug.png
    coach.png                    coach stage, as in PR #3
    character.json
    coach_candidates/            every coach image tried, with scores.json
    coach_status.json            where the coach stage is right now (website progress)
    clips/                       one clip per move, made at this song's tempo with this song's coach
      016.mp4                    move 16, generated
      017.mp4                    move 17, the mirror of 016
    renders/
      <render-id>/               one folder per trim of this song
        render.json              the trim, each stage's status, fal cost, errors
        routine.json             the routine for this trim
        just_dance.mp4           the final video
```

## Names

- **`<song-id>`** = the song's slug + the first 8 characters of the uploaded file's sha256, for example `tralala-3f9a2c1d`. The same file uploaded again gets the same folder, so its analysis, coach and clips are reused at no cost.
- **`<render-id>`** = the first and last beat of the trim, 4 digits each, for example `b0084-b0212`. The same trim of the same song lands in the same folder.
- **Clip names** = the move's `id` from `moves.json`, 3 digits.

## What each stage reads and writes

| Stage | Reads | Writes |
| --- | --- | --- |
| Website upload | the MP3 | `<song-id>/source.mp3` |
| Analysis (Arda) | `source.mp3` | `input.wav`, `beats.json`, `grid.json`, `analysis.json`, debug files |
| Coach (Ahmet) | `analysis.json`, `input.wav` | `coach.png`, `character.json`, `coach_candidates/`, `coach_status.json` |
| Routine (İrem) | `analysis.json`, `input.wav`, the trim in `render.json`, `moves.json` | `renders/<render-id>/input.wav` + `analysis.json` (the trim only, times from 0), `routine.json` |
| Video (Tuna) | `routine.json`, the trim's `input.wav`, `coach.png` | `renders/<render-id>/raw_video.mp4`, `video_prompt.txt`, `video_request.json`, `video_response.json` |
| Assembly (Ahmet) | `raw_video.mp4`, the trim's `input.wav` | `renders/<render-id>/just_dance.mp4` |

The website runs routine → video → assembly (`python -m justdance.routine|video|assembly <render folder>`) one after another when a render is created, and logs each to `renders/<render-id>/<stage>.log`. A failed stage stops the render; pressing Generate again retries from that stage. The video stage reuses `raw_video.mp4` when its inputs have not changed, so a retry does not pay twice.

Analysis runs on the whole song as soon as it is uploaded, because the website's trim handles snap to its 8-count phrases. Everything after analysis works only on the trimmed part.

## `render.json`

The website's progress screen and "Recent runs" list read this file. Each stage updates its own entry.

```json
{
  "song_id": "tralala-3f9a2c1d",
  "render_id": "b0084-b0212",
  "trim": {"start_beat": 84, "end_beat": 212, "start_s": 42.0, "end_s": 103.44},
  "created_at": "2026-12-06T15:47:00+03:00",
  "stages": {
    "routine":  {"status": "done",    "finished_at": "2026-12-06T15:48:10+03:00"},
    "video":    {"status": "running", "done": 4, "total": 16, "fal_cost_usd": 1.28},
    "assembly": {"status": "waiting"}
  },
  "error": null
}
```

`status` is one of `waiting`, `running`, `done` or `failed`. Song-level stages (analysis, coach) need no entry here: their output files existing means they are done.

## Code

`justdance/runs.py` gives every stage the same names: `song_id()`, `song_dir()`, `render_id()` and `render_dir()`. It uses only the standard library.

- **Analysis** writes to `runs/<song-id>/` by default (`--out` still overrides it).
- **Coach** maps a song file to the same `runs/<song-id>/` folder.
- **Routine, video and assembly** should take the song folder (and the render folder, where it applies) from these helpers when they are written.

Deleting a run means deleting its `renders/<render-id>/` folder. Deleting a song means deleting `runs/<song-id>/`. The website does this with the bin icon in "Recent runs" (`DELETE /api/songs/<song-id>`).
