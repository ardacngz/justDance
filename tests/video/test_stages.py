"""Video stage with a fake fal client, and assembly with real ffmpeg on a tiny test video."""

import json
import shutil
import subprocess
import wave

import pytest

from justdance.assembly.stage import run_assembly_stage
from justdance.character.default import DEFAULT_DIR
from justdance.routine.stage import run_routine_stage
from justdance.video.stage import ENDPOINT, run_video_stage

from tests.routine.test_stage import render  # noqa: F401  (fixture)


class FakeFal:
    def __init__(self):
        self.calls, self.uploads = [], []

    def upload(self, path):
        self.uploads.append(path.name)
        return f"https://fake/{path.name}"

    def run(self, endpoint, arguments, on_update):
        on_update("fal is generating the video")
        self.calls.append((endpoint, arguments))
        return {"video": {"url": "https://fake/video.mp4"}, "seed": 42}

    def download(self, url, dest):
        dest.write_bytes(b"fake mp4")


@pytest.fixture
def routed(render):  # noqa: F811
    song, rdir = render
    run_routine_stage(song, rdir, refine=False, log=lambda _: None)
    shutil.copy(DEFAULT_DIR / "coach.png", song / "coach.png")
    shutil.copy(DEFAULT_DIR / "character.json", song / "character.json")
    return song, rdir


def stages(rdir):
    return json.loads((rdir / "render.json").read_text())["stages"]


def test_video_stage_sends_coach_song_and_routine(routed):
    song, rdir = routed
    fal = FakeFal()
    run_video_stage(song, rdir, client=fal, log=lambda _: None)

    assert fal.uploads == ["coach.png", "input.wav"]
    endpoint, args = fal.calls[0]
    assert endpoint == ENDPOINT
    assert args["reference_image_urls"] == ["https://fake/coach.png"]
    assert args["reference_audio_urls"] == ["https://fake/input.wav"]
    assert args["duration"] == pytest.approx(8.135, abs=1e-3)
    assert "0.000–4.067s (beats [0,8))" in args["prompt"]
    assert (rdir / "raw_video.mp4").read_bytes() == b"fake mp4"
    v = stages(rdir)["video"]
    assert v["status"] == "done" and v["done"] == v["total"] == 1 and v["fal_cost_usd"] > 0

    again = FakeFal()
    run_video_stage(song, rdir, client=again, log=lambda _: None)
    assert again.calls == []  # same inputs: the video is reused, no second paid call


def test_video_stage_failure_is_recorded(routed):
    song, rdir = routed

    class Broken(FakeFal):
        def run(self, endpoint, arguments, on_update):
            return {"detail": "content policy"}

    with pytest.raises(RuntimeError, match="returned no video"):
        run_video_stage(song, rdir, client=Broken(), log=lambda _: None)
    v = stages(rdir)["video"]
    assert v["status"] == "failed" and "content policy" in v["error"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_assembly_puts_the_song_over_the_video(routed):
    _, rdir = routed
    # a 6 s silent test video, shorter than the 8.1 s trim: the last frame is held
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=24",
                    "-t", "6", "-pix_fmt", "yuv420p", str(rdir / "raw_video.mp4")], check=True)
    out = run_assembly_stage(rdir, log=lambda _: None)

    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                                       str(out)], capture_output=True, text=True, check=True).stdout)
    kinds = sorted(s["codec_type"] for s in probe["streams"])
    assert kinds == ["audio", "video"]
    with wave.open(str(rdir / "input.wav")) as w:
        trim = w.getnframes() / w.getframerate()
    assert float(probe["format"]["duration"]) == pytest.approx(trim, abs=0.1)
    assert stages(rdir)["assembly"]["status"] == "done"


def test_assembly_without_a_video_fails(routed):
    _, rdir = routed
    with pytest.raises(FileNotFoundError):
        run_assembly_stage(rdir, log=lambda _: None)
    assert stages(rdir)["assembly"]["status"] == "failed"
