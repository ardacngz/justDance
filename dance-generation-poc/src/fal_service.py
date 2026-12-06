"""fal.ai request construction and execution."""
import os
import time
from pathlib import Path
from typing import Any


ENDPOINTS = {
    "01": "minimax/h3-max/text-to-video",
    "02": "minimax/h3-max/image-to-video",
    "03": "minimax/h3-max/image-to-video",
    "04": "minimax/h3-max/reference-to-video",
    "05": "minimax/h3-max/image-to-video",
}
RATES = {"480P": 0.05, "768P": 0.08, "1080P": 0.16}


def estimate_cost(duration: float, resolution: str) -> float:
    if resolution not in RATES or duration <= 0:
        raise ValueError("Unsupported resolution or duration")
    return round(duration * RATES[resolution], 4)


def build_payload(experiment: str, prompt: str, duration: float = 6, resolution: str = "768P",
                  seed: int | None = None, prompt_expansion: str = "disabled", image_url: str | None = None,
                  audio_url: str | None = None) -> dict[str, Any]:
    endpoint = ENDPOINTS[experiment]
    payload: dict[str, Any] = {"prompt": prompt, "duration": duration, "resolution": resolution,
                               "enable_safety_checker": True, "prompt_expansion_mode": prompt_expansion}
    if seed is not None:
        payload["seed"] = seed
    if experiment == "01":
        payload["aspect_ratio"] = "16:9"
    elif experiment in ("02", "05"):
        if not image_url:
            raise ValueError(f"Experiment {experiment} requires an image")
        payload["image_url"] = image_url
    elif experiment == "03":
        if not image_url or not audio_url:
            raise ValueError("Experiment 03 requires an image and audio")
        payload.update(image_url=image_url, target_audio_url=audio_url)
    elif experiment == "04":
        if not image_url or not audio_url:
            raise ValueError("Experiment 04 requires an image and audio")
        payload["reference_image_urls"] = [image_url]
        payload["reference_audio_urls"] = [audio_url]
        payload["aspect_ratio"] = "adaptive"
    return payload


def _fal_client():
    if not os.getenv("FAL_KEY"):
        raise RuntimeError("FAL_KEY is missing. Set it in the environment or .env file.")
    import fal_client
    return fal_client


def upload_file(path: str | Path) -> str:
    return _fal_client(). upload_file(str(path))


def generate(endpoint: str, payload: dict[str, Any]) -> tuple[dict[str, Any], float]:
    client = _fal_client()
    start = time.monotonic()
    try:
        result = client.subscribe(endpoint, arguments=payload, with_logs=False)
    except Exception as exc:
        message = str(exc).lower()
        if "401" in message or "unauthorized" in message:
            raise RuntimeError("fal.ai authentication failed; check FAL_KEY.") from exc
        if "credit" in message or "402" in message or "payment" in message:
            raise RuntimeError("fal.ai reports insufficient credits or a payment issue.") from exc
        raise RuntimeError(f"fal.ai generation failed: {exc}") from exc
    return result, time.monotonic() - start


def download_video(url: str, destination: str | Path) -> None:
    import requests
    try:
        response = requests.get(url, timeout=120)
        response.raise_for_status()
        Path(destination).write_bytes(response.content)
    except requests.RequestException as exc:
        raise RuntimeError(f"Video download failed: {exc}") from exc
