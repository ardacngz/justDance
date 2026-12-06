"""The coach must look the same when mirrored: design rules, image prompt and the vision check."""

import json

from justdance.character.config import CharacterConfig, SymmetryConfig
from justdance.character.listen import SYSTEM_PROMPT
from justdance.character.prompt import image_prompt
from justdance.character.spec import CharacterDesign
from justdance.character.stage import SAFE_HAIR, SAFE_SHORT_HAIR, run_character_stage, safer_design
from justdance.character.symmetry import judge_symmetry, parse_verdict

from .conftest import FakeDetector, FakeFal, write_plain_image

ONE_SIDED = '{"symmetric": false, "one_sided": ["gold cuff on the left wrist"]}'


def test_designer_and_image_prompt_ask_for_symmetry():
    assert "Mirror-symmetric" in SYSTEM_PROMPT and "No long ponytails" in SYSTEM_PROMPT
    design = CharacterDesign(summary="s", outfit="o", palette=["#000000", "#111111", "#222222"],
                             hair="h", attitude="a", why="w")
    prompt = image_prompt(design, "neutral_stand")
    assert "nothing over the shoulders" in prompt and "both wrists" in prompt
    assert "symmetric" not in prompt and "mirror" not in prompt  # these make flux draw copies


def test_parse_verdict():
    assert parse_verdict('```json\n{"symmetric": true, "one_sided": []}\n```').symmetric
    verdict = parse_verdict("Here: " + ONE_SIDED)
    assert not verdict.symmetric and verdict.one_sided == ["gold cuff on the left wrist"]
    # a listed detail wins over a contradictory "symmetric": true
    assert not parse_verdict('{"symmetric": true, "one_sided": ["logo"]}').symmetric


def test_judge_sends_the_image_and_never_blocks_on_errors(tmp_path):
    path = tmp_path / "coach.png"
    write_plain_image(path)
    fal = FakeFal(symmetry=[ONE_SIDED])
    verdict = judge_symmetry(fal, SymmetryConfig(), path)
    endpoint, args = fal.calls[0]
    assert endpoint == "openrouter/router/vision" and args["image_urls"][0].startswith("data:image/jpeg;base64,")
    assert not verdict.symmetric and verdict.checked

    broken = judge_symmetry(FakeFal(symmetry=["not json"]), SymmetryConfig(), path)
    assert broken.symmetric and not broken.checked and broken.error


def test_one_sided_image_is_retried_without_accessories(run_dir, config):
    config.image.num_candidates = 1
    fal = FakeFal(symmetry=[ONE_SIDED])  # first image one-sided, second symmetric
    result = run_character_stage(run_dir, fal, FakeDetector(), config, log=lambda _: None,
                                 audio_uri="data:audio/mpeg;base64,AAA", design=True)

    image_prompts = [args["prompt"] for _, args in fal.calls if "num_images" in args]
    assert len(image_prompts) == 2
    assert "Accessories: round tinted sunglasses" in image_prompts[0]
    assert "Accessories" not in image_prompts[1] and "bare wrists, no bracelets" in image_prompts[1]
    assert result.image.file == "coach.png" and result.image.checks.passed and result.warnings == []
    assert result.character.accessories == "" and result.image.prompt == image_prompts[1]
    scores = json.loads((run_dir / "coach_candidates" / "scores.json").read_text())
    assert scores["round0_0.png"]["one_sided"] == ["gold cuff on the left wrist"]
    assert scores["round1_0.png"]["chosen"] and scores["round1_0.png"]["symmetry_checked"]


def test_symmetry_check_can_be_switched_off(run_dir, config):
    config.symmetry.enabled = False
    fal = FakeFal(symmetry=[ONE_SIDED])
    run_character_stage(run_dir, fal, FakeDetector(), config, log=lambda _: None,
                        audio_uri="data:audio/mpeg;base64,AAA", design=True)
    assert not any("image_urls" in args for _, args in fal.calls)


def test_shipped_config_checks_symmetry():
    from justdance.character.config import load_config
    assert load_config().symmetry.enabled and CharacterConfig().symmetry.enabled


def test_safer_design_changes_what_was_one_sided():
    design = CharacterDesign(summary="s", outfit="o", palette=["#000000", "#111111", "#222222"],
                             hair="long braid", accessories="gold cuffs", attitude="a", why="w")
    assert safer_design(design, []) is design
    hair = safer_design(design, ["braid falling over her left shoulder"])
    assert hair.hair == SAFE_HAIR and hair.accessories == "gold cuffs"
    cuff = safer_design(design, ["gold cuff on the left wrist"])
    assert cuff.hair == "long braid" and cuff.accessories == ""
    both = safer_design(design, ["ponytail to the right", "logo on the top"])
    assert both.hair == SAFE_HAIR and both.accessories == ""
    assert safer_design(both, ["ponytail to the right"]) is both  # nothing left to change


def test_men_get_a_buzz_cut_instead_of_a_bun():
    man = CharacterDesign(person="a man in his 30s with tan skin and a slim build", summary="s", outfit="o",
                          palette=["#000000", "#111111", "#222222"], hair="side-swept quiff", attitude="a", why="w")
    assert safer_design(man, ["hair swept to his left"]).hair == SAFE_SHORT_HAIR
