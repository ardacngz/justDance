import json

from justdance.character.config import CharacterConfig, load_config
from justdance.character.default import DEFAULT_DIR
from justdance.character.stage import run_character_stage
from justdance.schemas.character import CharacterFile

from .conftest import FakeDetector, FakeFal


def test_shipped_config_designs_a_coach_per_song():
    assert load_config().coach.mode == "design"
    assert CharacterConfig().coach.mode == "default"  # without a config file: no fal calls"


def test_default_coach_assets_are_valid():
    assert (DEFAULT_DIR / "coach.png").stat().st_size > 10_000
    character = CharacterFile.model_validate_json((DEFAULT_DIR / "character.json").read_text())
    assert character.image.checks.passed
    assert "default coach" in character.warnings[0]


def test_default_mode_copies_the_coach_without_fal(run_dir):
    result = run_character_stage(run_dir, None, None, CharacterConfig(), log=lambda _: None)

    assert (run_dir / "coach.png").read_bytes() == (DEFAULT_DIR / "coach.png").read_bytes()
    saved = CharacterFile.model_validate_json((run_dir / "character.json").read_text())
    analysis = json.loads((run_dir / "analysis.json").read_text())
    assert saved == result
    assert saved.song.slug == analysis["song"]["slug"]
    assert saved.song.sha256 == analysis["song"]["sha256"]
    assert saved.appearance_prompt.startswith("the dancer wears a plain fitted white t-shirt")
    status = json.loads((run_dir / "coach_status.json").read_text())
    assert status["status"] == "done" and status["message"] == "Using the default coach" and status["default"]


def test_default_mode_keeps_an_existing_coach_unless_reroll(run_dir):
    (run_dir / "coach.png").write_bytes(b"a coach designed earlier")
    designed = CharacterFile.model_validate_json((DEFAULT_DIR / "character.json").read_text())
    designed.character.hair = "silver buzz cut"
    (run_dir / "character.json").write_text(designed.model_dump_json())

    kept = run_character_stage(run_dir, None, None, CharacterConfig(), log=lambda _: None)
    assert kept.character.hair == "silver buzz cut"
    assert (run_dir / "coach.png").read_bytes() == b"a coach designed earlier"

    replaced = run_character_stage(run_dir, None, None, CharacterConfig(), reroll=True, log=lambda _: None)
    assert replaced.character.hair.startswith("dark hair pulled straight back")
    assert (run_dir / "coach.png").read_bytes() == (DEFAULT_DIR / "coach.png").read_bytes()


def test_design_flag_still_designs_a_coach(run_dir):
    fal = FakeFal()
    result = run_character_stage(run_dir, fal, FakeDetector(), CharacterConfig(), design=True,
                                 log=lambda _: None, audio_uri="data:audio/mpeg;base64,AAA")
    assert any("audio_url" in args for _, args in fal.calls)
    assert result.character.hair == "big voluminous curls"
