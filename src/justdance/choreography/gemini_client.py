"""Gemini provider dispatcher; the default routes through fal.ai without exposing keys."""
import base64
import json
import os
from pathlib import Path

from justdance.schemas.choreography import RefinementResponse


def refine_with_gemini(payload, *, mode, audio_path=None, model=None, system_prompt_path="prompts/choreography_refiner.txt", max_output_tokens=4096, provider=None):
    provider = provider or os.getenv("GEMINI_PROVIDER", "fal")
    if provider == "fal":
        from .fal_gemini_client import refine_with_fal
        return refine_with_fal(payload, mode=mode, audio_path=audio_path, model=model,
                               system_prompt_path=system_prompt_path, max_output_tokens=max_output_tokens)
    if provider != "google":
        raise ValueError("GEMINI_PROVIDER must be 'fal' or 'google'")
    if mode not in {"llm-text", "llm-audio"}:
        raise ValueError("mode must be llm-text or llm-audio")
    if mode == "llm-audio" and not audio_path:
        raise ValueError("llm-audio requires the original WAV path")
    from google import genai
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise ValueError("GEMINI_API_KEY is not configured")
    model = model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    prompt = Path(system_prompt_path).read_text(encoding="utf-8")
    request_input = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
    if mode == "llm-audio":
        audio = Path(audio_path).read_bytes()
        request_input.append({"type": "audio", "data": base64.b64encode(audio).decode("ascii"), "mime_type": "audio/wav"})
        request_bytes = len(json.dumps(request_input, ensure_ascii=False).encode("utf-8"))
        if request_bytes >= 20 * 1024 * 1024:
            raise ValueError("Inline audio request exceeds Gemini's 20 MB total request limit")
    client = genai.Client(api_key=key)
    response = client.interactions.create(
        model=model,
        input=request_input,
        system_instruction=prompt,
        response_format={"type": "text", "mime_type": "application/json", "schema": RefinementResponse.model_json_schema()},
        generation_config={"thinking_level": "low", "max_output_tokens": max_output_tokens},
        store=False,
        automatic_continuation=False,
    )
    text = getattr(response, "output_text", None)
    if not text:
        raise ValueError("Gemini response did not contain structured output")
    usage = getattr(response, "usage", None)
    return json.loads(text), {"model": model, "usage": usage.model_dump() if hasattr(usage, "model_dump") else None}
