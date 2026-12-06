import copy
import json
from pathlib import Path

import pytest

from src.choreography import validate_choreography

BASE = json.loads((Path(__file__).parents[1] / "experiments/01_text_to_video.json").read_text())


def test_valid_choreography():
    assert validate_choreography(copy.deepcopy(BASE))["duration"] == 6


@pytest.mark.parametrize("change", ["overlap", "outside", "missing"])
def test_invalid_choreography(change):
    data = copy.deepcopy(BASE)
    if change == "overlap": data["choreography"][1]["start"] = 1
    if change == "outside": data["choreography"][2]["end"] = 7
    if change == "missing": del data["scene"]["camera"]
    with pytest.raises(ValueError): validate_choreography(data)
