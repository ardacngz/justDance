import base64
import json
import wave

import numpy as np
import pytest

from justdance.character.analysis_view import load_analysis
from justdance.character.config import ListenConfig
from justdance.character.fal import audio_data_uri
from justdance.character.listen import listen_and_design
from justdance.character.profile import build_profile
from justdance.character.prompt import appearance_prompt, image_prompt
from justdance.character.spec import CharacterDesign, SpecError, parse_spec

from .conftest import FIXTURES, VALID_SPEC, FakeFal

PROFILE = build_profile(load_analysis(FIXTURES / "analysis_stage1.json"))


def test_listen_sends_audio_prompt_and_model():
    fal = FakeFal()
    spec = listen_and_design(fal, ListenConfig(model="google/test-model"), "data:audio/mpeg;base64,AAA", PROFILE)
    assert spec.character.hair == "big voluminous curls"
    assert len(fal.calls) == 1
    endpoint, args = fal.calls[0]
    assert endpoint == "openrouter/router/audio"
    assert args["audio_url"].startswith("data:audio/mpeg")
    assert args["model"] == "google/test-model"
    assert args["reasoning"] is True  # newer Gemini models refuse requests without it
    assert "124 BPM" in args["prompt"]
    assert "original character" in args["system_prompt"]


def test_listen_retries_once_with_the_error():
    fal = FakeFal(replies=["not json at all", json.dumps(VALID_SPEC)])
    spec = listen_and_design(fal, ListenConfig(), "data:x", PROFILE)
    assert spec.heard.genre == "nu-disco"
    assert len(fal.calls) == 2
    assert "could not be used" in fal.calls[1][1]["prompt"]


def test_listen_gives_up_after_two_bad_replies():
    fal = FakeFal(replies=["nope", "still nope"])
    with pytest.raises(SpecError, match="2 tries"):
        listen_and_design(fal, ListenConfig(), "data:x", PROFILE)
    assert len(fal.calls) == 2


def test_audio_data_uri_is_small_mp3(tmp_path):
    path = tmp_path / "tone.wav"
    rate = 44100
    samples = (np.sin(2 * np.pi * 440 * np.arange(rate * 2) / rate) * 20000).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(samples, 2).tobytes())
    uri = audio_data_uri(path)
    assert uri.startswith("data:audio/mpeg;base64,")
    mp3 = base64.b64decode(uri.split(",", 1)[1])
    assert 0 < len(mp3) < path.stat().st_size / 10


def _design(**changes) -> CharacterDesign:
    data = {**VALID_SPEC["character"], **changes}
    return parse_spec(json.dumps({"heard": VALID_SPEC["heard"], "character": data})).character


def test_image_prompt_always_keeps_the_framing():
    for design in (_design(), _design(outfit="black leather jacket, ripped jeans, boots", accessories="")):
        prompt = image_prompt(design, "neutral_stand")
        assert "Full-body shot of one person from head to feet" in prompt
        assert "facing the camera" in prompt
        assert "arms relaxed at the sides" in prompt
        assert "Plain light-grey studio background" in prompt
        assert design.outfit in prompt


def test_image_prompt_skips_empty_accessories_and_handles_unknown_pose():
    prompt = image_prompt(_design(accessories=""), "arms_up")
    assert "Accessories" not in prompt
    assert "arms up" in prompt


def test_appearance_prompt_is_one_short_line():
    line = appearance_prompt(_design())
    assert "gold sequin crop jacket" in line and "big voluminous curls" in line
    assert "\n" not in line
