import json
from pathlib import Path

import pytest

from justdance.character.__main__ import resolve_run_dir
from justdance.runs import song_id
from justdance.character.stage import run_character_stage
from justdance.schemas.character import CharacterFile

from justdance.character.checks import L_ANKLE, NOSE, R_ANKLE

from .conftest import VALID_SPEC, FakeDetector, FakeFal, standing_pose

AUDIO = "data:audio/mpeg;base64,AAA"


def _run(run_dir, fal, config, detector=None, **kwargs):
    return run_character_stage(
        run_dir, fal, detector or FakeDetector(), config, log=lambda _: None, audio_uri=AUDIO, **kwargs
    )


def _image_calls(fal):
    return [c for c in fal.calls if "num_images" in c[1]]


def test_happy_path_writes_coach_and_valid_character_json(run_dir, config):
    fal = FakeFal()
    result = _run(run_dir, fal, config)

    assert (run_dir / "coach.png").exists()
    saved = CharacterFile.model_validate_json((run_dir / "character.json").read_text())
    assert saved == result
    assert saved.song.slug == "test-song"
    assert saved.image.checks.passed
    assert saved.warnings == []
    assert "Full-body shot" in saved.image.prompt
    assert saved.appearance_prompt
    # every candidate of the round is checked and scored; one round was enough
    assert len(_image_calls(fal)) == 1
    scores = json.loads((run_dir / "coach_candidates" / "scores.json").read_text())
    assert list(scores) == ["round0_0.png", "round0_1.png", "round0_2.png"]
    assert sum(entry["chosen"] for entry in scores.values()) == 1
    assert all(0 <= entry["stance"] <= 1 for entry in scores.values())


def test_skips_candidate_that_fails_a_check(run_dir, config):
    # image 0 has a busy background, images 1 and 2 are good
    fal = FakeFal(busy_images={0})
    _run(run_dir, fal, config)
    scores = json.loads((run_dir / "coach_candidates" / "scores.json").read_text())
    assert scores["round0_0.png"]["plain_background"] is False
    assert scores["round0_0.png"]["chosen"] is False
    assert scores["round0_1.png"]["chosen"] or scores["round0_2.png"]["chosen"]


def test_picks_the_passing_candidate_closest_to_the_neutral_stance(run_dir, config):
    # all three pass the checks; 0 has crossed legs, 1 turns its head, 2 is the neutral stance
    detector = FakeDetector(
        {
            "round0_0.png": [standing_pose({L_ANKLE: (0.53, 0.92, 0.95), R_ANKLE: (0.47, 0.92, 0.95)})],
            "round0_1.png": [standing_pose({NOSE: (0.56, 0.15, 0.99)})],
            "round0_2.png": [standing_pose()],
        }
    )
    result = _run(run_dir, FakeFal(), config, detector=detector)
    scores = json.loads((run_dir / "coach_candidates" / "scores.json").read_text())
    assert all(scores[f"round0_{i}.png"]["upright"] for i in range(3))
    assert scores["round0_2.png"]["chosen"]
    assert scores["round0_2.png"]["stance"] > max(scores["round0_0.png"]["stance"], scores["round0_1.png"]["stance"])
    assert result.image.checks.passed and result.warnings == []


def test_second_round_when_first_round_fails(run_dir, config):
    fal = FakeFal(busy_images={0, 1, 2})  # all of round 0 busy, round 1 fine
    result = _run(run_dir, fal, config)
    assert len(_image_calls(fal)) == 2
    assert result.image.checks.passed and result.warnings == []


def test_keeps_best_and_warns_when_nothing_passes(run_dir, config):
    # nobody is detected in any image; background is the only check that can pass
    detector = FakeDetector({f"round{r}_{i}.png": [] for r in range(2) for i in range(3)})
    fal = FakeFal(busy_images={0, 1, 2, 4, 5})  # only image 3 (round1_0) has a plain background
    result = _run(run_dir, fal, config, detector=detector)
    assert len(_image_calls(fal)) == config.image.max_rounds
    assert result.image.checks.score == 1
    assert (run_dir / "coach.png").read_bytes() == (run_dir / "coach_candidates" / "round1_0.png").read_bytes()
    assert "no candidate passed" in result.warnings[0]
    assert "one_person" in result.warnings[0]


def _spec_reply(**character_changes) -> str:
    return json.dumps({"heard": VALID_SPEC["heard"], "character": {**VALID_SPEC["character"], **character_changes}})


def test_cached_coach_is_reused_and_reroll_makes_a_new_one(run_dir, config):
    fal = FakeFal(replies=[_spec_reply(), _spec_reply(hair="silver buzz cut")])
    _run(run_dir, fal, config)
    calls_after_first = len(fal.calls)

    _run(run_dir, fal, config)
    assert len(fal.calls) == calls_after_first  # cached: no new fal calls

    result = _run(run_dir, fal, config, reroll=True)
    assert len(fal.calls) > calls_after_first
    assert result.character.hair == "silver buzz cut"


def test_cache_ignored_when_song_changed(run_dir, config):
    fal = FakeFal(replies=[_spec_reply(), _spec_reply()])
    _run(run_dir, fal, config)
    analysis = json.loads((run_dir / "analysis.json").read_text())
    analysis["song"]["sha256"] = "b" * 64
    (run_dir / "analysis.json").write_text(json.dumps(analysis))

    calls_before = len(fal.calls)
    result = _run(run_dir, fal, config)
    assert len(fal.calls) > calls_before
    assert result.song.sha256 == "b" * 64


def test_missing_analysis_says_run_analysis_first(tmp_path, config):
    empty = tmp_path / "runs" / "nothing"
    empty.mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="analysis stage first"):
        _run(empty, FakeFal(), config)


def test_resolve_run_dir(tmp_path):
    runs = tmp_path / "runs"
    (runs / "my-song-0a1b2c3d").mkdir(parents=True)
    assert resolve_run_dir(runs / "my-song-0a1b2c3d", runs) == runs / "my-song-0a1b2c3d"

    song = tmp_path / "songs" / "My Song.mp3"
    song.parent.mkdir()
    song.write_bytes(b"fake mp3")
    assert resolve_run_dir(song, runs) == runs / song_id(song)
    assert song_id(song).startswith("my-song-")
