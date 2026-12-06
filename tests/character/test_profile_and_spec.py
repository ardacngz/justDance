import json

import pytest

from justdance.character.analysis_view import load_analysis
from justdance.character.profile import build_profile
from justdance.character.spec import SpecError, parse_spec

from .conftest import FIXTURES, VALID_SPEC


def test_profile_from_stage1_only_has_no_optional_facts():
    profile = build_profile(load_analysis(FIXTURES / "analysis_stage1.json"))
    assert profile.bpm == 124.0
    assert profile.meter == 4
    assert profile.n_counts8 == 8
    assert profile.energy_mean is None
    assert profile.section_labels is None
    assert profile.lead_instruments is None
    facts = profile.as_prompt_facts()
    assert "124 BPM" in facts
    assert "Loudness" not in facts and "Sections" not in facts and "instruments" not in facts


def test_profile_uses_extras_when_present_and_ignores_unknown_fields():
    profile = build_profile(load_analysis(FIXTURES / "analysis_with_extras.json"))
    assert profile.energy_mean == pytest.approx(0.5875, abs=1e-3)
    assert profile.energy_range == pytest.approx(0.8)
    assert profile.section_labels == ["intro", "chorus", "outro"]
    assert profile.has_drop is True
    assert profile.lead_instruments == ["drums", "bass", "vocals"]
    facts = profile.as_prompt_facts()
    assert "drop" in facts and "drums, bass, vocals" in facts


def test_tempo_warnings_reach_the_prompt():
    analysis = load_analysis(FIXTURES / "analysis_stage1.json")
    analysis.warnings = ["tempo outside 70-180 BPM"]
    assert "unreliable" in build_profile(analysis).as_prompt_facts()


def test_parse_plain_json_and_normalises_palette():
    spec = parse_spec(json.dumps(VALID_SPEC))
    assert spec.character.palette == ["#D4A72C", "#1F8A8A", "#F4F1EA"]


@pytest.mark.parametrize(
    "wrap",
    [
        lambda s: f"```json\n{s}\n```",
        lambda s: f"```\n{s}\n```",
        lambda s: f"Here is the coach:\n{s}\nHope it fits!",
    ],
)
def test_parse_tolerates_fences_and_chatter(wrap):
    assert parse_spec(wrap(json.dumps(VALID_SPEC))).heard.genre == "nu-disco"


def test_parse_rejects_bad_palette():
    bad = json.loads(json.dumps(VALID_SPEC))
    bad["character"]["palette"] = ["gold", "teal", "white"]
    with pytest.raises(SpecError, match="RRGGBB"):
        parse_spec(json.dumps(bad))


def test_parse_rejects_missing_field():
    bad = json.loads(json.dumps(VALID_SPEC))
    del bad["character"]["outfit"]
    with pytest.raises(SpecError, match="outfit"):
        parse_spec(json.dumps(bad))


def test_parse_rejects_non_json():
    with pytest.raises(SpecError, match="not valid JSON"):
        parse_spec("I think this song is disco.")
