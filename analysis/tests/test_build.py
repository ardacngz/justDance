"""Tests for step 4 (analysis/build.py, analysis/schema.py)."""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from analysis import beats as B
from analysis.audio import AudioInfo
from analysis.build import build_analysis, json_schema, write_analysis
from analysis.grid import build_grid
from analysis.schema import SCHEMA_VERSION, AnalysisFile
from analysis.tests.synth import make_song

SCHEMA_FILE = Path(__file__).parents[1] / "analysis.schema.json"


def make_inputs(n=35, pickup=3, ibi=0.48, start=0.4237):
    times = start + np.arange(n) * ibi
    beats = B.clean_beats(times, times[pickup::4])
    grid = build_grid(beats.beats, beats.downbeats, beats.median_ibi_s, duration=times[-1] + 2.0)
    audio = AudioInfo(source=Path("songs/My Song.mp3"), path=Path("out/input.wav"), slug="my-song",
                      sha256="ab" * 32, duration_s=float(times[-1] + 2.0), sample_rate=44100,
                      channels=2, frames=int((times[-1] + 2.0) * 44100), source_duration_s=None)
    return audio, beats, grid


@pytest.fixture
def valid() -> dict:
    return build_analysis(*make_inputs()).model_dump(mode="json")


def rejects(data: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        AnalysisFile.model_validate(data)


# ------------------------------------------------------------ building


def test_build_produces_a_valid_file(valid):
    assert valid["schema_version"] == SCHEMA_VERSION
    assert valid["song"]["source"] == "My Song.mp3"  # file name only, no folders
    assert valid["tempo"]["meter"] == 4
    assert valid["tempo"]["bpm"] == pytest.approx(125.0, abs=0.01)
    assert valid["counts8"][0]["is_pickup"] and valid["counts8"][0]["n_beats"] == 3
    assert valid["beats"][3]["is_downbeat"] and valid["beats"][3]["bar"] == 0
    assert valid["provenance"]["beats_algorithm_version"] == B.ALGORITHM_VERSION


def test_times_are_rounded_to_milliseconds(valid):
    times = [b["time"] for b in valid["beats"]]
    times += [s[k] for s in valid["bars"] + valid["counts8"] for k in ("start_time", "end_time")]
    times += [valid["tempo"]["grid_start_time"], valid["tempo"]["grid_end_time"]]
    assert all(round(t, 3) == t for t in times)


def test_written_file_round_trips(tmp_path):
    analysis = build_analysis(*make_inputs())
    path = write_analysis(analysis, tmp_path / "analysis.json")
    assert AnalysisFile.model_validate_json(path.read_text()) == analysis
    assert sorted(p.name for p in tmp_path.iterdir()) == ["analysis.json"]


def test_warnings_from_all_steps_are_collected():
    audio, beats, grid = make_inputs(n=34, pickup=0)  # ends 2 beats into a bar
    audio = AudioInfo(**{**audio.__dict__, "warnings": ("duration differs",)})
    warnings = build_analysis(audio, beats, grid).warnings
    assert "duration differs" in warnings
    assert any("into its last bar" in w for w in warnings)


# ------------------------------------------------------------ the checks


def test_non_increasing_beats_are_rejected(valid):
    valid["beats"][5]["time"] = valid["beats"][4]["time"]
    rejects(valid, "strictly increase")


def test_gap_between_counts_is_rejected(valid):
    valid["counts8"][2]["start_beat"] += 1
    valid["counts8"][2]["n_beats"] -= 1
    rejects(valid, "gap or overlap")


def test_span_time_must_match_its_beat(valid):
    valid["bars"][2]["start_time"] += 0.01
    rejects(valid, r"bars\[2\].start_time")


def test_beat_must_sit_in_its_count(valid):
    valid["beats"][10]["count8"] = 0
    rejects(valid, "not inside counts8")


def test_grid_end_after_song_end_is_rejected(valid):
    valid["song"]["duration_s"] = valid["tempo"]["grid_end_time"] - 1
    rejects(valid, "after the end of the song")


def test_bpm_must_match_median_gap(valid):
    valid["tempo"]["bpm"] += 1
    rejects(valid, "60 / median_ibi_s")


def test_missing_field_is_rejected(valid):
    del valid["beats"][0]["count_in_8"]
    rejects(valid, "count_in_8")


def test_count_in_8_out_of_range_is_rejected(valid):
    valid["beats"][0]["count_in_8"] = 9
    rejects(valid, "count_in_8")


def test_incompatible_major_version_is_rejected(valid):
    valid["schema_version"] = "2.0"
    rejects(valid, "not compatible")


def test_newer_minor_version_with_extra_fields_still_loads(valid):
    newer = copy.deepcopy(valid)
    newer["schema_version"] = "1.3"
    newer["sections"] = [{"label": "chorus", "start_beat": 0, "end_beat": 8}]
    newer["beats"][0]["future_field"] = 0.7
    AnalysisFile.model_validate(newer)


def test_example_file_for_team_2_is_valid():
    example = Path(__file__).parents[1] / "examples" / "analysis.example.json"
    AnalysisFile.model_validate_json(example.read_text())


# ------------------------------------------------------------ loudness (1.1)


@pytest.fixture
def with_energy() -> dict:
    from analysis.energy import compute_energy

    audio, beats, grid = make_inputs()
    n = int(audio.duration_s * 44100)
    y = 0.3 * np.sin(np.arange(n) * 0.05) * np.linspace(0.1, 1, n)  # gets louder
    energy = compute_energy(y, 44100, [b.time for b in grid.beats], grid.grid_end_time,
                            [(c.start_time, c.end_time) for c in grid.counts8])
    return build_analysis(audio, beats, grid, energy=energy).model_dump(mode="json")


def test_energy_is_written_on_every_beat_and_count(with_energy):
    assert with_energy["schema_version"] == "1.3"
    assert all(0 <= b["energy"] <= 1 for b in with_energy["beats"])
    assert all(0 <= c["energy"] <= 1 for c in with_energy["counts8"])
    assert with_energy["counts8"][-1]["energy"] > with_energy["counts8"][1]["energy"]
    curve = with_energy["energy_curve"]
    assert curve["hop_s"] == 0.05 and curve["db_at_1"] > curve["db_at_0"]
    assert abs(len(curve["mix"]) - with_energy["song"]["duration_s"] / 0.05) <= 1.5


def test_version_1_0_file_without_energy_still_loads(valid):
    valid["schema_version"] = "1.0"
    a = AnalysisFile.model_validate(valid)
    assert a.energy_curve is None and a.beats[0].energy is None


def test_energy_on_only_some_beats_is_rejected(with_energy):
    with_energy["beats"][3]["energy"] = None
    rejects(with_energy, "all or none")


def test_energy_above_1_is_rejected(with_energy):
    with_energy["counts8"][1]["energy"] = 1.2
    rejects(with_energy, "less than or equal to 1")


def test_energy_curve_must_cover_the_song(with_energy):
    with_energy["energy_curve"]["mix"] = with_energy["energy_curve"]["mix"][:-10]
    rejects(with_energy, "energy_curve.mix has")


# ------------------------------------------------------------ pauses (1.2)


def pause(start, end, beats_list, end_time=None, kind="silence"):
    return {"start_beat": start, "end_beat": end, "n_beats": end - start,
            "start_time": beats_list[start]["time"],
            "end_time": end_time if end_time is not None else beats_list[end]["time"],
            "kind": kind, "level_db": -55.0}


def test_pauses_are_written_and_validated(valid):
    valid["pauses"] = [pause(4, 8, valid["beats"]),
                       pause(30, 35, valid["beats"], end_time=valid["tempo"]["grid_end_time"])]
    a = AnalysisFile.model_validate(valid)
    assert [p.n_beats for p in a.pauses] == [4, 5]


def test_empty_pause_list_means_none_found(valid):
    valid["pauses"] = []
    assert AnalysisFile.model_validate(valid).pauses == []


def test_version_1_1_file_without_pauses_still_loads(with_energy):
    with_energy["schema_version"] = "1.1"
    assert AnalysisFile.model_validate(with_energy).pauses is None


def test_overlapping_pauses_are_rejected(valid):
    valid["pauses"] = [pause(4, 8, valid["beats"]), pause(6, 10, valid["beats"])]
    rejects(valid, "overlaps")


def test_pause_outside_the_grid_is_rejected(valid):
    p = pause(30, 34, valid["beats"])
    p["end_beat"], p["n_beats"] = 40, 10
    valid["pauses"] = [p]
    rejects(valid, "outside the grid")


def test_pause_time_must_match_its_beat(valid):
    p = pause(4, 8, valid["beats"])
    p["start_time"] += 0.05
    valid["pauses"] = [p]
    rejects(valid, r"pauses\[0\].start_time")


def test_unknown_pause_kind_is_rejected(valid):
    valid["pauses"] = [pause(4, 8, valid["beats"], kind="breakdown")]
    rejects(valid, "kind")


def test_json_schema_file_is_up_to_date():
    assert json.loads(SCHEMA_FILE.read_text()) == json_schema(), \
        "run: python -m analysis schema --write"


# ------------------------------------------------------------ end to end


@pytest.mark.model
@pytest.mark.skipif(importlib.util.find_spec("beat_this") is None, reason="beat-this not installed")
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_cli_analyze_writes_a_valid_analysis_json(tmp_path):
    from analysis.__main__ import main

    song = make_song(bpm=120, bars=8, pickup=1)
    src = song.write(tmp_path / "Song.wav")
    out = tmp_path / "out"
    assert main(["analyze", str(src), "--out", str(out)]) == 0

    assert (out / "analysis_debug.png").stat().st_size > 10_000
    analysis = AnalysisFile.model_validate_json((out / "analysis.json").read_text())
    assert analysis.song.slug == "song"
    assert analysis.tempo.bpm == pytest.approx(120, abs=0.5)
    assert analysis.counts8[0].is_pickup and analysis.counts8[0].n_beats == 1
    assert analysis.schema_version == "1.3" and analysis.energy_curve is not None and analysis.pauses is not None
    assert all(b.energy is not None for b in analysis.beats)
    downs = np.array([b.time for b in analysis.beats if b.is_downbeat])
    for d in song.downbeats:
        assert np.min(np.abs(downs - d)) < 0.015

    # A second run reuses beats.json and must give the exact same file.
    first = (out / "analysis.json").read_bytes()
    assert main(["analyze", str(src), "--out", str(out)]) == 0
    assert (out / "analysis.json").read_bytes() == first
