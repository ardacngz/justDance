"""Who the coach is: drawn at random for each design, never from the song.

Left to itself the pipeline always made women, and mostly Black women: the songs
tested had female vocals, Gemini heard "Afro-pop" and chose afro puffs and braids,
and the image model filled in the rest. The genre or the singer says nothing about
who can teach the dance, so the person is drawn here and Gemini designs the look
for them. `[coach] person` in config/character.toml fixes one person for every song.
"""

from __future__ import annotations

import random

GENDERS = ("woman", "man")
AGES = ("early 20s", "late 20s", "30s", "40s")
SKIN = (
    "deep brown skin",
    "dark brown skin",
    "medium brown skin",
    "warm olive skin",
    "tan skin",
    "light beige skin",
    "fair skin",
    "pale freckled skin",
)
BUILDS = ("slim build", "athletic build", "muscular build", "plus-size build", "tall, lean build", "sturdy, broad build")


def draw_person(rng: random.Random | None = None) -> str:
    """'a man in his 30s with warm olive skin and a muscular build'"""
    rng = rng or random.Random()
    gender = rng.choice(GENDERS)
    pronoun = "her" if gender == "woman" else "his"
    build = rng.choice(BUILDS)
    article = "an" if build[0] in "aeiou" else "a"
    return (f"a {gender} in {pronoun} {rng.choice(AGES)} with {rng.choice(SKIN)} "
            f"and {article} {build}")
