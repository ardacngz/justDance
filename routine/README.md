# routine/ (İrem)

Song + `analysis.json` + `moves/moves.json` -> `routine.json`.

Validate a routine:

    python -m routine.validate examples/routine.json moves/moves.json

**Website stage:** `python -m justdance.routine runs/<song-id>/renders/<render-id> [--no-refine]` (code in `justdance/routine/`) cuts the trim, plans moves with `src/justdance/choreography` and refines them with one Gemini call on fal → `routine.json`. The website runs it when a render starts.
