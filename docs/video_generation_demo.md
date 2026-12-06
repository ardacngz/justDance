# Tralala end-to-end video demo

The one-song runner composes the existing Team 1 analysis validator, canonical
`moves.json` v0.3 planner, Gemini audio refiner, character generation stage,
and fal H3 Max reference-to-video endpoint. It uses the supplied WAV without
modifying it, and muxes that source audio into the final MP4 with FFmpeg.

## Run

Place `input.wav` and `analysis.json` in `examples/example-tralala/`, configure
`FAL_KEY` in the repository-root `.env`, then run. The default refinement provider is fal.ai; direct Google Gemini is optional (`GEMINI_PROVIDER=google` plus `GEMINI_API_KEY`).

```bash
.venv/bin/python scripts/run_example_video.py
```

This is a paid command. It validates the expected `tralala10` 10.152-second
input and `moves.json` v0.3, caps the planned estimate below $2, sends one
Gemini Audio request, one character audio/profile request, one character image
request, and one H3 Max request. The runner reuses a saved completed Gemini
response if resuming after a later stage failed, and refuses an incomplete
saved response rather than submitting Gemini again. It does not automatically
retry character or video requests.

The outputs are written to `examples/example-tralala/output/`. The folder is
ignored by Git because it contains private inputs/derived media and uploaded
reference URLs. A generated character is also staged temporarily in the hidden
`.character-stage/` folder under output.

The final video is H.264/AAC. The video stream is trimmed to the nearest frame
length at 24 fps; the original audio stream begins at zero and is preserved at
its original playback speed and duration. If the generated video is shorter
than the source, it is not extended or time-warped; the audio remains complete
and the mismatch is recorded in `metadata.json`.

The selected movement definitions and source-grid timestamps are serialized
verbatim in `video_prompt.txt`. The planner currently holds incomplete phrases
when no canonical movement fits: the shared v0.3 library's movements all last
8 counts, so pickup and final 3-beat sections stay neutral rather than being
shortened into unsupported actions.
