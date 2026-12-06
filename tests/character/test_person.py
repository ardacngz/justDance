"""Who the coach is: drawn at random, never from the song (person.py)."""

import random
import re

from justdance.character.person import draw_person
from justdance.character.prompt import appearance_prompt, image_prompt
from justdance.character.spec import CharacterDesign
from justdance.character.stage import run_character_stage

from .conftest import FakeDetector, FakeFal


def design(person="a man in his 30s with warm olive skin and a muscular build"):
    return CharacterDesign(person=person, summary="s", outfit="o", palette=["#000000", "#111111", "#222222"],
                           hair="h", attitude="a", why="w")


def test_people_vary():
    people = {draw_person(random.Random(seed)) for seed in range(200)}
    assert len(people) > 100
    assert any(p.startswith("a man") for p in people) and any(p.startswith("a woman") for p in people)


def test_image_prompt_starts_with_the_person_and_has_no_gendered_framing():
    prompt = image_prompt(design(), "neutral_stand")
    assert prompt.startswith("Photo of a single person, a man in his 30s with warm olive skin and a muscular build.")
    framing = prompt.split("An original dance coach:")[0]
    assert not re.search(r"\b(she|her|he|his)\b", framing.replace("in his 30s", ""), re.IGNORECASE)
    assert appearance_prompt(design()).startswith("the dancer is a man in his 30s")


def test_stage_draws_a_person_and_gemini_designs_for_them(run_dir, config):
    fal = FakeFal()
    result = run_character_stage(run_dir, fal, FakeDetector(), config, log=lambda _: None,
                                 audio_uri="data:audio/mpeg;base64,AAA", design=True)
    listen_prompt = next(args["prompt"] for _, args in fal.calls if "audio_url" in args)
    person = re.search(r"The coach is (a (?:man|woman) [^.]+)\.", listen_prompt).group(1)
    # the fake reply has no person, so the drawn one is kept
    assert result.character.person == person
    image = next(args["prompt"] for _, args in fal.calls if "num_images" in args)
    assert image.startswith(f"Photo of a single person, {person}.")


def test_config_can_fix_the_person(run_dir, config):
    config.coach.person = "a woman in her 30s with medium brown skin and an athletic build"
    fal = FakeFal()
    result = run_character_stage(run_dir, fal, FakeDetector(), config, log=lambda _: None,
                                 audio_uri="data:audio/mpeg;base64,AAA", design=True)
    assert result.character.person == config.coach.person
    assert "The coach is a woman in her 30s with medium brown skin" in fal.calls[0][1]["prompt"]
