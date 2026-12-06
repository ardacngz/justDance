"""Step 4: generate candidate coach images with a text-to-image model on fal."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import ImageConfig
from .fal import FalClient


@dataclass
class Candidate:
    path: Path
    seed: int | None


def generate_candidates(
    client: FalClient,
    config: ImageConfig,
    prompt: str,
    out_dir: Path,
    round_index: int,
) -> list[Candidate]:
    out_dir.mkdir(parents=True, exist_ok=True)
    arguments = {
        "prompt": prompt,
        "image_size": config.image_size,
        "num_images": config.num_candidates,
        "output_format": config.output_format,
    }
    if config.num_inference_steps is not None:
        arguments["num_inference_steps"] = config.num_inference_steps
    if config.acceleration is not None:
        arguments["acceleration"] = config.acceleration
    result = client.run(config.endpoint, arguments)
    images = result.get("images") or []
    if not images:
        raise RuntimeError(f"{config.endpoint} returned no images")

    # fal returns one seed for the batch; image i of a batch is not reproducible on
    # its own, so only a single-image batch gets a usable seed.
    seed = result.get("seed") if len(images) == 1 else None

    candidates = []
    for i, image in enumerate(images):
        path = out_dir / f"round{round_index}_{i}.{config.output_format}"
        client.download(image["url"], path)
        candidates.append(Candidate(path=path, seed=seed))
    return candidates
