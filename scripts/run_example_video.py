"""Run the explicitly paid, single-song end-to-end demo."""
from __future__ import annotations

import json
import hashlib
import os
import shutil
import subprocess
import sys
import time
import argparse
from fractions import Fraction
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")
from justdance.choreography.gemini_client import refine_with_gemini
from justdance.choreography.library import load_library
from justdance.choreography.loader import load_analysis, validate_audio
from justdance.choreography.mapping import load_mapping
from justdance.choreography.planner import plan_choreography
from justdance.choreography.refiner import apply_refinement, proposal_payload
from justdance.video_prompt import build_video_prompt


BASE = ROOT / "examples/example-tralala"
OUT = BASE / "output"
ANALYSIS = BASE / "analysis.json"
AUDIO = BASE / "input.wav"
LIBRARY = ROOT / "moves.json"
MAPPING = ROOT / "assets/choreography/mapping_rules.json"
VIDEO_ENDPOINT = "minimax/h3-max/reference-to-video"


def write_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class RecordingFalClient:
    """Preserve the teammate client's behavior while retaining returned usage metadata."""
    def __init__(self):
        from justdance.character.fal import FalHttpClient
        self.client = FalHttpClient()
        self.calls = []

    def run(self, endpoint, arguments):
        result = self.client.run(endpoint, arguments)
        self.calls.append({"endpoint": endpoint, "usage": result.get("usage")})
        return result

    def download(self, url, dest):
        return self.client.download(url, dest)


def main():
    global BASE, OUT, ANALYSIS, AUDIO
    parser = argparse.ArgumentParser(description="Run one paid choreography-to-video demo")
    parser.add_argument("--song-dir", type=Path, default=BASE,
                        help="directory containing normalized input.wav and analysis.json")
    args = parser.parse_args()
    BASE = args.song_dir if args.song_dir.is_absolute() else ROOT / args.song_dir
    OUT, ANALYSIS, AUDIO = BASE / "output", BASE / "analysis.json", BASE / "input.wav"
    provider = os.getenv("GEMINI_PROVIDER", "fal")
    if not os.getenv("FAL_KEY") or (provider == "google" and not os.getenv("GEMINI_API_KEY")):
        raise RuntimeError("FAL_KEY is required; GEMINI_API_KEY is only needed when GEMINI_PROVIDER=google")
    OUT.mkdir(parents=True, exist_ok=True)
    for filename in ("input.wav", "analysis.json"):
        if not (BASE / filename).is_file():
            raise FileNotFoundError(BASE / filename)

    analysis = load_analysis(ANALYSIS)
    audio_info = validate_audio(analysis, AUDIO)
    if audio_info["duration_s"] > 15:
        raise ValueError("Reference audio accepts at most 15 seconds")
    if analysis.tempo.meter != 4:
        raise ValueError(f"Unsupported time signature {analysis.tempo.meter}/4; refusing incorrect choreography")
    library = load_library(LIBRARY)
    if library.version != "0.3":
        raise ValueError(f"Expected canonical moves.json v0.3, found {library.version}")
    mapping = load_mapping(MAPPING)

    # Conservative cap before paid requests: Gemini output upper bound, one
    # character audio request (<$0.05 provision), one rounded-up FLUX MP, and
    # H3 duration including its documented 0.7s overrun plus 4096 reference tokens.
    duration = audio_info["duration_s"]
    ceiling = .05 + .05 + .05 + (duration + .7) * .05 + .02
    if ceiling >= 2:
        raise RuntimeError(f"Conservative planned cost ${ceiling:.2f} reaches the $2 limit")
    print(f"Inputs validated; conservative single-run upper estimate: ${ceiling:.3f} (< $2).")

    baseline = plan_choreography(analysis, library, mapping, "easy", 42, wav_metadata=audio_info)
    if baseline.validation.get("structural_validation") != "passed":
        raise RuntimeError(f"Baseline failed validation: {baseline.validation}")
    baseline_path = OUT / "choreography_baseline.json"
    baseline_path.write_text(baseline.model_dump_json(indent=2), encoding="utf-8")
    payload = proposal_payload(analysis, library, baseline, "easy", baseline.generation["posture"])
    report_path = OUT / "refinement_report.json"
    raw_path = OUT / "choreography_refined.json"
    final_path = OUT / "choreography.json"
    if report_path.exists() and raw_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("status") != "response_received":
            raise RuntimeError("Existing refinement is incomplete; refusing to send a second paid Gemini request")
        recorded_provider = report.get("metadata", {}).get("provider", "google")
        recorded_provider = "fal" if str(recorded_provider).lower().startswith("fal") else "google"
        if recorded_provider != provider:
            raise RuntimeError(
                f"Existing refinement used provider={recorded_provider}; current provider={provider}. "
                "Refusing to reuse a result from another provider or submit another paid request."
            )
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        gemini = report["metadata"]
        print("Reusing the already completed Gemini response; no second Gemini call will be made.")
    else:
        start = time.perf_counter()
        raw, gemini = refine_with_gemini(payload, mode="llm-audio", audio_path=AUDIO,
                                         model=(os.getenv("FAL_GEMINI_MODEL", "google/gemini-3.8-flash") if provider == "fal" else os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")),
                                         provider=provider,
                                         max_output_tokens=4096)
        gemini["latency_seconds"] = round(time.perf_counter() - start, 3)
        usage = gemini.get("usage") or {}
        in_tokens, out_tokens = usage.get("total_input_tokens"), usage.get("total_output_tokens")
        thoughts = usage.get("total_thought_tokens", 0) or 0
        gemini["estimated_cost_usd"] = (float(usage["cost"]) if isinstance(usage.get("cost"), (int, float))
                                         else ((in_tokens * .30 + (out_tokens + thoughts) * 2.50) / 1_000_000
                                               if isinstance(in_tokens, int) and isinstance(out_tokens, int) else None))
        (OUT / "choreography_refined.json").write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        write_json(report_path, {"status": "response_received", "metadata": gemini})
    try:
        refined = apply_refinement(raw, analysis, library, baseline, mapping)
    except (ValueError, TypeError) as exc:
        from justdance.choreography.validator import validate_choreography
        refined = baseline.model_copy(deep=True)
        refined.generation["strategy"] = "rule_based+gemini_refinement_rejected"
        refined.warnings.append(f"Gemini proposal rejected; valid baseline retained: {exc}")
        refined.validation = validate_choreography(refined, analysis, library, mapping)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report.update({"status": "rejected_baseline_retained", "validation_error": str(exc),
                       "fallback_used": True, "automatic_retry": False})
        write_json(report_path, report)
        print(f"Gemini proposal rejected; continuing with validated baseline: {exc}")
    if refined.validation.get("structural_validation") != "passed":
        raise RuntimeError(f"Gemini choreography failed validation: {refined.validation}")
    final_path.write_text(refined.model_dump_json(indent=2), encoding="utf-8")

    # Teammate's existing character pipeline, with one audio call and one image
    # request only. This staging folder contains symlinks to the unchanged inputs.
    from justdance.character.config import CharacterConfig, ImageConfig
    from justdance.character.checks import MediapipePoseDetector
    from justdance.character.stage import run_character_stage

    stage_dir = OUT / ".character-stage"
    stage_dir.mkdir(exist_ok=True)
    for source, dest in ((ANALYSIS, stage_dir / "analysis.json"), (AUDIO, stage_dir / "input.wav")):
        if not dest.exists():
            dest.symlink_to(source.resolve())
    config = CharacterConfig(image=ImageConfig(num_candidates=1, max_rounds=1))
    char_started = time.perf_counter()
    character_client = RecordingFalClient()
    character = run_character_stage(stage_dir, character_client, MediapipePoseDetector(config.checks),
                                    config, reroll=True, listen_attempts=1)
    shutil.copyfile(stage_dir / "coach.png", OUT / "character.png")
    write_json(OUT / "character.json", character.model_dump(mode="json"))
    character_latency = round(time.perf_counter() - char_started, 3)
    character_usage_cost = sum(
        float(call["usage"]["cost"]) for call in character_client.calls
        if isinstance(call.get("usage"), dict) and isinstance(call["usage"].get("cost"), (int, float))
    )

    # Conservative reference billing guard from actual PNG dimensions and audio length.
    from PIL import Image
    with Image.open(OUT / "character.png") as image:
        image_tokens = image.width * image.height / 1024
        image_megapixels = (image.width * image.height + 999_999) // 1_000_000
    image_cost = image_megapixels * .025
    reference_tokens = int(image_tokens * 2 + duration * 80)  # image reference + identical opening frame
    ref_cost = max(0, reference_tokens - 4096) / 1000 * .02
    estimated_video = (duration + .7) * .05 + ref_cost
    current_spend_ceiling = .05 + .05 + .05 + estimated_video
    if current_spend_ceiling >= 2:
        raise RuntimeError(f"Reference token estimate exceeds budget: total ${current_spend_ceiling:.2f}")

    description = character.character.summary
    prompt = build_video_prompt(refined, library, description, audio_duration_s=duration)
    (OUT / "video_prompt.txt").write_text(prompt, encoding="utf-8")

    import fal_client
    upload_started = time.perf_counter()
    image_url = fal_client.upload_file(OUT / "character.png")
    audio_url = fal_client.upload_file(AUDIO)
    video_request = {
        "prompt": prompt,
        "reference_image_urls": [image_url],
        "reference_audio_urls": [audio_url],
        "image_url": image_url,
        "duration": duration,
        "resolution": "480P",
        "prompt_expansion_mode": "disabled",
        "enable_safety_checker": True,
        "seed": 42,
        "aspect_ratio": "adaptive",
    }
    write_json(OUT / "video_request.json", video_request)
    video_started = time.perf_counter()
    response = fal_client.subscribe(VIDEO_ENDPOINT, arguments=video_request,
                                    headers={"X-Fal-No-Retry": "1"})
    response["request_elapsed_seconds"] = round(time.perf_counter() - video_started, 3)
    write_json(OUT / "video_response.json", response)
    video_file = response.get("video", {})
    if not video_file.get("url"):
        raise RuntimeError("H3 Max response has no video.url")
    download = requests.get(video_file["url"], timeout=180)
    download.raise_for_status()
    (OUT / "raw_video.mp4").write_bytes(download.content)

    ffprobe = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    probe = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json",
                            str(OUT / "raw_video.mp4")], check=True, capture_output=True, text=True)
    raw_info = json.loads(probe.stdout)
    raw_video = next(s for s in raw_info["streams"] if s["codec_type"] == "video")
    raw_duration = float(raw_info["format"]["duration"])
    fps = float(Fraction(raw_video.get("avg_frame_rate", "24/1")))
    video_short = raw_duration < duration - 1e-6
    video_source = OUT / "raw_video.mp4"
    # Trim to the nearest whole video frame in a video-only pass. A separate
    # final mux keeps the complete WAV even if its duration exceeds video by a
    # fraction of one frame; -shortest/-t would risk cutting the source audio.
    if not video_short:
        target_frames = max(1, round(duration * fps))
        trimmed = OUT / ".video_trimmed.mp4"
        subprocess.run([ffmpeg, "-y", "-i", str(video_source), "-map", "0:v:0", "-an",
                        "-frames:v", str(target_frames), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        str(trimmed)], check=True)
        video_source = trimmed
    subprocess.run([ffmpeg, "-y", "-i", str(video_source), "-i", str(AUDIO),
                    "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                    str(OUT / "final_video.mp4")], check=True)
    final_probe = json.loads(subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format",
                                            "-of", "json", str(OUT / "final_video.mp4")],
                                           check=True, capture_output=True, text=True).stdout)
    streams = final_probe["streams"]
    metadata = {
        "song_slug": analysis.song.slug, "audio_sha256": audio_info["sha256"], "analysis_sha256": sha256(ANALYSIS),
        "canonical_moves_version": library.version, "seed": 42, "difficulty": "easy",
        "gemini": gemini, "character_image_model": character.image.model,
        "character_stage_latency_seconds": character_latency,
        "character_calls": character_client.calls,
        "character_usage_cost_usd": character_usage_cost,
        "character_image_estimated_cost_usd": image_cost,
        "h3_max": {"endpoint": VIDEO_ENDPOINT, "requested_duration_s": duration,
                   "raw_video_duration_s": raw_duration, "resolution": "480P", "seed": response.get("seed", 42),
                   "reference_tokens_reported": response.get("reference_tokens"),
                   "estimated_cost_usd": estimated_video,
                   "inference_seconds": response.get("timings", {}).get("inference"),
                   "upload_elapsed_seconds": round(time.perf_counter()-upload_started, 3)},
        "final": {"path": "final_video.mp4", "duration_s": float(final_probe["format"]["duration"]),
                  "video_duration_s": float(next(s["duration"] for s in streams if s["codec_type"] == "video")),
                  "audio_duration_s": float(next(s["duration"] for s in streams if s["codec_type"] == "audio")),
                  "video_codec": next(s["codec_name"] for s in streams if s["codec_type"] == "video"),
                  "audio_codec": next(s["codec_name"] for s in streams if s["codec_type"] == "audio"),
                  "audio_duration_mismatch": video_short},
        "gemini_estimated_cost_usd": gemini.get("estimated_cost_usd"),
        "total_estimated_api_cost_usd": (gemini.get("estimated_cost_usd") or .05) + character_usage_cost + image_cost + estimated_video,
    }
    write_json(OUT / "metadata.json", metadata)
    print(json.dumps({"baseline": str(OUT / "choreography_baseline.json"),
                      "final_choreography": str(OUT / "choreography.json"),
                      "character": str(OUT / "character.png"),
                      "raw_video_duration_s": raw_duration,
                      "final_video": str(OUT / "final_video.mp4"),
                      "final_duration_s": metadata["final"]["duration_s"],
                      "estimated_total_api_cost_usd": metadata["total_estimated_api_cost_usd"],
                      "audio_duration_mismatch": video_short}, indent=2))


if __name__ == "__main__":
    main()
