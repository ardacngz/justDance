"""Gemini through fal.ai's OpenRouter-backed endpoints, authenticated with FAL_KEY."""
import json
import os
import re
import time
from pathlib import Path

from justdance.schemas.choreography import RefinementResponse

TEXT_ENDPOINT = "openrouter/router"
AUDIO_ENDPOINT = "openrouter/router/audio"
DEFAULT_MODEL = "google/gemini-3.8-flash"


def refine_with_fal(payload, *, mode, audio_path=None, model=None,
                    system_prompt_path="prompts/choreography_refiner.txt", max_output_tokens=4096,
                    client=None, uploader=None):
    if mode not in {"llm-text", "llm-audio"}:
        raise ValueError("mode must be llm-text or llm-audio")
    if mode == "llm-audio" and not audio_path:
        raise ValueError("llm-audio requires the original WAV path")
    if not os.getenv("FAL_KEY"):
        raise ValueError("FAL_KEY is not configured; add the fal.ai key to the ignored root .env")

    if client is None:
        from justdance.character.fal import FalHttpClient
        client = FalHttpClient()
    if model is None:
        model = os.getenv("FAL_GEMINI_MODEL", DEFAULT_MODEL)

    audio_url = None
    if mode == "llm-audio":
        if uploader is None:
            import fal_client
            uploader = fal_client.upload_file
        audio_url = uploader(Path(audio_path))

    system_prompt = Path(system_prompt_path).read_text(encoding="utf-8")
    system_prompt += "\n\nReturn one JSON object matching this exact JSON Schema; do not use markdown fences:\n"
    system_prompt += json.dumps(RefinementResponse.model_json_schema(), ensure_ascii=False)
    arguments = {
        "prompt": json.dumps(payload, ensure_ascii=False),
        "system_prompt": system_prompt,
        "model": model,
        "temperature": 0.2,
        "max_tokens": max_output_tokens,
        "reasoning": True,
    }
    if mode == "llm-audio":
        arguments["audio_url"] = audio_url

    endpoint = AUDIO_ENDPOINT if mode == "llm-audio" else TEXT_ENDPOINT
    started = time.perf_counter()
    response = client.run(endpoint, arguments)
    latency = time.perf_counter() - started
    if response.get("error"):
        raise RuntimeError(f"fal {endpoint} failed: {response['error']}")
    output = response.get("output")
    if not isinstance(output, str) or not output.strip():
        raise ValueError("fal response did not contain structured JSON output")
    output = output.strip()
    output = re.sub(r"^```(?:json)?\s*|\s*```$", "", output, flags=re.IGNORECASE)
    try:
        raw = json.loads(output)
        RefinementResponse.model_validate(raw)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise ValueError(f"fal response did not match the choreography response schema: {exc}") from exc
    return raw, {
        "provider": "fal.ai / OpenRouter",
        "endpoint": endpoint,
        "model": model,
        "usage": response.get("usage"),
        "latency_seconds": latency,
        "automatic_retry": False,
    }
