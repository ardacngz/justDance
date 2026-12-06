import json

import pytest

from justdance.character.spec import SpecError
from justdance.character.stage import run_character_stage
from justdance.character.status import STATUS_FILE

from .conftest import FakeDetector, FakeFal

AUDIO = "data:audio/mpeg;base64,AAA"


def _run(run_dir, fal, config, detector=None, **kwargs):
    return run_character_stage(
        run_dir, fal, detector or FakeDetector(), config, log=lambda _: None, audio_uri=AUDIO, **kwargs
    )


def _status(run_dir):
    return json.loads((run_dir / STATUS_FILE).read_text())


class SpyDetector(FakeDetector):
    """Records coach_status.json each time an image is checked."""

    def __init__(self, run_dir):
        super().__init__()
        self.run_dir = run_dir
        self.seen = []

    def detect(self, image_path):
        self.seen.append(_status(self.run_dir))
        return super().detect(image_path)


def test_status_ends_done_with_full_progress(run_dir, config):
    _run(run_dir, FakeFal(), config)
    status = _status(run_dir)
    assert status["status"] == "done"
    assert status["step"] == "done"
    assert status["progress"] == 1.0
    assert status["message"] == "Coach ready"
    assert status["error"] is None
    assert status["started_at"] and status["finished_at"]
    assert status["candidates"] == {"generated": 3, "checked": 3, "passed": 3}


def test_status_is_written_while_images_are_checked(run_dir, config):
    detector = SpyDetector(run_dir)
    _run(run_dir, FakeFal(), config, detector=detector)
    assert [s["message"] for s in detector.seen] == [
        "Checking image 1 of 3 (round 1 of 2)",
        "Checking image 2 of 3 (round 1 of 2)",
        "Checking image 3 of 3 (round 1 of 2)",
    ]
    assert all(s["status"] == "running" and s["step"] == "checking" for s in detector.seen)
    progress = [s["progress"] for s in detector.seen]
    assert progress == sorted(progress) and 0.35 < progress[0] < progress[-1] < 0.95


def test_status_says_failed_with_the_error(run_dir, config):
    fal = FakeFal(replies=["not json", "still not json"])
    with pytest.raises(SpecError):
        _run(run_dir, fal, config)
    status = _status(run_dir)
    assert status["status"] == "failed"
    assert status["step"] == "listening"
    assert status["error"]
    assert status["finished_at"]


def test_cached_coach_leaves_the_status_alone(run_dir, config):
    _run(run_dir, FakeFal(), config)
    before = (run_dir / STATUS_FILE).read_text()
    _run(run_dir, FakeFal(), config)
    assert (run_dir / STATUS_FILE).read_text() == before
