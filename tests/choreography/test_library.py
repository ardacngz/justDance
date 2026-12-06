from pathlib import Path

from justdance.choreography.library import load_library, movement_catalog

ROOT = Path(__file__).parents[2]


def test_shared_library_is_loaded_without_competing_definitions():
    library = load_library(ROOT / "moves.json")
    assert len(library.moves) == 100
    assert all(isinstance(move.id, int) and move.counts == 8 for move in library.moves)
    assert len({move.id for move in library.moves}) == 100
    catalog = movement_catalog(library, posture="standing", max_difficulty=3)
    assert catalog
    assert all("motion_prompt" not in move for move in catalog)


def test_flip_pairs_preserve_canonical_ids():
    library = load_library(ROOT / "moves.json")
    for move in library.moves:
        mirror = library.mirror_id(move.id)
        if mirror is not None:
            assert library.mirror_id(mirror) == move.id
