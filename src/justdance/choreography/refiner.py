"""LLM proposal validation and local reconstruction of canonical choreography."""
from copy import deepcopy

from justdance.schemas.choreography import Action, Choreography, MoveInstance, Phrase, RefinementResponse
from .library import movement_catalog
from .timing import beat_boundary_times, span_times
from .validator import validate_choreography


def proposal_payload(analysis, library, baseline, difficulty, posture):
    cap = {"easy": 1, "medium": 2, "hard": 3}[difficulty]
    return {
        "analysis": analysis.model_dump(mode="json"),
        "movement_library": movement_catalog(library, posture=posture, max_difficulty=cap),
        "baseline_choreography": [{
            "phrase_id": p.phrase_id, "start_beat": p.start_beat, "end_beat": p.end_beat,
            "energy": p.energy, "moves": [{"move_id": m.move_id, "start_beat": m.start_beat,
                                            "end_beat": m.end_beat} for m in p.moves],
        } for p in baseline.phrases],
        "difficulty": difficulty,
        "instruction": "Return a complete replacement move sequence for every baseline phrase, preserving phrase beat coverage. Use only listed IDs and canonical durations. Keep incomplete phrase holds unchanged by omitting those phrase moves only when the baseline phrase contains a hold.",
    }


def apply_refinement(raw, analysis, library, baseline, mapping):
    proposal = RefinementResponse.model_validate(raw)
    for suggestion in proposal.library_suggestions:
        if suggestion.move_id not in library.by_id():
            raise ValueError(f"Library suggestion references unknown canonical move ID {suggestion.move_id}")
    expected = {p.phrase_id: p for p in baseline.phrases}
    if {p.phrase_id for p in proposal.phrases} != set(expected):
        raise ValueError("Refinement must return exactly one entry for every baseline phrase")
    by_id = library.by_id()
    boundaries = beat_boundary_times(analysis)
    refined = baseline.model_copy(deep=True)
    refined.generation["strategy"] = "rule_based+gemini_refinement"
    refined.overall_rationale = proposal.overall_rationale
    refined.library_suggestions = proposal.library_suggestions
    rebuilt = []
    cap = mapping["difficulty_levels"][baseline.generation["difficulty"]]
    for old in baseline.phrases:
        response = next(p for p in proposal.phrases if p.phrase_id == old.phrase_id)
        proposed = response.moves
        if old.holds:
            if proposed:
                raise ValueError(f"Phrase {old.phrase_id} is partial and must remain held")
            rebuilt.append(old)
            continue
        cursor, instances = old.start_beat, []
        for item in proposed:
            move = by_id.get(item.move_id)
            if move is None:
                raise ValueError(f"Unknown canonical movement ID {item.move_id}")
            if move.reference_image != baseline.generation["posture"] or move.derived_difficulty > cap:
                raise ValueError(f"Movement {move.id} violates posture or configured difficulty")
            if item.start_beat != cursor or item.end_beat-item.start_beat != move.counts:
                raise ValueError(f"Movement {move.id} must be contiguous and occupy exactly {move.counts} beats")
            if item.end_beat > old.end_beat:
                raise ValueError(f"Movement {move.id} exceeds phrase {old.phrase_id}")
            start_time, end_time = span_times(boundaries, item.start_beat, item.end_beat)
            instances.append(MoveInstance(
                move_id=move.id, name=move.name, definition=move.definition, category=move.category,
                side=move.side, body_parts=move.body_parts, mirrored=move.generation.mode == "flip",
                start_beat=item.start_beat, end_beat=item.end_beat, start_time=start_time, end_time=end_time,
                duration_beats=move.counts, start_pose=move.start_pose, end_pose=move.end_pose,
                posture=move.reference_image, impact=move.impact, quality=move.quality,
                difficulty_level=move.derived_difficulty, refinement_rationale=item.rationale,
                actions=[Action(start_beat=item.start_beat, end_beat=item.end_beat,
                                start_time=start_time, end_time=end_time, description=move.definition,
                                body_parts=move.body_parts)]))
            cursor = item.end_beat
        if cursor != old.end_beat:
            raise ValueError(f"Refined phrase {old.phrase_id} covers [{old.start_beat},{cursor}), expected [{old.start_beat},{old.end_beat})")
        rebuilt.append(old.model_copy(update={"moves": instances}))
    refined.phrases = rebuilt
    refined.validation = validate_choreography(refined, analysis, library, mapping)
    return refined
