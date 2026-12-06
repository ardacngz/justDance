"""Put the original song back over the video.

    renders/<render-id>/raw_video.mp4, input.wav  ->  renders/<render-id>/just_dance.mp4

The video is cut (or its last frame held) to the trim's exact length, so the
song is never cut short. Writes render.json stages.assembly.
"""

from __future__ import annotations

import shutil
import subprocess
import time
import wave
from pathlib import Path
from typing import Callable

from justdance.runs import update_stage

OUTPUT = "just_dance.mp4"


def _ffmpeg() -> str:
    return shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


def run_assembly_stage(render_dir: Path, *, log: Callable[[str], None] = print) -> Path:
    render_dir = Path(render_dir)
    stamp = lambda: time.strftime("%Y-%m-%dT%H:%M:%S%z")
    update_stage(render_dir, "assembly", status="running", started_at=stamp(), finished_at=None, error=None,
                 message="Adding the song to the video")
    try:
        out = _assemble(render_dir)
    except BaseException as exc:
        update_stage(render_dir, "assembly", status="failed", error=str(exc) or type(exc).__name__, finished_at=stamp())
        raise
    update_stage(render_dir, "assembly", status="done", finished_at=stamp(), message="Video ready")
    log(f"Wrote {out}")
    return out


def _assemble(render_dir: Path) -> Path:
    video, audio = render_dir / "raw_video.mp4", render_dir / "input.wav"
    for needed in (video, audio):
        if not needed.exists():
            raise FileNotFoundError(f"{needed} is missing")
    with wave.open(str(audio)) as w:
        duration = w.getnframes() / w.getframerate()
    tmp = render_dir / (".tmp-" + OUTPUT)
    result = subprocess.run([
        _ffmpeg(), "-y", "-loglevel", "error", "-i", str(video), "-i", str(audio),
        "-map", "0:v:0", "-map", "1:a:0",
        # hold the last frame if the model returned a slightly short video, then cut to the song
        "-vf", "tpad=stop_mode=clone:stop_duration=3", "-t", f"{duration:.6f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(tmp)], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()[-300:]}")
    tmp.replace(render_dir / OUTPUT)
    return render_dir / OUTPUT
