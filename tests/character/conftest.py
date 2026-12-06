from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from justdance.character.checks import Landmark
from justdance.character.config import CharacterConfig

FIXTURES = Path(__file__).parent / "fixtures"

VALID_SPEC = {
    "heard": {
        "genre": "nu-disco",
        "era": "late 1970s revival",
        "mood": ["joyful", "glamorous"],
        "lead_instruments": ["bass guitar", "strings"],
        "vocals": "female lead",
        "cultural_style": None,
    },
    "character": {
        "summary": "glam roller-disco dancer in gold and teal",
        "outfit": "gold sequin crop jacket, teal flared trousers, white platform sneakers",
        "palette": ["#d4a72c", "#1F8A8A", "#F4F1EA"],
        "hair": "big voluminous curls",
        "accessories": "round tinted sunglasses",
        "attitude": "confident, playful",
        "why": "four-on-the-floor bass and string stabs read as 70s disco",
    },
}


def standing_pose(overrides: dict[int, tuple[float, float, float]] | None = None) -> list[Landmark]:
    """33 mediapipe landmarks for a person standing upright, facing the camera."""
    pose = [Landmark(0.5, 0.5, 0.9) for _ in range(33)]
    points = {
        0: (0.50, 0.15, 0.99),  # nose
        11: (0.42, 0.30, 0.99),
        12: (0.58, 0.30, 0.99),  # shoulders
        13: (0.41, 0.43, 0.99),
        14: (0.59, 0.43, 0.99),  # elbows
        15: (0.42, 0.56, 0.99),
        16: (0.58, 0.56, 0.99),  # wrists, arms down at the sides
        23: (0.45, 0.55, 0.99),
        24: (0.55, 0.55, 0.99),  # hips
        25: (0.455, 0.74, 0.99),
        26: (0.545, 0.74, 0.99),  # knees
        27: (0.45, 0.92, 0.95),
        28: (0.55, 0.92, 0.95),  # ankles, hip-width apart
    }
    for idx, value in {**points, **(overrides or {})}.items():
        pose[idx] = Landmark(*value)
    return pose


def write_plain_image(path: Path) -> None:
    Image.new("RGB", (320, 180), (200, 200, 200)).save(path)


def write_busy_image(path: Path) -> None:
    rng = np.random.default_rng(0)
    Image.fromarray(rng.integers(0, 255, (180, 320, 3), dtype=np.uint8)).save(path)


class FakeDetector:
    """Returns poses by image file name; anything unlisted gets one standing person."""

    def __init__(self, by_name: dict[str, list[list[Landmark]]] | None = None):
        self.by_name = by_name or {}

    def detect(self, image_path: Path):
        return self.by_name.get(image_path.name, [standing_pose()])


class FakeFal:
    """Records calls. Audio endpoint replies come from `replies`; images are plain PNGs."""

    def __init__(self, replies: list[str] | None = None, busy_images: set[int] | None = None,
                 symmetry: list[str] | None = None):
        self.replies = list(replies or [json.dumps(VALID_SPEC)])
        # replies to the symmetry check, in order; symmetric once these run out
        self.symmetry = list(symmetry or [])
        self.busy_images = busy_images or set()  # global image numbers to draw as noise
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._image_count = 0

    def run(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((endpoint, arguments))
        if "audio_url" in arguments:
            return {"output": self.replies.pop(0), "usage": {}}
        if "image_urls" in arguments:
            reply = self.symmetry.pop(0) if self.symmetry else '{"symmetric": true, "one_sided": []}'
            return {"output": reply, "usage": {}}
        images = []
        for _ in range(arguments["num_images"]):
            images.append({"url": f"fake://{self._image_count}", "content_type": "image/png"})
            self._image_count += 1
        return {"images": images, "seed": 42}

    def download(self, url: str, dest: Path) -> None:
        number = int(url.removeprefix("fake://"))
        (write_busy_image if number in self.busy_images else write_plain_image)(dest)


@pytest.fixture
def config() -> CharacterConfig:
    """The multi-candidate setup most stage tests exercise: 3 images per round, 2 rounds.

    The shipped default is 1 image per round (see test_faster.py)."""
    c = CharacterConfig()
    c.coach.mode = "design"  # these tests are about designing; default mode has its own tests
    c.image.num_candidates, c.image.max_rounds = 3, 2
    return c


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    d = tmp_path / "runs" / "test-song"
    d.mkdir(parents=True)
    shutil.copy(FIXTURES / "analysis_stage1.json", d / "analysis.json")
    (d / "input.wav").write_bytes(b"not used: tests pass audio_uri directly")
    return d
