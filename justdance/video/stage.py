"""Make the dance video for one render with one fal call.

    runs/<song-id>/coach.png, character.json          (coach stage)
    renders/<render-id>/routine.json, input.wav        (routine stage)
 -> renders/<render-id>/video_prompt.txt, video_request.json, video_response.json
 -> renders/<render-id>/raw_video.mp4                  (no sound; assembly adds the song)
 -> render.json stages.video                           running / done / failed

The model gets the coach image as the reference, the trimmed song as reference
audio and the routine as a timed prompt (src/justdance/video_prompt.py), the
same request as scripts/run_example_video.py. A request that was already made
with the same inputs is reused, so a retry after a later failure costs nothing.
"""

from __future__ import annotations

import hashlib
import json
import time
import wave
from pathlib import Path
from typing import Callable

from justdance.runs import update_stage

ROOT = Path(__file__).resolve().parents[2]
MOVES = ROOT / "moves.json"
ENDPOINT = "minimax/h3-max/reference-to-video"
RESOLUTION = "480P"
SEED = 42
USD_PER_SECOND = 0.05  # H3 Max list price, for the estimate on the progress screen
RAW_VIDEO = "raw_video.mp4"


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class FalVideoClient:
    """The real fal calls: upload files, run the model, download the result."""

    def __init__(self):
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        import fal_client
        self.fal = fal_client

    def upload(self, path: Path) -> str:
        return self.fal.upload_file(path)

    def run(self, endpoint: str, arguments: dict, on_update: Callable[[str], None]) -> dict:
        def queue_update(status):
            name = type(status).__name__
            if name == "Queued":
                on_update(f"Waiting in fal's queue (position {getattr(status, 'position', '?')})")
            elif name == "InProgress":
                on_update("fal is generating the video")
        return self.fal.subscribe(endpoint, arguments=arguments, on_queue_update=queue_update,
                                  headers={"X-Fal-No-Retry": "1"}, client_timeout=30 * 60)

    def download(self, url: str, dest: Path) -> None:
        import requests
        response = requests.get(url, timeout=300)
        response.raise_for_status()
        dest.write_bytes(response.content)


def build_prompt(render_dir: Path, song_dir: Path, duration: float) -> str:
    from justdance.choreography.library import load_library
    from justdance.schemas.choreography import Choreography
    from justdance.video_prompt import build_video_prompt

    data = json.loads((render_dir / "routine.json").read_text(encoding="utf-8"))
    data.pop("trim", None)  # written by the first version of the routine stage
    routine = Choreography.model_validate(data)
    try:
        character = json.loads((song_dir / "character.json").read_text(encoding="utf-8"))
        design = character["character"]
        description = ", ".join(part.rstrip(".") for part in (design.get("person"), design["summary"]) if part)
    except (OSError, ValueError, KeyError):
        description = "the dancer shown in Image 1"
    return build_video_prompt(routine, load_library(MOVES), description, audio_duration_s=duration)


def run_video_stage(song_dir: Path, render_dir: Path, *, client=None, log: Callable[[str], None] = print) -> Path:
    song_dir, render_dir = Path(song_dir), Path(render_dir)
    update_stage(render_dir, "video", status="running", done=0, total=1, error=None, finished_at=None,
                 started_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"), message="Writing the video prompt")
    try:
        cost = _make_video(song_dir, render_dir, client, log)
    except BaseException as exc:
        update_stage(render_dir, "video", status="failed", error=str(exc) or type(exc).__name__,
                     finished_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        raise
    update_stage(render_dir, "video", status="done", done=1, total=1, fal_cost_usd=cost,
                 message="Video made", finished_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    return render_dir / RAW_VIDEO


def _make_video(song_dir: Path, render_dir: Path, client, log) -> float:
    audio, coach = render_dir / "input.wav", song_dir / "coach.png"
    for needed in (render_dir / "routine.json", audio, coach):
        if not needed.exists():
            raise FileNotFoundError(f"{needed} is missing")
    with wave.open(str(audio)) as w:
        duration = w.getnframes() / w.getframerate()
    prompt = build_prompt(render_dir, song_dir, duration)
    (render_dir / "video_prompt.txt").write_text(prompt, encoding="utf-8")
    estimate = round((duration + 0.7) * USD_PER_SECOND, 2)

    key = {"endpoint": ENDPOINT, "prompt": prompt, "coach_sha256": _sha(coach), "audio_sha256": _sha(audio),
           "duration": duration, "resolution": RESOLUTION, "seed": SEED}
    done_path = render_dir / "video_request.json"
    if (render_dir / RAW_VIDEO).exists() and done_path.exists():
        saved = json.loads(done_path.read_text(encoding="utf-8"))
        if saved.get("key") == key:
            log("Reusing the video already made for these inputs (no fal call)")
            return saved.get("estimated_cost_usd", estimate)

    client = client or FalVideoClient()
    update_stage(render_dir, "video", message="Uploading the coach and the song")
    image_url, audio_url = client.upload(coach), client.upload(audio)
    arguments = {
        "prompt": prompt,
        "reference_image_urls": [image_url],
        "reference_audio_urls": [audio_url],
        "image_url": image_url,
        "duration": duration,
        "resolution": RESOLUTION,
        "prompt_expansion_mode": "disabled",
        "enable_safety_checker": True,
        "seed": SEED,
        "aspect_ratio": "adaptive",
    }
    update_stage(render_dir, "video", message=f"Sending the request to fal (about ${estimate:.2f})")
    log(f"{ENDPOINT}: {duration:.1f} s, about ${estimate:.2f}")
    started = time.perf_counter()
    response = client.run(ENDPOINT, arguments, lambda message: update_stage(render_dir, "video", message=message))
    _write_json(render_dir / "video_response.json", response)
    url = (response.get("video") or {}).get("url")
    if not url:
        raise RuntimeError(f"{ENDPOINT} returned no video: {json.dumps(response)[:300]}")
    update_stage(render_dir, "video", message="Downloading the video")
    client.download(url, render_dir / RAW_VIDEO)
    log(f"Video made in {time.perf_counter() - started:.0f} s")
    _write_json(done_path, {"key": key, "arguments": arguments, "estimated_cost_usd": estimate})
    return estimate
