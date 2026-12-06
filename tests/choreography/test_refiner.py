import pytest
from types import SimpleNamespace
import sys

from justdance.choreography.library import load_library
from justdance.choreography.mapping import load_mapping
from justdance.choreography.planner import plan_choreography
from justdance.choreography.refiner import apply_refinement, proposal_payload
from justdance.schemas.analysis import Analysis
from .helpers import analysis_data


def setup_case():
    analysis = Analysis.model_validate(analysis_data(n_beats=16, bpm=120))
    library = load_library("moves.json")
    mapping = load_mapping("assets/choreography/mapping_rules.json")
    baseline = plan_choreography(analysis, library, mapping, seed=42)
    return analysis, library, mapping, baseline


def test_refinement_rebuilds_timing_from_source_and_canonical_moves():
    analysis, library, mapping, baseline = setup_case()
    payload = proposal_payload(analysis, library, baseline, "easy", "standing")
    assert "motion_prompt" not in str(payload)
    raw = {"phrases": [{"phrase_id": p.phrase_id, "moves": [
        {"move_id": m.move_id, "start_beat": m.start_beat, "end_beat": m.end_beat, "rationale": "Keep the baseline."}
        for m in p.moves]} for p in baseline.phrases], "overall_rationale": "Preserved the coherent baseline."}
    result = apply_refinement(raw, analysis, library, baseline, mapping)
    assert result.validation["structural_validation"] == "passed"
    assert result.phrases[0].moves[0].start_time == analysis.beats[0].time


def test_refinement_rejects_unknown_ids_and_bad_coverage():
    analysis, library, mapping, baseline = setup_case()
    raw = {"phrases": [{"phrase_id": p.phrase_id, "moves": [
        {"move_id": 99999, "start_beat": p.start_beat, "end_beat": p.start_beat+8, "rationale": "bad"}
    ]} for p in baseline.phrases], "overall_rationale": "bad"}
    with pytest.raises(ValueError, match="Unknown canonical"):
        apply_refinement(raw, analysis, library, baseline, mapping)


def test_gemini_client_uses_structured_multimodal_request_and_is_mocked(tmp_path, monkeypatch):
    from justdance.choreography import gemini_client

    wav = tmp_path / "audio.wav"
    wav.write_bytes(b"RIFF-test-original-bytes")
    captured = {}

    class FakeInteractions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(output_text='{"phrases":[],"overall_rationale":"ok"}', usage=None)

    fake_genai = SimpleNamespace(Client=lambda **kwargs: SimpleNamespace(interactions=FakeInteractions()))
    monkeypatch.setitem(sys.modules, "google", SimpleNamespace(genai=fake_genai))
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret")
    system = tmp_path / "system.txt"
    system.write_text("system")
    raw, metadata = gemini_client.refine_with_gemini({"x": 1}, mode="llm-audio", audio_path=wav,
                                                    system_prompt_path=system, provider="google")
    assert raw["overall_rationale"] == "ok"
    assert captured["generation_config"] == {"thinking_level": "low", "max_output_tokens": 4096}
    assert captured["response_format"]["mime_type"] == "application/json"
    assert captured["input"][1]["mime_type"] == "audio/wav"
    assert metadata["model"] == "gemini-3.5-flash-lite"
    assert "test-secret" not in str(captured)


def test_cli_refine_defaults_to_local_dry_run(tmp_path, capsys):
    from argparse import Namespace
    from justdance.cli import _refine
    from .helpers import write_wav

    wav = tmp_path / "input.wav"
    sha = write_wav(wav, duration=8.4)
    analysis_path = tmp_path / "analysis.json"
    analysis_path.write_text(__import__("json").dumps(analysis_data(sha=sha, duration=8.4)))
    output = tmp_path / "final.json"
    _refine(Namespace(analysis=analysis_path, audio=wav, library=__import__("pathlib").Path("moves.json"),
                      mapping=__import__("pathlib").Path("assets/choreography/mapping_rules.json"),
                      difficulty="easy", seed=42, max_phrases=None, output=output,
                      mode="llm-text", model=None, run=False, max_output_tokens=4096))
    assert "dry-run; no model request sent" in capsys.readouterr().out
    assert output.with_name("choreography_baseline.json").exists()
    assert not output.exists()
