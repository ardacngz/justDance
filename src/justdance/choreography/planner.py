"""Deterministic baseline planner over the shared canonical ``moves.json``."""
import random
from collections import Counter

from justdance.schemas.analysis import Analysis
from justdance.schemas.choreography import Action, Choreography, HoldInterval, MoveInstance, Phrase
from .library import Move, MoveLibrary
from .mapping import classify_energy
from .timing import beat_boundary_times, phrase_spans, span_times
from .transitions import compatible


def _phrase_energy(analysis, start, end, supplied, default="medium"):
    if supplied:
        return supplied
    values = [classify_energy(beat.energy) for beat in analysis.beats[start:end] if beat.energy is not None]
    values = [v for v in values if v]
    if not values:
        return default
    counts = Counter(values)
    return max(counts, key=lambda label: (counts[label], {"low": 0, "medium": 1, "high": 2}[label]))


def movement_instance(move: Move, start: int, end: int, boundaries: list[float], rationale=None, library=None):
    start_time, end_time = span_times(boundaries, start, end)
    action = Action(start_beat=start, end_beat=end, start_time=start_time, end_time=end_time,
                    description=move.definition, body_parts=move.body_parts)
    mirrored = move.generation.mode == "flip"
    if library is not None and library.mirror_id(move.id) is not None:
        mirrored = move.generation.mode == "flip"
    return MoveInstance(
        move_id=move.id, name=move.name, definition=move.definition, category=move.category, side=move.side,
        body_parts=move.body_parts, mirrored=mirrored, start_beat=start, end_beat=end,
        start_time=start_time, end_time=end_time, duration_beats=end-start,
        start_pose=move.start_pose, end_pose=move.end_pose, posture=move.reference_image,
        impact=move.impact, quality=move.quality, difficulty_level=move.derived_difficulty,
        refinement_rationale=rationale, actions=[action])


def _difficulty_candidates(library, mapping, difficulty, posture):
    cap = mapping["difficulty_levels"][difficulty]
    return [m for m in library.moves if m.reference_image == posture and m.derived_difficulty <= cap]


def _sequence_score(move, energy, previous_categories, seen_ids, mapping, rng):
    score = 0.0
    quality_preferences = mapping.get("optional_energy_quality_preferences", {})
    if energy and move.quality in quality_preferences.get(energy, []):
        score += mapping["weights"]["optional_energy_quality_preference"]
    if move.category not in previous_categories:
        score += mapping["weights"]["category_diversity"]
    if move.id not in seen_ids:
        score += 0.2
    if move.impact == "high":
        score -= mapping["weights"]["low_impact_accessibility"]
    return score + rng.random() * 0.001


def _make_hold(start, end, boundaries, posture, reason):
    start_time, end_time = span_times(boundaries, start, end)
    pose = "standing_neutral" if posture == "standing" else "seated_neutral"
    return HoldInterval(start_beat=start, end_beat=end, start_time=start_time, end_time=end_time,
                        pose=pose, reason=reason)


def plan_choreography(analysis: Analysis, library: MoveLibrary, mapping: dict, difficulty="easy", seed=42,
                      max_phrases=None, wav_metadata=None, posture=None) -> Choreography:
    if analysis.tempo.meter != 4:
        raise ValueError(f"Unsupported meter {analysis.tempo.meter}; this planner currently supports 4/4 only")
    if difficulty not in mapping["difficulty_levels"]:
        raise ValueError(f"Unsupported difficulty {difficulty!r}")
    posture = posture or mapping["default_posture"]
    if posture not in {"standing", "seated"}:
        raise ValueError("posture must be standing or seated")
    boundaries = beat_boundary_times(analysis)
    spans = phrase_spans(analysis, max_phrases)
    if not spans:
        raise ValueError("Analysis contains no plannable beat phrases")
    warnings = list(analysis.warnings)
    if any(beat.interpolated for beat in analysis.beats):
        warnings.append("Source beat grid contains interpolated beats; their timestamps are used as provided.")
    if any(m.generation.mode == "todo" for m in library.moves):
        warnings.append("Canonical moves.json includes TODO movement statuses; the planner preserves and uses its definitions without modifying them.")
    if not any(b.energy is not None for b in analysis.beats) and not any(s[4] for s in spans):
        warnings.append("No energy data supplied; movement choice used deterministic variety and canonical quality descriptors.")
    warnings.append("Pose transitions are checked from moves.json. Supporting foot, orientation and spatial drift are not validated because the canonical file does not define those fields.")
    warnings.append("moves.json does not define supported BPM ranges; no BPM compatibility filtering is possible.")

    candidates = _difficulty_candidates(library, mapping, difficulty, posture)
    if not candidates:
        raise ValueError(f"No canonical {posture} moves meet difficulty={difficulty}; adjust posture/difficulty or moves.json")
    rng = random.Random(seed)
    phrases, frequency = [], Counter()
    initial_motif: list[Move] | None = None
    section_motifs: dict[str, list[Move]] = {}
    prior_categories, seen_ids, prior_move = set(), set(), None
    motif_pattern = mapping.get("phrase_motif_pattern", ["A", "A_mirrored", "B", "A"])
    for index, (start, end, count8_index, is_pickup, supplied_energy) in enumerate(spans):
        energy = _phrase_energy(analysis, start, end, supplied_energy)
        motif_tag = motif_pattern[index % len(motif_pattern)]
        motif_key = motif_tag.removesuffix("_mirrored")
        start_time, end_time = span_times(boundaries, start, end)
        holds, selected = [], []
        section_label = None
        for section in analysis.sections or []:
            if not isinstance(section, dict):
                continue
            s0, s1 = section.get("start_beat"), section.get("end_beat")
            if s0 is not None and s1 is not None and start < int(s1) and end > int(s0):
                section_label = str(section.get("label", section.get("name", section.get("section", "")))).strip().lower() or None
                break
        template = section_motifs.get(section_label) if section_label else None
        if template is None and motif_tag == "A_mirrored" and initial_motif:
            mirrored = [library.mirror_id(move.id) for move in initial_motif]
            if all(mid is not None for mid in mirrored):
                by_id = library.by_id()
                template = [by_id[mid] for mid in mirrored]
            else:
                template = initial_motif
        if template is None and motif_tag == "A" and initial_motif:
            template = initial_motif
        if template is None and motif_tag == "A" and section_label in section_motifs:
            template = section_motifs[section_label]

        # The current canonical library defines 8-beat units. Never truncate a
        # move to fill a partial phrase; preserve the remainder as a neutral hold.
        if end - start < min(m.counts for m in candidates):
            holds.append(_make_hold(start, end, boundaries, posture, "Incomplete source phrase; canonical moves cannot be shortened."))
            warnings.append(f"Phrase {index}: {end-start} beats cannot fit canonical {min(m.counts for m in candidates)}-beat moves; emitted a neutral hold.")
        else:
            target = end - start
            if template and sum(m.counts for m in template) == target and all(m in candidates for m in template):
                selected = list(template)
            else:
                # Bounded beat-fill search; moves.json currently has 8-beat units,
                # but the search supports future canonical shorter units too.
                beam = [(0, tuple(), 0.0, frozenset(prior_categories), frozenset(seen_ids))]
                for _ in range(target):
                    expanded = []
                    for offset, seq, score, cats, ids in beam:
                        if offset == target:
                            expanded.append((offset, seq, score, cats, ids)); continue
                        for move in candidates:
                            if offset + move.counts > target:
                                continue
                            prev = seq[-1] if seq else prior_move
                            if prev is not None and not compatible(prev, move):
                                continue
                            local = _sequence_score(move, energy, set(cats), set(ids), mapping, rng)
                            if template and offset < sum(m.counts for m in template):
                                tm = next((m for m in template if sum(x.counts for x in template[:template.index(m)]) == offset), None)
                                if tm and tm.id == move.id:
                                    local += mapping["weights"]["motif_reuse"]
                            expanded.append((offset+move.counts, seq+(move,), score+local,
                                             cats | {move.category}, ids | {move.id}))
                    if not expanded:
                        break
                    expanded.sort(key=lambda row: row[2], reverse=True)
                    beam = expanded[:64]
                complete = [row for row in beam if row[0] == target]
                if complete:
                    selected = list(max(complete, key=lambda row: row[2])[1])
                else:
                    holds.append(_make_hold(start, end, boundaries, posture, "No valid canonical move sequence fills this phrase."))
                    warnings.append(f"Phrase {index}: no compatible canonical sequence filled the phrase; emitted a neutral hold.")
        if selected and motif_tag == "A" and initial_motif is None:
            initial_motif = list(selected)
        if selected and section_label and section_label not in section_motifs:
            section_motifs[section_label] = list(selected)
        cursor, instances = start, []
        for move in selected:
            stop = cursor + move.counts
            instances.append(movement_instance(move, cursor, stop, boundaries, library=library))
            frequency[str(move.id)] += 1
            prior_categories.add(move.category); seen_ids.add(move.id); prior_move = move
            cursor = stop
        phrases.append(Phrase(phrase_id=index, source_count8_index=count8_index,
                              motif_id=motif_key, start_beat=start, end_beat=end,
                              start_time=start_time, end_time=end_time, energy=energy,
                              is_pickup=is_pickup, moves=instances, holds=holds))

    partial = max_phrases is not None and len(spans) < (len(analysis.counts8) or (len(analysis.beats)+7)//8)
    leading = {"start_time": 0.0, "end_time": boundaries[0]} if boundaries[0] > 1e-9 else None
    trailing = {"start_time": boundaries[-1], "end_time": analysis.song.duration_s} if boundaries[-1] < analysis.song.duration_s-1e-9 and not partial else None
    output = Choreography(
        song={"slug": analysis.song.slug, "sha256": analysis.song.sha256, "duration_s": analysis.song.duration_s,
              "bpm": analysis.tempo.bpm, "meter": analysis.tempo.meter, "sample_rate": analysis.song.sample_rate},
        generation={"strategy": "rule_based", "seed": seed, "difficulty": difficulty, "posture": posture,
                    "move_library_version": library.version, "mapping_rules_version": mapping["version"],
                    "source_wav": wav_metadata, "max_phrases": max_phrases},
        source_provenance=analysis.provenance, leading_hold=leading, trailing_hold=trailing,
        partial=partial, phrases=phrases, warnings=warnings)
    from .validator import validate_choreography
    output.validation = validate_choreography(output, analysis, library, mapping)
    return output
