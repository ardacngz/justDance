from pathlib import Path
from justdance.choreography.library import load_library, mirror_move

ROOT = Path(__file__).parents[2]

def test_library_validates_all_action_coverage_and_mirrors():
    library = load_library(ROOT / "assets/choreography/dance_moves.json")
    assert 15 <= len(library.moves) <= 22
    for move in library.moves:
        assert sum(a.duration_beats for a in move.steps) == move.duration_beats
        if move.mirrorable:
            assert mirror_move(move, library).mirror_id == move.id

def test_mirror_pairs_use_opposite_semantics():
    library = load_library(ROOT / "assets/choreography/dance_moves.json")
    right = next(m for m in library.moves if m.id == "step_touch_right")
    left = mirror_move(right, library)
    assert right.net_displacement["x_steps"] == -left.net_displacement["x_steps"]
    assert "right" in right.steps[0].feet.lower()
    assert "left" in left.steps[0].feet.lower()
