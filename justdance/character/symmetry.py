"""Step 5b: a vision model checks that the coach looks the same when mirrored.

Left/right moves are made by flipping the video (moves.json `generation.mode: flip`),
so hair over one shoulder, a band on one wrist or a logo would jump sides. Pixel
comparisons cannot tell this apart from ordinary pose and lighting differences, so a
vision LLM looks at each image that passed the pose checks and lists what is one-sided.
"""

from __future__ import annotations

import base64
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .config import SymmetryConfig
from .fal import FalClient

PROMPT = """\
Left/right moves in a dance video are made by mirroring this image horizontally.
Look at the person and list every detail that would look different in the mirrored image:
hair or braids falling to one side, a side part, an accessory, band or jewellery on one side only,
a one-shoulder or asymmetric garment, a logo, text, or a print or patch on one side.
Ignore the pose, the lighting and the background.
Reply with ONE JSON object only: {"symmetric": true or false, "one_sided": ["...", ...]}"""


@dataclass
class Verdict:
    symmetric: bool
    one_sided: list[str] = field(default_factory=list)
    checked: bool = True  # False when the model could not be asked or gave no usable reply
    error: str | None = None


def image_data_uri(path: Path, max_side: int = 768) -> str:
    image = Image.open(path).convert("RGB")
    image.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def parse_verdict(reply: str) -> Verdict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply.strip())
    start, end = text.find("{"), text.rfind("}")
    data = json.loads(text[start : end + 1] if start != -1 and end > start else text)
    one_sided = [str(item) for item in data.get("one_sided") or []]
    return Verdict(symmetric=bool(data["symmetric"]) and not one_sided, one_sided=one_sided)


def judge_symmetry(client: FalClient, config: SymmetryConfig, image_path: Path) -> Verdict:
    """Never blocks the coach on its own failure: an unusable reply counts as symmetric, unchecked."""
    try:
        result = client.run(config.endpoint, {
            "image_urls": [image_data_uri(image_path)],
            "prompt": PROMPT,
            "model": config.model,
            "temperature": 0,
            "max_tokens": config.max_tokens,
            "reasoning": config.reasoning,
        })
        return parse_verdict(result.get("output") or "")
    except Exception as e:  # network, fal or JSON trouble
        return Verdict(symmetric=True, checked=False, error=str(e) or type(e).__name__)
