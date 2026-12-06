# Beat aligned choreography engine

This branch adds a rule based intermediate stage: it consumes Team 1 `analysis.json` plus its exact `input.wav`, then writes structured movements and local diagnostics. It does not analyze audio, generate video prompts, render dancers, or call a model/API.

## Team 1 analysis contract

No shared `src/justdance/schemas/analysis.py` was present when this implementation started. `src/justdance/schemas/analysis.py` is therefore a temporary Pydantic v2 compatibility adapter for the documented v1 contract. Unknown keys are allowed so optional fields survive parsing; replace it with Team 1's shared schema import when available. Required fields are validated and beat indices/times must be contiguous and strictly increasing. Stage 1's 4/4-only constraint is enforced by the planner.

The WAV is only read. The CLI verifies SHA256, PCM 16 bit, stereo channel count, 44.1 kHz, and duration within one sample of `song.duration_s`. It never trims or alters `input.wav`.

## Components

1. **Loader** parses the compatibility schema and validates the exact source WAV.
2. **Move library** loads versioned `assets/choreography/dance_moves.json`; every move's beat actions must cover its duration exactly, and mirror links must be reciprocal.
3. **Planner** uses a deterministic bounded search over whole movement units to fill Team 1 `counts8` phrases (or groups beats into spans of at most eight if absent). Its configurable seed, difficulty, source features, compatible transitions and displacement bound influence choices.
4. **Validator** checks source beat coverage, exact timing, action coverage, BPM/difficulty, pose/support/orientation transitions, and spatial displacement. These are semantic consistency checks, not proof of biomechanical feasibility or subjective dance quality.

## Mapping rules

Rules live separately in `assets/choreography/mapping_rules.json`:

- **Beat times:** original timestamps are authoritative. A half open beat span `[a,b)` resolves to `beats[a].time` and `beats[b].time`; when `b` is the number of beats, `tempo.grid_end_time` is used. No accumulated BPM arithmetic determines output timestamps.
- **BPM:** only moves whose inclusive `supported_bpm.min..max` contains the analyzed BPM are eligible. Out of range moves are excluded with a warning. If no exact filling sequence exists, one beat `neutral_hold` units may fill the phrase if they are BPM and difficulty compatible; if no such compatible fallback exists, generation fails.
- **Downbeats/bars:** move starts on `is_downbeat` receive a score preference; bars are respected through Team 1 beat/downbeat labels. The planner does not invent beat positions.
- **8 counts:** Team 1 count spans are the phrase boundaries. Incomplete last phrases are filled with valid 1, 2, or 4 beat units. Pickup flags are carried through.
- **Energy:** default is `medium` if no energy is supplied. `low` prefers low energy units, `medium` prefers low/medium, and `high` prefers medium/high. Optional numeric energy is interpreted as normalized 0–1 (`<.34` low, `<.67` medium, otherwise high); categorical low/medium/high is accepted too. This preference does not change timestamps.
- **Accents:** a supplied accent on a beat modestly favors moves with an accented action. No instrument-to-movement mapping is used; instrument data is not required or inferred.
- **Pauses:** optional pause spans favor one beat neutral holds. Pause positions may use beat indices or start/end times.
- **Sections and motifs:** a repeated normalized section label reuses a prior move sequence when it exactly fits and satisfies the hard constraints. Without labels, the configurable phrase cycle is `A, A_mirrored, B, A`; mirrored movement variants are explicit entries. If a template is incompatible or does not fit a partial phrase, the bounded search selects a valid alternative. The timeline marks phrase boundaries, including fallback groups when Team 1 did not supply `counts8`.
- **Difficulty/diversity/stage position:** difficulty caps are easy=1, medium=2, hard=3. Candidate scoring balances energy, downbeat starts, motif reuse, diversity and stage position. Semantic transition compatibility, exact coverage and the configured cumulative/phrase x displacement bounds are hard constraints.

The bounded search is deterministic for a fixed seed. There are no solvers, LLMs, audio analysis dependencies or paid services in this stage.

## CLI

Install the project or run from the repository root:

```bash
python -m pip install -r requirements.txt
python -m justdance choreograph runs/my-song/analysis.json \
  --audio runs/my-song/input.wav --difficulty easy --seed 42
```

After `pip install -e .`, the `justdance choreograph ...` console command is also available. Other options are `--max-phrases`, `--library`, `--mapping`, `--output`, and `--debug`. The default processes every source phrase. `--max-phrases` truncates planning and sets `partial: true` in the output. `--debug` additionally writes a *new* diagnostic WAV with brief clicks at phrase and move starts; the input remains unchanged.

By default, output files sit beside `analysis.json`:

- `choreography.json` — versioned structured movement data, provenance, generation settings, holds, warnings and validation metrics.
- `choreography_timeline.png` — analyzed beat/downbeat and 8-count boundaries with selected moves, motif and movement-energy color.
- `choreography_summary.txt` — readable count-oriented sequence.
- `choreography_evaluation.json` — structural report (coverage, gaps/overlaps, timestamp error, transitions, diversity, motif counts, displacement, difficulty, warnings).
- `choreography_debug.wav` — only with `--debug`.

The report explicitly covers structure only. It cannot establish that a move is musically expressive, anatomically feasible, or reproducible by a future video model.

## Library vocabulary

The 21 independent, original movement units are: step touch left/right; side step with arm swing left/right; grapevine left/right; knee lift left/right; punch combination left/right; arm wave left/right; march in place; double clap; hip sway; V-step; shoulder bounce; low impact jumping jack; freestyle bounce; neutral hold; reset step. Paired versions use reciprocal `mirror_id` entries and dancer-relative wording.

All current movement units start/end in neutral standing, support on both feet, and face front. This conservative common boundary enables clear semantic transitions. That is a library modeling choice, not an assertion that each transition is biomechanically proven.
