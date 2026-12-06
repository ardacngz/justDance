import json

from justdance.choreography.fal_gemini_client import AUDIO_ENDPOINT, TEXT_ENDPOINT, refine_with_fal


class FakeFalClient:
    def __init__(self):
        self.endpoint = None
        self.arguments = None

    def run(self, endpoint, arguments):
        self.endpoint, self.arguments = endpoint, arguments
        return {"output": '{"phrases": [], "overall_rationale": "Preserved baseline."}',
                "usage": {"cost": 0.001, "prompt_tokens": 20, "completion_tokens": 10}}


def test_fal_audio_refinement_uploads_original_and_uses_fal_key(tmp_path, monkeypatch):
    monkeypatch.setenv("FAL_KEY", "fal-test-secret")
    audio = tmp_path / "input.wav"
    audio.write_bytes(b"original-wav")
    prompt = tmp_path / "system.txt"
    prompt.write_text("Refine choreography.")
    calls = []
    fake = FakeFalClient()
    result, metadata = refine_with_fal({"analysis": {"bpm": 120}}, mode="llm-audio",
                                      audio_path=audio, model="google/test-model",
                                      system_prompt_path=prompt, max_output_tokens=700,
                                      client=fake, uploader=lambda path: calls.append(path) or "https://audio")
    assert result["overall_rationale"] == "Preserved baseline."
    assert calls == [audio]
    assert fake.endpoint == AUDIO_ENDPOINT
    assert fake.arguments["audio_url"] == "https://audio"
    assert fake.arguments["model"] == "google/test-model"
    assert fake.arguments["max_tokens"] == 700
    assert metadata["usage"]["cost"] == 0.001
    assert "fal-test-secret" not in str(fake.arguments)


def test_fal_text_mode_uses_text_endpoint_without_audio_upload(monkeypatch, tmp_path):
    monkeypatch.setenv("FAL_KEY", "fal-test-secret")
    prompt = tmp_path / "system.txt"
    prompt.write_text("Refine choreography.")
    fake = FakeFalClient()
    result, _ = refine_with_fal({"baseline": []}, mode="llm-text", system_prompt_path=prompt,
                               client=fake, uploader=lambda _: (_ for _ in ()).throw(AssertionError("upload")))
    assert result["phrases"] == []
    assert fake.endpoint == TEXT_ENDPOINT
    assert "audio_url" not in fake.arguments
