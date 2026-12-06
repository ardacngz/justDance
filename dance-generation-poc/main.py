#!/usr/bin/env python3
"""Run one explicitly selected MiniMax H3 Max experiment."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
import time

try:
    from dotenv import load_dotenv
except ImportError:  # Keep dry-run usable before optional environment setup is installed.
    def load_dotenv(path):
        if Path(path).exists():
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip() == "FAL_KEY" and value.strip():
                    os.environ.setdefault("FAL_KEY", value.strip().strip("\"'"))

from src.choreography import load_choreography
from src.fal_service import ENDPOINTS, build_payload, download_video, estimate_cost, generate, upload_file
from src.prompt_builder import build_prompt
from src.media_utils import extract_last_frame, concatenate_videos

ROOT = Path(__file__).parent


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", required=True, choices=["01", "02", "03", "04", "05"])
    parser.add_argument("--image")
    parser.add_argument("--audio")
    parser.add_argument("--duration", type=float)
    parser.add_argument("--resolution", choices=["480P", "768P", "1080P"], default="768P")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--prompt-expansion", choices=["disabled", "balanced", "quality"], default="disabled")
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--max-cost", type=float, default=1.0)
    args = parser.parse_args(argv)
    if args.run:
        args.dry_run = False
    if args.experiment in ("02", "03", "04") and not args.image:
        parser.error(f"Experiment {args.experiment} requires --image")
    if args.experiment in ("03", "04") and not args.audio:
        parser.error(f"Experiment {args.experiment} requires --audio")
    load_dotenv(ROOT / ".env")
    choreography = load_choreography(ROOT / "experiments" / f"0{int(args.experiment)}_{['text_to_video','image_to_video','image_and_target_audio','reference_audio','consecutive_clips'][int(args.experiment)-1]}.json")
    duration = args.duration or choreography["duration"]
    prompt = build_prompt(choreography)
    if args.experiment == "04":
        prompt += "\nUse Image 1 as the dancer appearance reference and Audio 1 as the music and rhythm reference. Keep the dancer's movements aligned with Audio 1 while following the timestamped choreography."
    cost = estimate_cost(duration, args.resolution)
    if cost > args.max_cost:
        parser.error(f"Estimated video cost ${cost:.2f} exceeds --max-cost ${args.max_cost:.2f}")
    payload_experiment = "01" if args.experiment == "05" else args.experiment
    if args.experiment == "05":
        first_data = dict(choreography)
        first_data["duration"] = duration / 2
        first_data["choreography"] = [dict(choreography["choreography"][0], start=0, end=duration / 2)]
        prompt = build_prompt(first_data)
        call_duration = duration / 2
    else:
        call_duration = duration
    payload = build_payload(payload_experiment, prompt, call_duration, args.resolution, args.seed, args.prompt_expansion,
                            "<uploaded image URL>" if args.image else None, "<uploaded audio URL>" if args.audio else None)
    endpoint_label = "minimax/h3-max/text-to-video then minimax/h3-max/image-to-video" if args.experiment == "05" else ENDPOINTS[args.experiment]
    print(f"Endpoint: {endpoint_label}\nPrompt:\n{prompt}\nParameters per call:\n{json.dumps(payload, indent=2)}\nEstimated total video cost (estimate only; reference inputs may add charges): ${cost:.2f}")
    if args.dry_run:
        return 0
    if not os.getenv("FAL_KEY"):
        print("Error: FAL_KEY is missing. No request submitted.", file=sys.stderr)
        return 2
    try:
        if args.image:
            uploaded_image = upload_file(args.image)
            if args.experiment == "04":
                payload["reference_image_urls"] = [uploaded_image]
            else:
                payload["image_url"] = uploaded_image
        if args.audio:
            uploaded_audio = upload_file(args.audio)
            if args.experiment == "03":
                payload["target_audio_url"] = uploaded_audio
            elif args.experiment == "04":
                payload["reference_audio_urls"] = [uploaded_audio]
        stamp = datetime.now(timezone.utc)
        out = ROOT / "outputs" / f"{args.experiment}_{stamp.strftime('%Y%m%dT%H%M%SZ')}"
        out.mkdir(parents=True)
        (out / "request.json").write_text(json.dumps({"endpoint": endpoint_label, "payload": payload}, indent=2), encoding="utf-8")
        (out / "prompt.txt").write_text(prompt, encoding="utf-8")
        (out / "choreography.json").write_text(json.dumps(choreography, indent=2), encoding="utf-8")
        if args.experiment == "05":
            first_data = dict(choreography)
            first_data["duration"] = duration / 2
            first_data["choreography"] = [dict(choreography["choreography"][0], start=0, end=duration / 2)]
            second_data = dict(choreography)
            second_data["duration"] = duration / 2
            second_move = choreography["choreography"][-1]
            second_data["choreography"] = [dict(second_move, start=0, end=duration / 2)]
            first_payload = build_payload("01", build_prompt(first_data), duration / 2, args.resolution, args.seed, args.prompt_expansion)
            first_result, elapsed_first = generate(ENDPOINTS["01"], first_payload)
            first_video = first_result.get("video", {}).get("url")
            if not first_video:
                raise RuntimeError("First clip response did not contain video.url")
            download_video(first_video, out / "clip_01.mp4")
            frame = out / "clip_01_last_frame.png"
            extract_last_frame(out / "clip_01.mp4", frame)
            second_payload = build_payload("02", build_prompt(second_data), duration / 2, args.resolution, args.seed, args.prompt_expansion, upload_file(frame))
            result, elapsed_second = generate(ENDPOINTS["02"], second_payload)
            elapsed = elapsed_first + elapsed_second
            second_video = result.get("video", {}).get("url")
            if not second_video:
                raise RuntimeError("Second clip response did not contain video.url")
            download_video(second_video, out / "clip_02.mp4")
            concatenate_videos(out / "clip_01.mp4", out / "clip_02.mp4", out / "video.mp4")
        else:
            result, elapsed = generate(ENDPOINTS[args.experiment], payload)
        (out / "response.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        if args.experiment != "05":
            video = result.get("video", {})
            if not video.get("url"):
                raise RuntimeError("API response did not contain video.url")
            download_video(video["url"], out / "video.mp4")
        metadata = {"experiment": args.experiment, "endpoint": ENDPOINTS[args.experiment], "request_id": result.get("request_id"),
                    "parameters": {k: v for k, v in payload.items() if k not in ("image_url", "target_audio_url", "reference_image_urls", "reference_audio_urls")},
                    "requested_duration": duration, "actual_duration": None, "resolution": args.resolution, "seed": args.seed,
                    "estimated_cost_usd": cost, "cost_is_estimate": True, "timings": result.get("timings"),
                    "total_elapsed_seconds": elapsed, "generation_timestamp": stamp.isoformat()}
        (out / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        print(f"Saved generation to {out}")
        return 0
    except Exception as exc:
        print(f"Error: {exc}\nRequest was not automatically retried.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
