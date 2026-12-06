from pathlib import Path
from justdance.choreography.library import load_library
from justdance.choreography.transitions import compatible

def test_neutral_library_moves_transition_semantically():
    library = load_library(Path(__file__).parents[2] / "moves.json")
    for left in library.moves:
        for right in library.moves:
            if left.end_pose == right.start_pose:
                assert compatible(left, right)

def test_transition_rejects_pose_mismatch():
    library = load_library(Path(__file__).parents[2] / "moves.json")
    neutral = next(m for m in library.moves if m.end_pose != "arms_up")
    bad = neutral.model_copy(update={"start_pose": "arms_up"})
    assert not compatible(neutral, bad)
