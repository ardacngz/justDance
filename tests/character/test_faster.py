"""Tests for the speed-ups: an excerpt for the audio LLM, one image per round,
optional model settings, and timing logs. No test reaches fal (FakeFal)."""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from justdance.character.analysis_view import load_analysis
from justdance.character.config import CharacterConfig
from justdance.character.excerpt import pick_excerpt
from justdance.character.stage import run_character_stage

from .conftest import FIXTURES, FakeDetector, FakeFal

SR = 22050
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def analysis_json(n_counts: int = 16, count_s: float = 4.0, energies=None, pickup_s: float = 0.0) -> dict:
    """A minimal analysis.json: optional pickup, then n 8-counts of count_s seconds."""
    counts, t = [], 0.0
    if pickup_s:
        counts.append({"index": 0, "start_time": 0.0, "end_time": pickup_s, "is_pickup": True})
        t = pickup_s
    for i in range(n_counts):
        c = {"index": len(counts), "start_time": t, "end_time": t + count_s, "is_pickup": False}
        if energies is not None:
            c["energy"] = energies[i]
        counts.append(c)
        t += count_s
    return {"schema_version": "1.1", "song": {"slug": "s", "sha256": "ab" * 32, "duration_s": t + 1.0},
            "tempo": {"bpm": 120.0, "meter": 4}, "beats": [{"index": 0, "time": 0.0}], "counts8": counts}


def write_song(path: Path, loud_from: float, loud_to: float, seconds: float) -> None:
    """Quiet tone with one loud stretch."""
    t = np.arange(int(seconds * SR)) / SR
    y = 0.02 * np.sin(2 * np.pi * 220 * t)
    loud = (t >= loud_from) & (t < loud_to)
    y[loud] = 0.5 * np.sin(2 * np.pi * 220 * t[loud])
    sf.write(str(path), y, SR, subtype="PCM_16")


def load(tmp_path: Path, data: dict):
    p = tmp_path / "analysis.json"
    p.write_text(json.dumps(data))
    return load_analysis(p)


# ------------------------------------------------------------ pick_excerpt


def test_excerpt_follows_the_loudest_8_counts_from_analysis_energy(tmp_path):
    energies = [0.2] * 16
    energies[9:17] = [0.9] * 7  # counts 9-15 are the loud part
    a = load(tmp_path, analysis_json(energies=energies))
    e = pick_excerpt(a, tmp_path / "unused.wav", seconds=30)
    assert e.source == "analysis energy"
    assert (e.start_s, e.end_s) == (36.0, 64.0)  # 8-count aligned: 7 counts x 4 s = 28 s
    assert e.start_s % 4 == 0 and e.end_s % 4 == 0


def test_excerpt_uses_the_audio_when_analysis_has_no_energy(tmp_path):
    a = load(tmp_path, analysis_json())  # no energy fields
    wav = tmp_path / "input.wav"
    write_song(wav, loud_from=20.0, loud_to=52.0, seconds=65.0)
    e = pick_excerpt(a, wav, seconds=30)
    assert e.source == "audio"
    assert 20.0 <= e.start_s and e.end_s <= 52.0 and e.duration_s >= 0.75 * 30


def test_short_song_is_sent_whole(tmp_path):
    a = load(tmp_path, analysis_json(n_counts=8))  # 33 s < 1.2 x 30 s
    assert pick_excerpt(a, tmp_path / "unused.wav", seconds=30) is None


def test_excerpt_zero_means_whole_song(tmp_path):
    a = load(tmp_path, analysis_json())
    assert pick_excerpt(a, tmp_path / "unused.wav", seconds=0) is None


def test_excerpt_never_starts_in_the_pickup(tmp_path):
    energies = [0.9] + [0.2] * 15
    a = load(tmp_path, analysis_json(energies=energies, pickup_s=1.5))
    e = pick_excerpt(a, tmp_path / "unused.wav", seconds=30)
    assert e.start_s == 1.5


def test_excerpt_note_tells_the_model_it_is_a_part(tmp_path):
    a = load(tmp_path, analysis_json(energies=[0.5] * 16))
    note = pick_excerpt(a, tmp_path / "unused.wav", seconds=30).note(a.song.duration_s)
    assert "excerpt" in note and "whole song" in note


# ------------------------------------------------------------ the stage


@needs_ffmpeg
def test_stage_sends_only_the_excerpt_and_says_so(tmp_path):
    run_dir = tmp_path / "runs" / "song"
    run_dir.mkdir(parents=True)
    energies = [0.2] * 16
    energies[4:11] = [0.9] * 7
    (run_dir / "analysis.json").write_text(json.dumps(analysis_json(energies=energies)))
    write_song(run_dir / "input.wav", loud_from=16.0, loud_to=44.0, seconds=65.0)
    fal, logs = FakeFal(), []

    run_character_stage(run_dir, fal, FakeDetector(), CharacterConfig(), design=True, log=logs.append)

    audio_call = next(args for _, args in fal.calls if "audio_url" in args)
    assert "excerpt (16-44 s of 65 s)" in audio_call["prompt"]
    mp3 = base64.b64decode(audio_call["audio_url"].split(",", 1)[1])
    (tmp_path / "sent.mp3").write_bytes(mp3)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                            "default=nw=1:nk=1", str(tmp_path / "sent.mp3")], capture_output=True, text=True)
    assert float(probe.stdout) == pytest.approx(28.0, abs=0.2)  # only the excerpt went out
    assert any("Listening to a 28 s excerpt" in line for line in logs)


def test_default_config_makes_one_image_per_round_and_stops_at_the_first_pass(tmp_path):
    run_dir = tmp_path / "runs" / "test-song"
    run_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "analysis_stage1.json", run_dir / "analysis.json")
    (run_dir / "input.wav").write_bytes(b"unused")
    fal = FakeFal(busy_images={0})  # first image fails the background check, second passes

    result = run_character_stage(run_dir, fal, FakeDetector(), CharacterConfig(), design=True, log=lambda _: None,
                                 audio_uri="data:audio/mpeg;base64,AAA")

    image_calls = [args for endpoint, args in fal.calls if "num_images" in args]
    assert [c["num_images"] for c in image_calls] == [1, 1]
    assert all(endpoint == "fal-ai/flux/schnell" for endpoint, args in fal.calls if "num_images" in args)
    assert result.image.checks.passed
    assert result.image.seed == 42  # a single-image batch has a reproducible seed


def test_optional_image_settings_are_sent_only_when_set(tmp_path):
    run_dir = tmp_path / "runs" / "test-song"
    run_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "analysis_stage1.json", run_dir / "analysis.json")
    (run_dir / "input.wav").write_bytes(b"unused")

    for steps, accel in ((None, None), (6, "regular")):
        config = CharacterConfig()
        config.image.num_inference_steps, config.image.acceleration = steps, accel
        fal = FakeFal()
        run_character_stage(run_dir, fal, FakeDetector(), config, design=True, log=lambda _: None, reroll=True,
                            audio_uri="data:audio/mpeg;base64,AAA")
        args = next(a for _, a in fal.calls if "num_images" in a)
        assert args.get("num_inference_steps") == steps and args.get("acceleration") == accel


def test_each_step_logs_its_time(tmp_path):
    run_dir = tmp_path / "runs" / "test-song"
    run_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "analysis_stage1.json", run_dir / "analysis.json")
    (run_dir / "input.wav").write_bytes(b"unused")
    logs = []
    run_character_stage(run_dir, FakeFal(), FakeDetector(), CharacterConfig(), design=True, log=logs.append,
                        audio_uri="data:audio/mpeg;base64,AAA")
    assert any(line.startswith("Heard:") and line.endswith(" s)") for line in logs)
    assert any("passed the checks (" in line for line in logs)
    assert any("(total " in line for line in logs)
