from justdance.choreography.library import load_library
from justdance.choreography.loader import load_analysis
from justdance.choreography.mapping import load_mapping
from justdance.choreography.planner import plan_choreography
from justdance.video_prompt import build_video_prompt


def test_prompt_uses_canonical_actions_and_timestamps():
    analysis = load_analysis("analysis/examples/analysis.example.json")
    library = load_library("moves.json")
    mapping = load_mapping("assets/choreography/mapping_rules.json")
    choreography = plan_choreography(analysis, library, mapping, seed=42)
    prompt = build_video_prompt(choreography, library)
    first = next(move for phrase in choreography.phrases for move in phrase.moves)
    canonical = library.by_id()[first.move_id]
    assert "Image 1" in prompt and "Audio 1" in prompt
    assert f"{first.start_time:.3f}–{first.end_time:.3f}s" in prompt
    assert canonical.definition in prompt
    assert "No camera movement" in prompt
