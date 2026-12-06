"""Step 3: the text-to-image prompt = fixed framing + the song's look.

The framing is the only hard-coded part: it is what the video model needs to
animate the image. Everything about how the coach looks comes from the spec.
"""

from __future__ import annotations

from .spec import CharacterDesign

# Pose names come from Sude's dictionary; this is how each one reads in a prompt.
POSE_WORDS = {
    "neutral_stand": "standing upright with feet shoulder-width apart and arms relaxed at the sides",
}

FRAMING = (
    "Photo of a single person, {person}. Full-body shot from head to feet, the whole body inside the frame "
    "with space above the head and below the feet, facing the camera, {pose}. "
    # Symmetric look, described by its details: the words "symmetric" or "mirror" make
    # flux draw two or three copies of the person side by side.
    "The person is alone in the picture. The hair is neat and centred with no side parting, short or tied back, "
    "nothing over the shoulders; the same jewellery on both ears and both wrists, or none; no logos or text on the clothes. "
    "Plain light-grey studio background, even soft studio lighting, sharp focus, "
    "photorealistic, no text, no other people."
)


def _clause(text: str) -> str:
    """The model's fields are often full sentences; avoid 'accents..' when one is followed by '.'."""
    return text.strip().rstrip(".")


def _look(design: CharacterDesign) -> str:
    parts = [
        f"Outfit: {_clause(design.outfit)}.",
        f"Hair: {_clause(design.hair)}.",
    ]
    if design.accessories:
        parts.append(f"Accessories: {_clause(design.accessories)}.")
    else:
        # otherwise flux tends to add a bracelet or watch on one wrist
        parts.append("No jewellery: bare wrists, no bracelets, no watch.")
    parts.append(f"Colour palette: {', '.join(design.palette)}.")
    parts.append(f"Attitude: {_clause(design.attitude)}.")
    return " ".join(parts)


def image_prompt(design: CharacterDesign, pose: str) -> str:
    """Framing first: flux/schnell reads only about the first 256 tokens, and a long design
    pushed the framing out (cropped bodies, club backgrounds). The look follows it."""
    pose_words = POSE_WORDS.get(pose, pose.replace("_", " "))
    person = _clause(design.person) or "an adult dancer"
    return (f"{FRAMING.format(person=person, pose=pose_words)} "
            f"An original dance coach: {_clause(design.summary)}. {_look(design)}")


def appearance_prompt(design: CharacterDesign) -> str:
    """One short line the video stage adds to every clip prompt, so the look stays the same."""
    text = f"the dancer is {_clause(design.person)} and wears {design.outfit}" if design.person \
        else f"the dancer wears {design.outfit}"
    text += f"; hair: {design.hair}"
    if design.accessories:
        text += f"; {design.accessories}"
    return text
