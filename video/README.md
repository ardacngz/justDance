# video/ (Tuna)

`routine.json` + phrase audio slices -> one clip per move in `clips/`, every clip starting from the coach image.

**Now:** `python -m justdance.video runs/<song-id>/renders/<render-id>` (code in `justdance/video/`) makes one video of the whole trim with `minimax/h3-max/reference-to-video` on fal (about $0.05 per second) → `raw_video.mp4`. The website runs it after the routine. Per-move clips can replace it later.
