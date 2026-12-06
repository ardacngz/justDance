"""Structural and source-grid validation for generated choreography."""
from collections import Counter

from justdance.schemas.analysis import Analysis
from justdance.schemas.choreography import Choreography
from .library import MoveLibrary
from .transitions import compatible


def validate_choreography(choreo: Choreography, analysis: Analysis, library: MoveLibrary, mapping: dict) -> dict:
    by_id = {move.id: move for move in library.moves}
    errors, gaps, overlaps, invalid_transitions = [], 0, 0, 0
    max_time_error, beat_ranges, freq, difficulties = 0.0, [], Counter(), Counter()
    max_abs_x = x = 0.0
    last_global_move = None
    max_difficulty = mapping["max_difficulty"][choreo.generation["difficulty"]]
    for phrase in choreo.phrases:
        if 0 <= phrase.start_beat < len(analysis.beats):
            max_time_error = max(max_time_error, abs(phrase.start_time-analysis.beats[phrase.start_beat].time))
        if 0 < phrase.end_beat <= len(analysis.beats):
            phrase_end = analysis.beats[phrase.end_beat].time if phrase.end_beat < len(analysis.beats) else analysis.tempo.grid_end_time
            max_time_error = max(max_time_error, abs(phrase.end_time-phrase_end))
        cursor = phrase.start_beat
        prev_move = None
        phrase_x = 0.0
        for item in phrase.moves:
            move = by_id.get(item.move_id)
            if move is None:
                errors.append(f"Unknown move ID {item.move_id}")
                continue
            if item.start_beat != cursor:
                if item.start_beat > cursor: gaps += item.start_beat - cursor
                else: overlaps += cursor - item.start_beat
            if item.end_beat - item.start_beat != move.duration_beats or item.duration_beats != move.duration_beats:
                errors.append(f"Duration mismatch for {item.move_id}")
            if (item.start_pose, item.end_pose, item.start_support, item.end_support,
                item.start_orientation, item.end_orientation, item.net_displacement) != (
                move.start_pose, move.end_pose, move.start_support, move.end_support,
                move.start_orientation, move.end_orientation, move.net_displacement):
                errors.append(f"State metadata does not match library for {item.move_id}")
            if item.start_beat < 0 or item.end_beat > len(analysis.beats) or item.end_beat <= item.start_beat:
                errors.append(f"Invalid beat span for {item.move_id}: [{item.start_beat}, {item.end_beat})")
            else:
                expected_start = analysis.beats[item.start_beat].time
                expected_end = analysis.beats[item.end_beat].time if item.end_beat < len(analysis.beats) else analysis.tempo.grid_end_time
                max_time_error = max(max_time_error, abs(expected_start-item.start_time), abs(expected_end-item.end_time))
            if item.difficulty > max_difficulty:
                errors.append(f"{item.move_id} exceeds configured difficulty")
            if not move.supported_bpm["min"] <= analysis.tempo.bpm <= move.supported_bpm["max"]:
                errors.append(f"{item.move_id} is outside supported BPM range")
            if (prev_move is not None and not compatible(prev_move, move)) or (prev_move is None and last_global_move is not None and not compatible(last_global_move, move)):
                invalid_transitions += 1
            if len(item.actions) == 0:
                errors.append(f"{item.move_id} has no beat-level actions")
            action_cursor = item.start_beat
            if len(item.actions) != len(move.steps):
                errors.append(f"Action count does not match library for {item.move_id}")
            for action_index, action in enumerate(item.actions):
                if action.start_beat != action_cursor or action.end_beat <= action.start_beat:
                    errors.append(f"Action coverage error in {item.move_id}")
                if action_index < len(move.steps):
                    step = move.steps[action_index]
                    if (action.feet, action.arms, action.torso, action.weight_transfer, action.accent) != (
                        step.feet, step.arms, step.torso, step.weight_transfer, step.accent):
                        errors.append(f"Action semantics do not match library for {item.move_id}")
                action_cursor = action.end_beat
                if 0 <= action.start_beat < len(analysis.beats):
                    max_time_error = max(max_time_error, abs(action.start_time-analysis.beats[action.start_beat].time))
                if 0 < action.end_beat <= len(analysis.beats):
                    action_end = analysis.beats[action.end_beat].time if action.end_beat < len(analysis.beats) else analysis.tempo.grid_end_time
                    max_time_error = max(max_time_error, abs(action.end_time-action_end))
            if action_cursor != item.end_beat:
                errors.append(f"Actions do not cover {item.move_id}")
            freq[item.move_id] += 1
            difficulties[str(item.difficulty)] += 1
            phrase_x += item.net_displacement["x_steps"]
            x += item.net_displacement["x_steps"]
            max_abs_x = max(max_abs_x, abs(x))
            cursor, prev_move, last_global_move = item.end_beat, move, move
            beat_ranges.append((item.start_beat, item.end_beat))
        if cursor != phrase.end_beat:
            if cursor < phrase.end_beat: gaps += phrase.end_beat - cursor
            else: overlaps += cursor - phrase.end_beat
        if abs(phrase_x) > mapping.get("max_abs_phrase_displacement_steps", 2):
            errors.append(f"Phrase {phrase.phrase_id} exceeds phrase displacement bound")
        for move in phrase.moves:
            if move.start_time < 0 or move.end_time > analysis.song.duration_s + 1e-6:
                errors.append(f"Timestamp outside source audio for {move.move_id}")
    if invalid_transitions:
        errors.append(f"{invalid_transitions} semantically incompatible transitions")
    if gaps or overlaps:
        errors.append(f"Beat coverage has {gaps} gaps and {overlaps} overlapping beats")
    if max_abs_x > mapping.get("max_abs_cumulative_displacement_steps", 4):
        errors.append("Cumulative spatial displacement exceeds configured bound")
    if max_time_error > 1e-6:
        errors.append(f"Timestamps differ from source beat grid by up to {max_time_error:.9f}s")
    for name, hold in (("leading", choreo.leading_hold), ("trailing", choreo.trailing_hold)):
        if hold and (hold["start_time"] < 0 or hold["end_time"] < hold["start_time"] or hold["end_time"] > analysis.song.duration_s+1e-6):
            errors.append(f"Invalid {name} neutral hold interval")
    # Check that planned phrase coverage has no holes or overlaps at phrase level.
    phrase_ranges = sorted((p.start_beat, p.end_beat) for p in choreo.phrases)
    if phrase_ranges and not choreo.partial:
        if phrase_ranges[0][0] != 0:
            gaps += phrase_ranges[0][0]
            errors.append("Choreography does not begin at the first source beat")
        if phrase_ranges[-1][1] != len(analysis.beats):
            gaps += len(analysis.beats)-phrase_ranges[-1][1]
            errors.append("Choreography does not cover the final source beat")
    for left, right in zip(phrase_ranges, phrase_ranges[1:]):
        if left[1] < right[0]:
            gaps += right[0] - left[1]
            errors.append(f"Phrase gap [{left[1]}, {right[0]})")
        elif left[1] > right[0]:
            overlaps += left[1] - right[0]
            errors.append(f"Phrase overlap [{right[0]}, {left[1]})")
    planned_beats = sum(b-a for a, b in phrase_ranges)
    covered_beats = sum(max(0, min(b, e)-max(a, s)) for s, e in phrase_ranges for a, b in beat_ranges)
    move_sequences = [tuple(m.move_id for m in p.moves) for p in choreo.phrases]
    sequence_counts = Counter(move_sequences)
    report = {
        "structural_validation": "passed" if not errors else "failed",
        "beat_coverage_percent": round(100 * covered_beats / planned_beats, 3) if planned_beats else 0.0,
        "gap_count_beats": gaps,
        "overlap_count_beats": overlaps,
        "max_timestamp_alignment_error_seconds": round(max_time_error, 9),
        "invalid_transition_count": invalid_transitions,
        "movement_frequency": dict(sorted(freq.items())),
        "movement_diversity_unique_over_total": round(len(freq) / sum(freq.values()), 4) if freq else 0.0,
        "motif_phrase_counts": dict(sorted(Counter(p.motif_id for p in choreo.phrases).items())),
        "reused_motif_phrase_count": sum(1 for _, count in Counter(p.motif_id for p in choreo.phrases).items() if count > 1),
        "identical_move_sequence_reuse_count": sum(count-1 for count in sequence_counts.values() if count > 1),
        "max_estimated_cumulative_spatial_displacement_steps": max_abs_x,
        "difficulty_distribution": dict(sorted(difficulties.items())),
        "fallback_usage": [w for w in choreo.warnings if "fallback" in w.lower()],
        "warnings": list(choreo.warnings),
        "errors": errors,
        "quality_note": "Structural timing/state checks only; not a subjective dance-quality or biomechanical-feasibility score.",
    }
    if errors:
        raise ValueError("Generated choreography failed validation: " + "; ".join(errors))
    return report
