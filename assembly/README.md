# assembly/ (Ahmet)

`clips/` + song -> `just_dance.mp4` with ffmpeg, plus the Just Dance-style player.

**Now:** `python -m justdance.assembly runs/<song-id>/renders/<render-id>` (code in `justdance/assembly/`) lays the trim's `input.wav` over `raw_video.mp4` → `just_dance.mp4`, holding the last frame if the video is short. The website runs it after the video stage.
