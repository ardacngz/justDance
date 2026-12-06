"""Step 2: the audio LLM hears the song (or an excerpt, see excerpt.py) and designs the coach, in one call."""

from __future__ import annotations

from .config import ListenConfig
from .fal import FalClient
from .profile import MusicProfile
from .spec import CharacterSpec, SpecError, parse_spec

SYSTEM_PROMPT = """\
You design the dance coach for a Just Dance-style video. You listen to a song and
invent one original character whose look fits that specific song.

Rules for the character:
- An original character. Never a real person, never "looks like" a singer or
  celebrity, never a character from a film, game, cartoon or brand.
- An adult: the person given in the request. Keep their gender, age, skin tone
  and build exactly. Never change who the dancer is to fit the genre, the
  singer's voice or the song's cultural origin: anyone can teach any dance.
  Design clothes, hair and accessories that suit this person and the song.
- Arms and legs stay visible while dancing: no long coats, capes, wide or long
  skirts, robes, or anything that hides the limbs. Nothing held in the hands.
- Mirror-symmetric, because left/right moves are made by flipping the video:
  the left and right sides of the look must be identical.
  Hair: up and centred (a bun, top knot or puff on top of the head) or short.
  No long ponytails, braids or loose long hair: image models drape them over
  one shoulder. No side part, no fringe swept to one side.
  Clothes: the same on both sides. No one-shoulder or asymmetric cuts, no single
  sleeve or glove, no logos, text or numbers, no patches or prints on one side;
  any pattern is symmetric.
  Accessories: only matched pairs (both ears, both wrists) or centred pieces
  (necklace, belt). Nothing on one side only.
- The look comes from what you hear: genre, era, mood, instruments, vocals,
  cultural or regional style. Do not fall back on a generic "neon dancer".
  Two different songs should get clearly different coaches.

Reply with ONE JSON object and nothing else, in exactly this shape:
{
  "heard": {
    "genre": "...",
    "era": "...",
    "mood": ["...", "..."],
    "lead_instruments": ["...", "..."],
    "vocals": "... (or 'instrumental')",
    "cultural_style": "... or null"
  },
  "character": {
    "person": "the given person, as given (you may add face and hair colour)",
    "summary": "one line, under 160 characters",
    "outfit": "every visible garment and the shoes",
    "palette": ["#RRGGBB", "#RRGGBB", "#RRGGBB"],
    "hair": "...",
    "accessories": "... or empty string",
    "attitude": "...",
    "why": "one sentence: which sounds in the song led to this look"
  }
}
The palette has 3 or 4 colours as hex codes.
"""

USER_PROMPT = """\
Listen to this song and design its coach.

The coach is {person}.

Facts measured from the audio (exact numbers; trust these over your own guess):
{facts}
"""

RETRY_PROMPT = """\
Your previous reply could not be used: {error}

Reply again with only the JSON object, in the exact shape from the instructions.
"""


def listen_and_design(
    client: FalClient,
    config: ListenConfig,
    audio_uri: str,
    profile: MusicProfile,
    max_attempts: int = 2,
    excerpt_note: str | None = None,
    person: str = "an adult dancer",
) -> CharacterSpec:
    """One call; on an invalid reply, one retry that includes the error. Then give up.

    `excerpt_note` tells the model it hears only part of the song (see excerpt.py).
    """
    facts = profile.as_prompt_facts() + (f"\n- {excerpt_note}" if excerpt_note else "")
    prompt = USER_PROMPT.format(facts=facts, person=person)
    last_error: SpecError | None = None

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    for attempt in range(max_attempts):
        if last_error is not None:
            prompt = prompt + "\n" + RETRY_PROMPT.format(error=last_error)
        result = client.run(
            config.endpoint,
            {
                "audio_url": audio_uri,
                "prompt": prompt,
                "system_prompt": SYSTEM_PROMPT,
                "model": config.model,
                "temperature": config.temperature,
                "max_tokens": config.max_tokens,
                "reasoning": config.reasoning,
            },
        )
        try:
            spec = parse_spec(result.get("output", ""))
            if not spec.character.person:
                spec.character.person = person
            return spec
        except SpecError as e:
            last_error = e

    raise SpecError(f"the audio model gave no valid character after 2 tries. Last problem: {last_error}")
