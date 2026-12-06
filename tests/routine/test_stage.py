"""The routine stage (justdance/routine/stage.py) on a synthetic song; no network."""

import json
import shutil
import wave
from pathlib import Path

import pytest

from justdance.choreography.loader import load_analysis
from justdance.routine.stage import run_routine_stage

EXAMPLE = Path(__file__).resolve().parents[2] / "analysis" / "examples" / "analysis.example.json"


@pytest.fixture
def render(tmp_path):
    """A song folder with input.wav + analysis.json, and a render of beats 1..17 (two 8-counts)."""
    song = tmp_path / "runs" / "example-00000000"
    rdir = song / "renders" / "b0001-b0017"
    rdir.mkdir(parents=True)
    shutil.copy(EXAMPLE, song / "analysis.json")
    with wave.open(str(song / "input.wav"), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(bytes(4 * 44100 * 19))
    (rdir / "render.json").write_text(json.dumps({
        "song_id": song.name, "render_id": rdir.name,
        "trim": {"start_beat": 1, "end_beat": 17, "start_s": 1.012, "end_s": 9.147},
        "stages": {s: {"status": "waiting"} for s in ("routine", "video", "assembly")}, "error": None}))
    return song, rdir


def stage(rdir):
    return json.loads((rdir / "render.json").read_text())["stages"]["routine"]


def proposal(routine_or_baseline):
    return {"overall_rationale": "keeps the groove", "library_suggestions": [], "phrases": [
        {"phrase_id": p["phrase_id"], "moves": [
            {"move_id": m["move_id"], "start_beat": m["start_beat"], "end_beat": m["end_beat"], "rationale": "fits"}
            for m in p["moves"]]} for p in routine_or_baseline["phrases"]]}


def test_rule_based_routine_for_the_trim(render):
    song, rdir = render
    routine = run_routine_stage(song, rdir, refine=False, log=lambda _: None)

    assert json.loads((rdir / "routine.json").read_text()) == routine
    assert [len(p["moves"]) for p in routine["phrases"]] == [1, 1]
    first = routine["phrases"][0]["moves"][0]
    assert first["start_beat"] == 0 and first["start_time"] == 0.0  # times start at the trim
    trimmed = load_analysis(rdir / "analysis.json")  # passes the choreography code's own checks
    assert len(trimmed.beats) == 16 and trimmed.song.duration_s == pytest.approx(8.135, abs=1e-3)
    with wave.open(str(rdir / "input.wav")) as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(8.135, abs=1e-3)
    s = stage(rdir)
    assert s["status"] == "done" and s["moves"] == 2 and "rule-based" in s["message"]


def test_gemini_proposal_is_used(render):
    song, rdir = render
    baseline = run_routine_stage(song, rdir, refine=False, log=lambda _: None)
    calls = []

    def refiner(payload, **kwargs):
        calls.append(kwargs)
        return proposal(baseline), {"model": "fake", "usage": {"cost": 0.01}}

    routine = run_routine_stage(song, rdir, log=lambda _: None, refiner=refiner)
    assert calls[0]["mode"] == "llm-audio" and Path(calls[0]["audio_path"]) == rdir / "input.wav"
    assert routine["generation"]["strategy"] == "rule_based+gemini_refinement"
    assert routine["overall_rationale"] == "keeps the groove"
    assert "Gemini" in stage(rdir)["message"]


def test_bad_gemini_reply_keeps_the_rule_based_plan(render):
    song, rdir = render

    def refiner(payload, **kwargs):
        return {"phrases": []}, {}

    routine = run_routine_stage(song, rdir, log=lambda _: None, refiner=refiner)
    assert routine["generation"]["strategy"] == "rule_based"
    assert "kept the rule-based plan" in routine["warnings"][-1]
    assert stage(rdir)["status"] == "done"


def test_failure_is_written_to_render_json(render):
    song, rdir = render
    (song / "input.wav").unlink()
    with pytest.raises(FileNotFoundError):
        run_routine_stage(song, rdir, refine=False, log=lambda _: None)
    s = stage(rdir)
    assert s["status"] == "failed" and "input.wav" in s["error"]
