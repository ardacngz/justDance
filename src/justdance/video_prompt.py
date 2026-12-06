"""Deterministic video prompt serialization from validated choreography."""


def build_video_prompt(choreography, library, character_description="the dancer shown in Image 1",
                       audio_duration_s=None):
    """Use canonical move definitions and exact stored timestamps; never alter choreography."""
    canonical = library.by_id()
    lines = [
        f"Image 1 is the exact dance coach reference. Keep {character_description} consistent.",
        "Audio 1 is the supplied song. Synchronize the performance to its beat and musical accents.",
        "Show one dancer in a fixed frontal full-body shot. Keep the head, hands, legs, and feet visible.",
        "Use clear, readable dance actions and smooth transitions. No camera movement, cuts, zoom, or additional dancers.",
        "Follow this choreography exactly; timestamps are seconds from the beginning of Audio 1:",
    ]
    segments = []
    for phrase in choreography.phrases:
        if phrase.holds:
            for hold in phrase.holds:
                end_time = min(hold.end_time, audio_duration_s) if audio_duration_s is not None else hold.end_time
                segments.append((hold.start_time, f"{hold.start_time:.3f}–{end_time:.3f}s: Hold {hold.pose} ({hold.reason})."))
        for move in phrase.moves:
            definition = canonical.get(move.move_id)
            if definition is None:
                raise ValueError(f"Unknown canonical movement ID {move.move_id}")
            if move.end_beat - move.start_beat != definition.counts:
                raise ValueError(f"Movement {move.move_id} duration no longer matches moves.json")
            segments.append((move.start_time,
                f"{move.start_time:.3f}–{move.end_time:.3f}s (beats [{move.start_beat},{move.end_beat})): "
                f"{definition.name}: {definition.definition}"))
    if choreography.leading_hold:
        hold = choreography.leading_hold
        end_time = min(hold["end_time"], audio_duration_s) if audio_duration_s is not None else hold["end_time"]
        segments.append((hold["start_time"], f"{hold['start_time']:.3f}–{end_time:.3f}s: Hold a neutral standing pose."))
    if choreography.trailing_hold:
        hold = choreography.trailing_hold
        end_time = min(hold["end_time"], audio_duration_s) if audio_duration_s is not None else hold["end_time"]
        segments.append((hold["start_time"], f"{hold['start_time']:.3f}–{end_time:.3f}s: Hold a neutral standing pose."))
    lines.extend(text for _, text in sorted(segments, key=lambda item: item[0]))
    return "\n".join(lines)
