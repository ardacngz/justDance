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
    "Full-body shot of one person from head to feet, the whole body inside the frame "
    "with space above the head and below the feet, facing the camera, {pose}. "
    "Plain light-grey studio background, even soft studio lighting, sharp focus, "
    "photorealistic, no text, no other people."
)


def _look(design: CharacterDesign) -> str:
    parts = [
        f"Outfit: {design.outfit}.",
        f"Hair: {design.hair}.",
    ]
    if design.accessories:
        parts.append(f"Accessories: {design.accessories}.")
    parts.append(f"Colour palette: {', '.join(design.palette)}.")
    parts.append(f"Attitude: {design.attitude}.")
    return " ".join(parts)


def image_prompt(design: CharacterDesign, pose: str) -> str:
    pose_words = POSE_WORDS.get(pose, pose.replace("_", " "))
    return f"An original dance coach character: {design.summary}. {_look(design)} {FRAMING.format(pose=pose_words)}"


def appearance_prompt(design: CharacterDesign) -> str:
    """One short line the video stage adds to every clip prompt, so the look stays the same."""
    text = f"the dancer wears {design.outfit}; hair: {design.hair}"
    if design.accessories:
        text += f"; {design.accessories}"
    return text
