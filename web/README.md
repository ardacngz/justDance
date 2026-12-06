# web/ (local website)

Upload a song, trim it with the handles, start a render. Runs on your own computer; no login.

```
python -m web              # then open http://localhost:8000
python -m web --port 8080
```

Run it from the repo root. It needs no extra packages (Python standard library only), but the beat analysis it starts after each upload needs the analysis stage's packages and `ffmpeg`.

## What it does

1. **Upload** an MP3 (drop it on the sidebar or browse). It is saved as `runs/<song-id>/source.mp3`.
2. **Analysis** starts in the background: `python -m analysis analyze runs/<song-id>/source.mp3 --out runs/<song-id>`. Its status is in `runs/<song-id>/song.json` and its output in `analysis.log`.
3. **Trim** with the handles under the preview. With "Snap to 8 counts" on, the handles snap to the 8-count phrases in `analysis.json`. The sidebar shows the tempo, beats and number of moves from the analysis.
4. **Generate** writes `runs/<song-id>/renders/<render-id>/render.json` and shows each stage's progress from it. When `just_dance.mp4` exists and the assembly stage is `done`, the video plays on the right.

The routine, video and assembly stages are not connected yet: Generate creates the render folder and `render.json` with every stage `waiting`. Each stage should update its own entry in `render.json` (see `docs/STORAGE.md`) so the page shows it.

"Exclude body parts" and "Seated moves only" are shown but switched off until the routine stage supports them.

## Files

| File | What |
| --- | --- |
| `server.py` | HTTP server and JSON API (upload, songs, renders, files with Range support) |
| `static/index.html`, `style.css`, `app.js` | the page: waveform, trim handles, progress, recent runs |

Tests: `python -m pytest tests/test_web.py` (a fake analysis step; no network or fal key needed).
