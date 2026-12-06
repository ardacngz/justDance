"""Deterministic natural-language prompt builder."""
from .choreography import validate_choreography


def build_prompt(data: dict) -> str:
    validate_choreography(data)
    char, scene = data["character"], data["scene"]
    lines = [f"A {char['style']} wearing {char['outfit']}, against a {scene['background']} background.",
             f"{scene['camera']}. {scene['dancer_count']} dancer(s). Single continuous shot; no camera movement, cuts, or zoom. Keep the full body and feet visible. Maintain consistent character appearance."]
    if data.get("bpm") is not None:
        lines.append(f"Perform energetic, easy-to-follow choreography at {data['bpm']} BPM.")
    lines.extend(f"{m['start']}–{m['end']} seconds: {m['movement']}." for m in sorted(data["choreography"], key=lambda x: x["start"]))
    return "\n".join(lines)
