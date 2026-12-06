from pathlib import Path
import json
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
    wav=tmp_path/"input.wav"; sha=write_wav(wav, duration=8.4)
    data=analysis_data(sha=sha, duration=8.4)
    analysis_path=tmp_path/"analysis.json"; analysis_path.write_text(json.dumps(data))
    analysis=load_analysis(analysis_path)
    assert validate_audio(analysis,wav)["sha256"] == sha
    data["song"]["sha256"]="f"*64; analysis=Analysis.model_validate(data)
    with pytest.raises(ValueError, match="SHA256 mismatch"): validate_audio(analysis,wav)

def test_optional_energy_sections_accents_and_pauses():
    analysis=Analysis.model_validate(analysis_data(optional=True))
    out=plan_choreography(analysis,load_library(ROOT/"assets/choreography/dance_moves.json"),
                          load_mapping(ROOT/"assets/choreography/mapping_rules.json"))
    assert out.phrases[0].energy == "low"
    assert out.phrases[1].energy == "high"
    assert out.validation["structural_validation"] == "passed"

def test_repeated_section_reuses_choreography_motif():
    sections=[{"label":"hook","start_beat":0,"end_beat":8},{"label":"hook","start_beat":8,"end_beat":16}]
    analysis=Analysis.model_validate(analysis_data(sections=sections))
    out=plan_choreography(analysis,load_library(ROOT/"assets/choreography/dance_moves.json"),
                          load_mapping(ROOT/"assets/choreography/mapping_rules.json"))
    ids=[[m.move_id for m in p.moves] for p in out.phrases]
    assert ids[0] == ids[1]

def test_pause_preferentially_inserts_neutral_hold():
    data=analysis_data(); data["pauses"]=[{"start_beat":4,"end_beat":5}]
    analysis=Analysis.model_validate(data)
    out=plan_choreography(analysis,load_library(ROOT/"assets/choreography/dance_moves.json"),
                          load_mapping(ROOT/"assets/choreography/mapping_rules.json"))
    assert any(m.move_id == "neutral_hold" and m.start_beat == 4 for p in out.phrases for m in p.moves)

def test_reproducibility_and_three_minute_song():
    analysis=Analysis.model_validate(analysis_data(n_beats=360, duration=180.2))
    args=(analysis,load_library(ROOT/"assets/choreography/dance_moves.json"),load_mapping(ROOT/"assets/choreography/mapping_rules.json"))
    first=plan_choreography(*args,seed=42); second=plan_choreography(*args,seed=42)
    assert first.model_dump() == second.model_dump()
    assert first.validation["beat_coverage_percent"] == 100
    assert first.validation["max_estimated_cumulative_spatial_displacement_steps"] <= 4
    assert len(first.phrases) == 45

def test_validator_rejects_time_drift_and_reports_coverage():
    analysis=Analysis.model_validate(analysis_data())
    library=load_library(ROOT/"assets/choreography/dance_moves.json")
    mapping=load_mapping(ROOT/"assets/choreography/mapping_rules.json")
    out=plan_choreography(analysis,library,mapping)
    assert out.validation["gap_count_beats"] == out.validation["overlap_count_beats"] == 0
    first=out.phrases[0].moves[0]
    first.start_time += .01
    with pytest.raises(ValueError, match="Timestamps differ"):
        validate_choreography(out,analysis,library,mapping)
