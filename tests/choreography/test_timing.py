from pathlib import Path
import pytest

from justdance.choreography.library import load_library
from justdance.choreography.mapping import load_mapping
from justdance.choreography.planner import plan_choreography
from justdance.choreography.timing import beat_boundary_times
from justdance.schemas.analysis import Analysis
from tests.choreography.helpers import analysis_data

ROOT = Path(__file__).parents[2]

@pytest.mark.parametrize("bpm", [90, 120, 150])
def test_exact_grid_boundary_times(bpm):
    analysis = Analysis.model_validate(analysis_data(bpm=bpm))
    out = plan_choreography(analysis, load_library(ROOT / "assets/choreography/dance_moves.json"),
                            load_mapping(ROOT / "assets/choreography/mapping_rules.json"))
    boundaries = beat_boundary_times(analysis)
    assert all(m.start_time == boundaries[m.start_beat] for p in out.phrases for m in p.moves)
    assert all(m.end_time == boundaries[m.end_beat] for p in out.phrases for m in p.moves)

def test_tempo_drift_timestamps_are_source_values():
    analysis = Analysis.model_validate(analysis_data(bpm=120, drift=True))
    out = plan_choreography(analysis, load_library(ROOT / "assets/choreography/dance_moves.json"),
                            load_mapping(ROOT / "assets/choreography/mapping_rules.json"))
    for phrase in out.phrases:
        for move in phrase.moves:
            assert move.start_time == analysis.beats[move.start_beat].time
            expected = analysis.beats[move.end_beat].time if move.end_beat < len(analysis.beats) else analysis.tempo.grid_end_time
            assert move.end_time == expected

def test_incomplete_pickup_phrase_and_max_phrases():
    analysis = Analysis.model_validate(analysis_data(n_beats=13, pickup=True))
    out = plan_choreography(analysis, load_library(ROOT / "assets/choreography/dance_moves.json"),
                            load_mapping(ROOT / "assets/choreography/mapping_rules.json"), max_phrases=1)
    assert out.partial and out.phrases[0].is_pickup
    assert out.trailing_hold is None

def test_unsupported_meter_and_invalid_times_rejected():
    with pytest.raises(ValueError, match="supports 4/4"):
        plan_choreography(Analysis.model_validate(analysis_data(meter=3)), load_library(ROOT / "assets/choreography/dance_moves.json"),
                          load_mapping(ROOT / "assets/choreography/mapping_rules.json"))
    bad=analysis_data(); bad["beats"][1]["time"] = bad["beats"][0]["time"]
    with pytest.raises(ValueError): Analysis.model_validate(bad)

def test_stage_one_without_optional_features_uses_configured_energy():
    analysis=Analysis.model_validate(analysis_data())
    out=plan_choreography(analysis,load_library(ROOT/"assets/choreography/dance_moves.json"),
                          load_mapping(ROOT/"assets/choreography/mapping_rules.json"))
    assert all(p.energy == "medium" for p in out.phrases)
    assert any("No energy data" in w for w in out.warnings)

def test_missing_counts8_uses_beat_grid_phrase_groups():
    data=analysis_data(n_beats=19); data["counts8"]=[]
    analysis=Analysis.model_validate(data)
    out=plan_choreography(analysis,load_library(ROOT/"assets/choreography/dance_moves.json"),
                          load_mapping(ROOT/"assets/choreography/mapping_rules.json"))
    assert [(p.start_beat,p.end_beat) for p in out.phrases] == [(0,8),(8,16),(16,19)]
