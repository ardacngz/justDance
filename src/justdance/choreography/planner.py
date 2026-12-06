"""Deterministic phrase-level bounded search for beat-aligned moves."""
import random
from collections import Counter

from justdance.schemas.analysis import Analysis
from justdance.schemas.choreography import Action, Choreography, MoveInstance, Phrase
from .library import Move, MoveLibrary, mirror_move
from .mapping import classify_energy
from .timing import beat_boundary_times, phrase_spans, span_times
from .transitions import compatible, sequence_compatible


def _energy(analysis, start, end, phrase_energy, default):
    if phrase_energy:
        return phrase_energy
    values = [classify_energy(b.energy) for b in analysis.beats[start:end] if b.energy is not None]
    values = [v for v in values if v]
    if not values:
        return default
    return max(set(values), key=lambda x: (values.count(x), {"low": 0, "medium": 1, "high": 2}[x]))


def _accent_beats(analysis):
    accents = getattr(analysis, "accents", None) or []
    result = set()
    for item in accents:
        if not isinstance(item, dict):
            continue
        index = item.get("beat_index", item.get("beat"))
        if index is None and item.get("time") is not None:
            index = min(range(len(analysis.beats)), key=lambda i: abs(analysis.beats[i].time-float(item["time"])))
        if index is not None:
            result.add(int(index))
    return result


def _pause_beats(analysis):
    pauses = getattr(analysis, "pauses", None) or []
    result = set()
    for item in pauses:
        if not isinstance(item, dict):
            continue
        a = item.get("start_beat", item.get("beat_index"))
        b = item.get("end_beat", (a + 1) if a is not None else None)
        if a is None and item.get("start_time") is not None:
            a = next((i for i, beat in enumerate(analysis.beats) if beat.time >= float(item["start_time"])), None)
            b = next((i for i, beat in enumerate(analysis.beats) if beat.time >= float(item.get("end_time", item["start_time"]))), len(analysis.beats))
        if a is not None and b is not None:
            result.update(range(int(a), int(b)))
    return result


def _plan_phrase(analysis, library, mapping, start, end, energy, difficulty, rng, cumulative_x, preferred=None):
    bpm = analysis.tempo.bpm
    max_difficulty = mapping["max_difficulty"][difficulty]
    target_difficulty = {"easy": 1, "medium": 2, "hard": 3}[difficulty]
    max_drift = int(mapping.get("max_abs_cumulative_displacement_steps", 4))
    accents, pauses = _accent_beats(analysis), _pause_beats(analysis)
    candidates = [m for m in library.moves if m.difficulty <= max_difficulty and m.supported_bpm["min"] <= bpm <= m.supported_bpm["max"]]
    if energy == "low":
        compatible_energy = {"low"}
    elif energy == "high":
        compatible_energy = {"medium", "high"}
    else:
        compatible_energy = {"low", "medium"}
    weights = mapping["weights"]
    # state: (offset, selected moves, score, phrase_dx, max_abs_song_dx)
    beam = [(0, (), 0.0, 0.0, abs(cumulative_x))]
    beam_width = 96
    for _ in range(end - start):
        expanded = []
        for offset, sequence, score, dx, max_abs in beam:
            if offset == end - start:
                expanded.append((offset, sequence, score, dx, max_abs))
                continue
            absolute_beat = start + offset
            options = [m for m in candidates if offset + m.duration_beats <= end - start]
            if absolute_beat in pauses:
                holds = [m for m in options if m.id == "neutral_hold"]
                options = holds or options
            for move in options:
                if any(b in pauses for b in range(absolute_beat, absolute_beat + move.duration_beats)) and move.id != "neutral_hold":
                    continue
                if sequence and not compatible(sequence[-1], move):
                    continue
                new_dx = dx + move.net_displacement["x_steps"]
                song_x = cumulative_x + new_dx
                new_max = max(max_abs, abs(song_x))
                if new_max > max_drift or abs(new_dx) > mapping.get("max_abs_phrase_displacement_steps", 2):
                    continue
                local = 0.0 if not sequence else -1.2  # avoid fragmenting phrases into one-beat units
                local += weights["energy_compatibility"] * move.duration_beats * (1.0 if move.energy in compatible_energy else -0.8)
                local += weights["difficulty_fit"] * (1.0 - abs(move.difficulty-target_difficulty)/2)
                local += weights["downbeat_start"] if analysis.beats[absolute_beat].is_downbeat else 0.0
                if any(s.accent for s in move.steps) and absolute_beat in accents:
                    local += weights["accent_capability"]
                if move.energy == "high" and energy == "low":
                    local -= 4
                if sequence and move.id == sequence[-1].id and not move.repeatable:
                    local -= 4
                if sequence and move.id == sequence[-1].id:
                    local -= 1.2
                else:
                    if move.id not in {selected.id for selected in sequence}:
                        local += weights["movement_diversity"]
                if preferred:
                    preferred_idx = offset
                    pref = next((item for item in preferred if item[0] == preferred_idx), None)
                    if pref and pref[1] - pref[0] == move.duration_beats and pref[2] == move.id:
                        local += weights["motif_reuse"]
                if sequence and sequence[-1].end_support == move.start_support:
                    local += weights["transition_continuity"] * 0.2
                local -= weights["spatial_stability"] * abs(new_dx) / max(1, mapping.get("max_abs_phrase_displacement_steps", 2))
                # Small seeded tie noise keeps ties reproducible without dict-order dependence.
                local += rng.random() * 0.001
                expanded.append((offset + move.duration_beats, sequence + (move,), score + local, new_dx, new_max))
        if not expanded:
            break
        expanded.sort(key=lambda s: (s[2], -s[4], -abs(s[3])), reverse=True)
        dedup = {}
        for state in expanded:
            key = (state[0], tuple(m.id for m in state[1]), round(state[3], 2))
            dedup.setdefault(key, state)
        beam = list(dedup.values())[:beam_width]
    complete = [s for s in beam if s[0] == end - start]
    if not complete:
        hold = next((m for m in library.moves if m.id == "neutral_hold" and m.supported_bpm["min"] <= bpm <= m.supported_bpm["max"]), None)
        if hold is None or hold.difficulty > max_difficulty:
            raise ValueError(f"No valid move sequence for beats [{start}, {end}); adjust BPM range/difficulty or library")
        count = end - start
        # Holds are duration 1; repeated holds are an explicit safe fallback.
        return tuple(hold for _ in range(count)), cumulative_x, True
    best = complete[0]
    return best[1], cumulative_x + best[3], False


def _actions(move: Move, beat_start: int, boundaries: list[float]):
    result = []
    for step in move.steps:
        a, b = beat_start + step.offset_beats, beat_start + step.offset_beats + step.duration_beats
        t0, t1 = span_times(boundaries, a, b)
        result.append(Action(start_beat=a, end_beat=b, start_time=t0, end_time=t1, feet=step.feet, arms=step.arms,
                             torso=step.torso, weight_transfer=step.weight_transfer, accent=step.accent))
    return result


def _valid_reuse(sequence, phrase_beats, start_x, difficulty, bpm, mapping):
    if sum(m.duration_beats for m in sequence) != phrase_beats or not sequence_compatible(sequence):
        return False
    max_difficulty = mapping["max_difficulty"][difficulty]
    if any(m.difficulty > max_difficulty or not m.supported_bpm["min"] <= bpm <= m.supported_bpm["max"] for m in sequence):
        return False
    x, max_x = 0.0, abs(start_x)
    for move in sequence:
        x += move.net_displacement["x_steps"]
        max_x = max(max_x, abs(start_x+x))
        if abs(x) > mapping.get("max_abs_phrase_displacement_steps", 2):
            return False
    return max_x <= mapping.get("max_abs_cumulative_displacement_steps", 4)


def plan_choreography(analysis: Analysis, library: MoveLibrary, mapping: dict, difficulty="easy", seed=42,
                      max_phrases=None, wav_metadata=None) -> Choreography:
    if analysis.tempo.meter != 4:
        raise ValueError(f"Unsupported meter {analysis.tempo.meter}; this planner currently supports 4/4 only")
    boundaries = beat_boundary_times(analysis)
    spans = phrase_spans(analysis, max_phrases)
    if not spans:
        raise ValueError("Analysis contains no plannable beat phrases")
    warnings = list(analysis.warnings)
    excluded_bpm = [m.id for m in library.moves if not m.supported_bpm["min"] <= analysis.tempo.bpm <= m.supported_bpm["max"]]
    if excluded_bpm:
        warnings.append(f"BPM compatibility excluded {len(excluded_bpm)} moves; supported-range fallback policy is in effect.")
    if any(b.interpolated for b in analysis.beats):
        warnings.append("Source beat grid contains interpolated beats; their timestamps are used as provided.")
    if abs((boundaries[-1] - boundaries[-2]) - analysis.tempo.median_ibi_s) > analysis.tempo.median_ibi_s * .5:
        warnings.append("Final grid boundary interval differs substantially from median IBI; source grid_end_time is used unchanged.")
    if not any(b.energy is not None for b in analysis.beats) and not any(s[4] for s in spans):
        warnings.append("No energy data supplied; configured default energy was used.")
    rng = random.Random(seed)
    phrases, cumulative_x = [], 0.0
    motif_templates = {}
    section_templates = {}
    distribution = Counter()
    for i, (start, end, count8_idx, is_pickup, supplied_energy) in enumerate(spans):
        if start >= end:
            continue
        energy = _energy(analysis, start, end, supplied_energy, mapping["default_energy"])
        pattern = mapping["phrase_motif_pattern"]
        motif_tag = pattern[i % len(pattern)] if pattern else "A"
        template_key = motif_tag.removesuffix("_mirrored")
        preferred = None
        section_label = None
        for section in (analysis.sections or []):
            if not isinstance(section, dict):
                continue
            s0, s1 = section.get("start_beat"), section.get("end_beat")
            if s0 is None and section.get("start_time") is not None:
                s0 = next((j for j, beat in enumerate(analysis.beats) if beat.time >= float(section["start_time"])), 0)
                s1 = next((j for j, beat in enumerate(analysis.beats) if beat.time >= float(section.get("end_time", section["start_time"]))), len(analysis.beats))
            if s0 is not None and s1 is not None and start < int(s1) and end > int(s0):
                section_label = str(section.get("label", section.get("name", section.get("section", "")))).strip().lower() or None
                break
        preferred_template = section_templates.get(section_label) if section_label else None
        if preferred_template:
            preferred = []
            cursor = 0
            for move in preferred_template:
                preferred.append((cursor, cursor + move.duration_beats, move.id))
                cursor += move.duration_beats
        if preferred is None and motif_tag.endswith("_mirrored") and "A" in motif_templates:
            preferred = []
            cursor = 0
            for move in motif_templates["A"]:
                candidate_id = move.mirror_id or move.id
                preferred.append((cursor, cursor + move.duration_beats, candidate_id))
                cursor += move.duration_beats
        elif preferred is None and motif_tag == "A" and template_key in motif_templates:
            preferred = []
            cursor = 0
            for move in motif_templates[template_key]:
                preferred.append((cursor, cursor + move.duration_beats, move.id))
                cursor += move.duration_beats
        reused = None
        if section_label and preferred_template:
            reused = tuple(preferred_template)
        elif motif_tag.endswith("_mirrored") and "A" in motif_templates:
            try:
                reused = tuple(mirror_move(m, library) if m.mirrorable else m for m in motif_templates["A"])
            except ValueError:
                reused = None
        elif motif_tag == "A" and template_key in motif_templates:
            reused = tuple(motif_templates[template_key])
        if reused and _valid_reuse(reused, end-start, cumulative_x, difficulty, analysis.tempo.bpm, mapping):
            seq = reused
            cumulative_x += sum(m.net_displacement["x_steps"] for m in seq)
            used_fallback = False
        else:
            seq, cumulative_x, used_fallback = _plan_phrase(analysis, library, mapping, start, end, energy, difficulty, rng, cumulative_x, preferred)
        if used_fallback:
            warnings.append(f"Phrase {i}: neutral_hold fallback used because no valid sequence fit the phrase.")
        if motif_tag == "A" and template_key not in motif_templates:
            motif_templates[template_key] = seq
        if section_label and section_label not in section_templates:
            section_templates[section_label] = seq
        phrase_start, phrase_end = span_times(boundaries, start, end)
        moves, cursor = [], start
        for move in seq:
            move_end = cursor + move.duration_beats
            t0, t1 = span_times(boundaries, cursor, move_end)
            is_mirrored = motif_tag.endswith("_mirrored") and any(base.mirror_id == move.id for base in library.moves)
            moves.append(MoveInstance(move_id=move.id, name=move.name, mirrored=is_mirrored, start_beat=cursor, end_beat=move_end,
                                      start_time=t0, end_time=t1, duration_beats=move.duration_beats,
                                      start_pose=move.start_pose, end_pose=move.end_pose,
                                      start_support=move.start_support, end_support=move.end_support,
                                      start_orientation=move.start_orientation, end_orientation=move.end_orientation,
                                      net_displacement=move.net_displacement, energy=move.energy, difficulty=move.difficulty,
                                      actions=_actions(move, cursor, boundaries)))
            distribution[move.id] += 1
            cursor = move_end
        phrases.append(Phrase(phrase_id=len(phrases), source_count8_index=count8_idx,
                              motif_id=template_key, start_beat=start, end_beat=end,
                              start_time=phrase_start, end_time=phrase_end, energy=energy,
                              is_pickup=is_pickup, moves=moves))
    partial = max_phrases is not None and len(spans) < (len(analysis.counts8) or (len(analysis.beats) + 7) // 8)
    first_t, last_t = boundaries[0], boundaries[-1]
    trailing = {"start_time": last_t, "end_time": analysis.song.duration_s} if last_t < analysis.song.duration_s - 1e-9 and not partial else None
    leading = {"start_time": 0.0, "end_time": first_t} if first_t > 1e-9 else None
    output = Choreography(
        song={"slug": analysis.song.slug, "sha256": analysis.song.sha256, "duration_s": analysis.song.duration_s,
              "bpm": analysis.tempo.bpm, "meter": analysis.tempo.meter, "sample_rate": analysis.song.sample_rate},
        generation={"strategy": "rule_based", "seed": seed, "difficulty": difficulty,
                    "move_library_version": library.version, "mapping_rules_version": mapping["version"],
                    "source_wav": wav_metadata, "max_phrases": max_phrases},
        source_provenance=analysis.provenance, leading_hold=leading, trailing_hold=trailing,
        partial=partial, phrases=phrases, warnings=warnings)
    from .validator import validate_choreography
    report = validate_choreography(output, analysis, library, mapping)
    output.validation = report
    return output
