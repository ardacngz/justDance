"""Tests for the coach design time limit and the default coach (limits.py, stage.py).

A SlowFal stands in for fal and sleeps on the audio call, so a tiny limit
(fractions of a second) runs out quickly. No test reaches fal.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest

from justdance.character.config import CharacterConfig
from justdance.character.limits import (
    TIMES_FILE, choose_time_limit, is_default, record_design_time, save_as_default)
from justdance.character.stage import run_character_stage
from justdance.schemas.character import CharacterFile

from .conftest import FIXTURES, FakeDetector, FakeFal

AUDIO = "data:audio/mpeg;base64,AAA"


class SlowFal(FakeFal):
    """FakeFal whose audio call takes `delay` seconds."""

    def __init__(self, delay: float, **kwargs):
        super().__init__(**kwargs)
        self.delay = delay

    def run(self, endpoint, arguments):
        if "audio_url" in arguments:
            time.sleep(self.delay)
        return super().run(endpoint, arguments)


def make_run(root: Path, name: str = "test-song") -> Path:
    d = root / "runs" / name
    d.mkdir(parents=True)
    shutil.copy(FIXTURES / "analysis_stage1.json", d / "analysis.json")
    (d / "input.wav").write_bytes(b"unused: tests pass audio_uri")
    return d


def config_with_default(default_dir: Path) -> CharacterConfig:
    c = CharacterConfig()
    c.limits.default_coach_dir = str(default_dir)
    return c


@pytest.fixture
def default_dir(tmp_path) -> Path:
    """A default coach made the normal way: design one, then save it as the default."""
    src = make_run(tmp_path / "make-default", "default-song")
    run_character_stage(src, FakeFal(), FakeDetector(), CharacterConfig(), log=lambda _: None, audio_uri=AUDIO)
    return save_as_default(src, tmp_path / "default_coach")


# ------------------------------------------------------------ choosing the limit


def write_times(path: Path, seconds: list[float], timed_out: bool = False) -> None:
    for s in seconds:
        record_design_time(path, s, "song", timed_out=timed_out)


def test_no_history_uses_the_short_limit(tmp_path):
    assert choose_time_limit(tmp_path / TIMES_FILE, 90, 120)[0] == 90


def test_fast_designs_keep_the_short_limit(tmp_path):
    f = tmp_path / TIMES_FILE
    write_times(f, [40, 55, 60])
    assert choose_time_limit(f, 90, 120)[0] == 90


def test_designs_close_to_the_limit_switch_to_the_long_limit(tmp_path):
    f = tmp_path / TIMES_FILE
    write_times(f, [70, 72, 75])  # average 72 s > 75% of 90 s
    limit, why = choose_time_limit(f, 90, 120)
    assert limit == 120 and "too close to 90 s" in why


def test_fewer_than_three_designs_are_not_enough_to_switch(tmp_path):
    f = tmp_path / TIMES_FILE
    write_times(f, [85, 88])
    assert choose_time_limit(f, 90, 120)[0] == 90


def test_repeated_timeouts_move_the_limit_up(tmp_path):
    f = tmp_path / TIMES_FILE
    write_times(f, [90, 90, 90], timed_out=True)
    assert choose_time_limit(f, 90, 120)[0] == 120


def test_only_the_last_ten_designs_count(tmp_path):
    f = tmp_path / TIMES_FILE
    write_times(f, [100] * 5 + [30] * 10)  # old slow runs are forgotten
    assert choose_time_limit(f, 90, 120)[0] == 90


def test_zero_means_no_limit_and_bad_lines_are_ignored(tmp_path):
    f = tmp_path / TIMES_FILE
    f.write_text("not json\n{}\n")
    assert choose_time_limit(f, 0, 120)[0] == 0
    assert choose_time_limit(f, 90, 120)[0] == 90


# ------------------------------------------------------------ the stage


def test_slow_design_falls_back_to_the_default_coach(tmp_path, default_dir):
    run_dir = make_run(tmp_path)
    fal, logs = SlowFal(delay=0.6), []
    result = run_character_stage(run_dir, fal, FakeDetector(), config_with_default(default_dir),
                                 log=logs.append, audio_uri=AUDIO, time_limit_s=0.2)

    assert (run_dir / "coach.png").read_bytes() == (default_dir / "coach.png").read_bytes()
    saved = CharacterFile.model_validate_json((run_dir / "character.json").read_text())
    assert saved == result and is_default(saved)
    assert saved.song.slug == "test-song"  # this song, not the song the default came from
    assert "took longer than the" in saved.warnings[0] and "--reroll" in saved.warnings[0]
    assert any("using the default coach" in line for line in logs)

    entry = json.loads((run_dir.parent / TIMES_FILE).read_text().splitlines()[-1])
    assert entry["timed_out"] and entry["seconds"] == 0.2


def test_late_design_stops_and_never_overwrites_the_default(tmp_path, default_dir):
    run_dir = make_run(tmp_path)
    fal = SlowFal(delay=0.4)
    run_character_stage(run_dir, fal, FakeDetector(), config_with_default(default_dir),
                        log=lambda _: None, audio_uri=AUDIO, time_limit_s=0.1)
    time.sleep(0.8)  # let the worker finish its audio call
    assert not [c for c in fal.calls if "num_images" in c[1]]  # stopped before any image call
    assert (run_dir / "coach.png").read_bytes() == (default_dir / "coach.png").read_bytes()


def test_without_a_default_coach_it_waits_for_the_design(tmp_path):
    run_dir = make_run(tmp_path)
    logs = []
    result = run_character_stage(run_dir, SlowFal(delay=0.3), FakeDetector(),
                                 config_with_default(tmp_path / "missing"), log=logs.append,
                                 audio_uri=AUDIO, time_limit_s=0.1)
    assert not is_default(result) and result.image.checks.passed
    assert any("no default coach" in line and "waiting" in line for line in logs)


def test_finished_design_records_its_time(tmp_path):
    run_dir = make_run(tmp_path)
    run_character_stage(run_dir, FakeFal(), FakeDetector(), CharacterConfig(), log=lambda _: None,
                        audio_uri=AUDIO)
    entry = json.loads((run_dir.parent / TIMES_FILE).read_text().splitlines()[-1])
    assert entry["song"] == "test-song" and not entry["timed_out"] and entry["seconds"] < 5


def test_default_coach_is_cached_and_reroll_designs_a_real_one(tmp_path, default_dir):
    run_dir = make_run(tmp_path)
    config = config_with_default(default_dir)
    run_character_stage(run_dir, SlowFal(delay=0.4), FakeDetector(), config, log=lambda _: None,
                        audio_uri=AUDIO, time_limit_s=0.1)
    again = FakeFal()
    assert is_default(run_character_stage(run_dir, again, FakeDetector(), config, log=lambda _: None,
                                          audio_uri=AUDIO))
    assert again.calls == []  # cached, nothing sent
    rerolled = run_character_stage(run_dir, FakeFal(), FakeDetector(), config, log=lambda _: None,
                                   audio_uri=AUDIO, reroll=True)
    assert not is_default(rerolled)


def test_no_limit_runs_the_design_directly(tmp_path):
    run_dir = make_run(tmp_path)
    result = run_character_stage(run_dir, SlowFal(delay=0.2), FakeDetector(), CharacterConfig(),
                                 log=lambda _: None, audio_uri=AUDIO, time_limit_s=0)
    assert not is_default(result)


# ------------------------------------------------------------ save as default


def test_save_as_default_copies_coach_and_character(tmp_path, default_dir):
    assert (default_dir / "coach.png").is_file()
    assert CharacterFile.model_validate_json((default_dir / "character.json").read_text())


def test_a_default_coach_cannot_become_the_default(tmp_path, default_dir):
    run_dir = make_run(tmp_path)
    run_character_stage(run_dir, SlowFal(delay=0.4), FakeDetector(), config_with_default(default_dir),
                        log=lambda _: None, audio_uri=AUDIO, time_limit_s=0.1)
    with pytest.raises(ValueError, match="already the default"):
        save_as_default(run_dir, tmp_path / "other_default")


def test_save_as_default_needs_a_coach(tmp_path):
    with pytest.raises(FileNotFoundError, match="no coach yet"):
        save_as_default(make_run(tmp_path), tmp_path / "d")
