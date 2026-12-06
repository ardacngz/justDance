import json
from pathlib import Path

import pytest

from justdance.choreography.library import load_library
from justdance.choreography.loader import load_analysis, validate_audio
from justdance.choreography.mapping import load_mapping
from justdance.choreography.planner import plan_choreography
from justdance.choreography.validator import validate_choreography
from justdance.schemas.analysis import Analysis
from tests.choreography.helpers import analysis_data, write_wav

ROOT = Path(__file__).parents[2]


def test_wav_hash_and_contract(tmp_path):
    wav = tmp_path / "input.wav"
    sha = write_wav(wav, duration=8.4)
    data = analysis_data(sha=sha, duration=8.4)
    analysis_path = tmp_path / "analysis.json"
    analysis_path.write_text(json.dumps(data))
    analysis = load_analysis(analysis_path)
    assert validate_audio(analysis, wav)["sha256"] == sha
    data["song"]["sha256"] = "f" * 64
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        validate_audio(Analysis.model_validate(data), wav)


def test_wav_duration_matches_team1_millisecond_rounding(tmp_path):
    wav = tmp_path / "rounded.wav"
    sha = write_wav(wav, duration=8.40045)
    data = analysis_data(sha=sha, duration=8.400)
    analysis_path = tmp_path / "rounded.json"
    analysis_path.write_text(json.dumps(data))
    analysis = load_analysis(analysis_path)
    assert validate_audio(analysis, wav)["duration_s"] == pytest.approx(8.40045, abs=1/44100)


def test_canonical_planner_uses_exact_grid_and_partial_hold():
    analysis = Analysis.model_validate(analysis_data(n_beats=18, drift=True))
    library = load_library(ROOT / "moves.json")
    mapping = load_mapping(ROOT / "assets/choreography/mapping_rules.json")
    first = plan_choreography(analysis, library, mapping, seed=42)
    second = plan_choreography(analysis, library, mapping, seed=42)
    assert first.model_dump() == second.model_dump()
    assert first.validation["structural_validation"] == "passed"
    assert first.validation["beat_coverage_percent"] == 100
    assert first.phrases[-1].holds
    assert first.phrases[0].moves[0].start_time == analysis.beats[0].time
    assert len(first.phrases[-1].moves) == 0


def test_short_pickup_and_incomplete_tail_are_holds_not_invented_moves():
    analysis = Analysis.model_validate(analysis_data(n_beats=13, pickup=True))
    library = load_library(ROOT / "moves.json")
    mapping = load_mapping(ROOT / "assets/choreography/mapping_rules.json")
    result = plan_choreography(analysis, library, mapping, seed=42)
    pickup = result.phrases[0]
    full = result.phrases[1]
    tail = result.phrases[-1]
    assert pickup.is_pickup and (pickup.start_beat, pickup.end_beat) == (0, 2)
    assert not pickup.moves and [(h.start_beat, h.end_beat) for h in pickup.holds] == [(0, 2)]
    assert len(full.moves) == 1 and full.moves[0].duration_beats == 8
    assert not tail.moves and [(h.start_beat, h.end_beat) for h in tail.holds] == [(10, 13)]
    assert all(m.duration_beats == library.by_id()[m.move_id].counts == 8
               for p in result.phrases for m in p.moves)


def test_optional_energy_is_not_required():
    analysis = Analysis.model_validate(analysis_data(optional=True))
    out = plan_choreography(analysis, load_library(ROOT / "moves.json"),
                            load_mapping(ROOT / "assets/choreography/mapping_rules.json"))
    assert out.phrases[0].energy == "low"
    assert out.phrases[1].energy == "high"
    assert out.validation["structural_validation"] == "passed"


def test_validator_rejects_time_drift():
    analysis = Analysis.model_validate(analysis_data())
    library = load_library(ROOT / "moves.json")
    mapping = load_mapping(ROOT / "assets/choreography/mapping_rules.json")
    out = plan_choreography(analysis, library, mapping)
    out.phrases[0].moves[0].start_time += .01
    with pytest.raises(ValueError, match="Timestamps differ"):
        validate_choreography(out, analysis, library, mapping)


def test_three_minute_plan_has_exact_coverage():
    analysis = Analysis.model_validate(analysis_data(n_beats=360, duration=180.2))
    out = plan_choreography(analysis, load_library(ROOT / "moves.json"),
                            load_mapping(ROOT / "assets/choreography/mapping_rules.json"))
    assert out.validation["beat_coverage_percent"] == 100
    assert len(out.phrases) == 45
