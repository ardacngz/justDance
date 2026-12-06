import copy
import json
from pathlib import Path

from src.prompt_builder import build_prompt


def test_prompt_is_deterministic_and_timestamped():
    data = json.loads((Path(__file__).parents[1] / "experiments/01_text_to_video.json").read_text())
    assert build_prompt(data) == build_prompt(copy.deepcopy(data))
    assert "0–2 seconds" in build_prompt(data)
    assert "fixed frontal full-body view" in build_prompt(data)
