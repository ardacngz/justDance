import json
from pathlib import Path

from justdance.choreography.comparison import _usage_and_cost, run_comparison
from tests.choreography.helpers import analysis_data, write_wav


ROOT = Path(__file__).parents[2]


def test_usage_cost_uses_reported_tokens_and_published_rates():
    result = _usage_and_cost({"total_input_tokens": 1000, "total_output_tokens": 200, "total_thought_tokens": 50})
    assert result["estimated_cost_usd"] == 0.000925


def test_usage_cost_prefers_fal_reported_cost():
    result = _usage_and_cost({"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.00042})
    assert result["estimated_cost_usd"] == 0.00042
    assert "fal.ai" in result["pricing_basis"]


def test_comparison_dry_run_uses_same_payload_and_never_calls_model(tmp_path, monkeypatch):
    import justdance.choreography.gemini_client as gemini_client
    monkeypatch.setattr(gemini_client, "refine_with_gemini", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called Gemini")))
    wav = tmp_path / "input.wav"
    sha = write_wav(wav, duration=8.4)
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(analysis_data(sha=sha, duration=8.4)))
    output_root = tmp_path / "comparisons"
    args = dict(analysis_path=analysis, audio_path=wav, library_path=ROOT / "moves.json",
                mapping_path=ROOT / "assets/choreography/mapping_rules.json",
                output_root=output_root, difficulty="easy", seed=42)
    first = run_comparison(**args, run_models=False)
    second = run_comparison(**args, run_models=False)
    assert first != second
    request_text = json.loads((first / "gemini-text/request.json").read_text())
    request_audio = json.loads((first / "gemini-audio/request.json").read_text())
    assert request_text == request_audio
    assert (first / "rule-based/choreography.json").exists()
    assert (first / "comparison.md").exists()
    manifest = json.loads((first / "run.json").read_text())
    assert manifest["same_baseline_for_both_gemini_modes"] is True
    assert manifest["strategies"]["text"]["status"] == "prepared_not_submitted"
    report = (first / "comparison.md").read_text()
    for heading in ("Rule-based", "Gemini Text", "Gemini Audio", "Transitions", "Latency", "API cost"):
        assert heading.lower() in report.lower()
