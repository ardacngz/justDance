"""Deterministic structural validation against source beats and moves.json."""
from collections import Counter

from .transitions import compatible


def validate_choreography(choreo, analysis, library, mapping):
    by_id = library.by_id()
    errors, gaps, overlaps, invalid_transitions = [], 0, 0, 0
    max_error, frequency, difficulty_counts = 0.0, Counter(), Counter()
    max_difficulty = mapping["difficulty_levels"][choreo.generation["difficulty"]]
    previous = None
    covered = 0
    for phrase in choreo.phrases:
        cursor = phrase.start_beat
        phrase_moves = sorted(phrase.moves, key=lambda m: m.start_beat)
        for item in phrase_moves:
            move = by_id.get(item.move_id)
            if move is None:
                errors.append(f"Unknown move ID {item.move_id}")
                continue
            if item.start_beat != cursor:
                if item.start_beat > cursor: gaps += item.start_beat - cursor
                else: overlaps += cursor - item.start_beat
            if item.end_beat <= item.start_beat or item.end_beat-item.start_beat != move.counts:
                errors.append(f"Move {move.id} duration does not match canonical counts={move.counts}")
            if item.duration_beats != move.counts or (item.start_pose, item.end_pose) != (move.start_pose, move.end_pose):
                errors.append(f"Move {move.id} metadata differs from canonical moves.json")
            if item.difficulty_level > max_difficulty:
                errors.append(f"Move {move.id} exceeds configured difficulty")
            if item.start_beat < 0 or item.end_beat > len(analysis.beats):
                errors.append(f"Move {move.id} lies outside source beat grid")
            else:
                expected_start = analysis.beats[item.start_beat].time
                expected_end = analysis.beats[item.end_beat].time if item.end_beat < len(analysis.beats) else analysis.tempo.grid_end_time
                max_error = max(max_error, abs(expected_start-item.start_time), abs(expected_end-item.end_time))
                if item.start_time < 0 or item.end_time > analysis.song.duration_s + 1e-6:
                    errors.append(f"Move {move.id} timestamp exceeds source audio")
            if previous is not None and not compatible(previous, move):
                invalid_transitions += 1
            if len(item.actions) != 1 or item.actions[0].start_beat != item.start_beat or item.actions[0].end_beat != item.end_beat:
                errors.append(f"Move {move.id} local semantic action does not cover its canonical duration")
            cursor = item.end_beat
            previous = move
            frequency[str(move.id)] += 1
            difficulty_counts[str(item.difficulty_level)] += 1
            covered += move.counts
        for hold in phrase.holds:
            if hold.start_beat != cursor or hold.end_beat <= hold.start_beat:
                errors.append(f"Invalid or non-contiguous hold in phrase {phrase.phrase_id}")
            if 0 <= hold.start_beat < len(analysis.beats) and 0 < hold.end_beat <= len(analysis.beats):
                expected_hold_start = analysis.beats[hold.start_beat].time
                expected_hold_end = analysis.beats[hold.end_beat].time if hold.end_beat < len(analysis.beats) else analysis.tempo.grid_end_time
                max_error = max(max_error, abs(expected_hold_start-hold.start_time), abs(expected_hold_end-hold.end_time))
            else:
                errors.append(f"Hold in phrase {phrase.phrase_id} lies outside source beat grid")
            if hold.start_time < 0 or hold.end_time > analysis.song.duration_s + 1e-6:
                errors.append(f"Hold in phrase {phrase.phrase_id} exceeds source audio")
            cursor = hold.end_beat
            covered += max(0, hold.end_beat - hold.start_beat)
        if cursor != phrase.end_beat:
            if cursor < phrase.end_beat: gaps += phrase.end_beat-cursor
            else: overlaps += cursor-phrase.end_beat
        expected_start = analysis.beats[phrase.start_beat].time
        expected_end = analysis.beats[phrase.end_beat].time if phrase.end_beat < len(analysis.beats) else analysis.tempo.grid_end_time
        max_error = max(max_error, abs(expected_start-phrase.start_time), abs(expected_end-phrase.end_time))
    if invalid_transitions: errors.append(f"{invalid_transitions} incompatible pose transitions")
    if gaps or overlaps: errors.append(f"Beat coverage has {gaps} gaps and {overlaps} overlapping beats")
    if max_error > 1e-6: errors.append(f"Timestamps differ from source beat grid by up to {max_error:.9f}s")
    coverage = sum(p.end_beat-p.start_beat for p in choreo.phrases)
    report = {
        "structural_validation": "passed" if not errors else "failed",
        "beat_coverage_percent": round(100*covered/coverage, 3) if coverage else 0.0,
        "gap_count_beats": gaps, "overlap_count_beats": overlaps,
        "max_timestamp_alignment_error_seconds": round(max_error, 9),
        "invalid_transition_count": invalid_transitions,
        "movement_frequency": dict(sorted(frequency.items())),
        "movement_diversity_unique_over_total": round(len(frequency)/sum(frequency.values()), 4) if frequency else 0.0,
        "motif_phrase_counts": dict(sorted(Counter(p.motif_id for p in choreo.phrases).items())),
        "difficulty_distribution": dict(sorted(difficulty_counts.items())),
        "max_estimated_cumulative_spatial_displacement_steps": None,
        "fallback_usage": [w for w in choreo.warnings if "fallback" in w.lower()],
        "warnings": list(choreo.warnings), "errors": errors,
        "quality_note": "Structural checks only. Canonical library has no support-foot, orientation, or spatial displacement fields; this is not biomechanical validation.",
    }
    if errors:
        raise ValueError("Generated choreography failed validation: " + "; ".join(errors))
    return report
