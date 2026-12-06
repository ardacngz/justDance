"""Tests for Extra 5 (stems.py, instruments.py, drum breaks). No test reaches fal:
fal paths use FakeFal, and conftest makes the real client refuse to start."""

from __future__ import annotations

import json
import shutil

import numpy as np
import pytest
import soundfile as sf

from analysis import stems as S
from analysis.energy import compute_energy
from analysis.grid import build_grid
from analysis.instruments import ABSENT_DB, stem_levels
from analysis.pauses import run as find_all_pauses
from analysis.tests.synth import SR, make_song

SHIFT = 1102  # 25 ms: a typical MP3 decoder delay


class FakeFal:
    """Stands in for FalHttpClient: returns the synthetic song's stems, shifted late."""

    def __init__(self, song, missing=()):
        self.song, self.missing, self.calls = song, missing, []

    def run(self, endpoint, arguments):
        self.calls.append((endpoint, arguments))
        return {name: {"url": f"fake://{name}"} for name in S.STEMS if name not in self.missing}

    def download(self, url, dest):
        name = url.removeprefix("fake://")
        data = self.song.stems.get(name, np.zeros_like(self.song.audio))
        late = np.concatenate([np.zeros((SHIFT, 2)), data])
        sf.write(str(dest), late, SR, subtype="FLOAT")


@pytest.fixture
def run_dir(tmp_path):
    song = make_song(bpm=120, bars=8)
    out = tmp_path / "run"
    out.mkdir()
    song.write(out / "input.wav")
    return song, out


@pytest.fixture(autouse=True)
def no_mp3(monkeypatch):
    """The fake client does not need the real data URI (skips ffmpeg)."""
    monkeypatch.setattr("analysis.fal.audio_data_uri", lambda path, bitrate="320k": "data:audio/mpeg;base64,")


# ------------------------------------------------------------ fal path (faked)


def test_separate_calls_demucs_once_and_writes_aligned_stems(run_dir):
    song, out = run_dir
    fake = FakeFal(song)
    result = S.separate(out, client=fake)

    assert len(fake.calls) == 1
    endpoint, args = fake.calls[0]
    assert endpoint == "fal-ai/demucs"
    assert args["model"] == "htdemucs_6s" and args["output_format"] == "wav"
    assert set(args["stems"]) == set(S.STEMS) and args["audio_url"].startswith("data:")

    drums, _ = sf.read(str(result.paths["drums"]))
    assert drums.shape == song.audio.shape
    np.testing.assert_allclose(drums, song.stems["drums"], atol=1e-4)  # 25 ms shift removed
    assert any("re-aligned" in w for w in result.warnings)
    assert result.cost_usd == pytest.approx(S.estimate_cost(len(song.audio) / SR))


def test_second_run_uses_the_cache_and_does_not_call_fal(run_dir):
    song, out = run_dir
    S.separate(out, client=FakeFal(song))
    again = FakeFal(song)
    result = S.separate(out, client=again)
    assert again.calls == [] and result.cached


def test_cache_is_ignored_when_input_wav_changes(run_dir):
    song, out = run_dir
    S.separate(out, client=FakeFal(song))
    sf.write(str(out / "input.wav"), song.audio * 0.5, SR, subtype="PCM_16")
    assert S.load_cached(out) is None


def test_dry_run_sends_nothing_and_logs_the_estimate(run_dir):
    song, out = run_dir
    fake = FakeFal(song)
    assert S.separate(out, client=fake, dry_run=True) is None
    assert fake.calls == []
    entry = json.loads((out / "costs.jsonl").read_text().splitlines()[-1])
    assert entry["dry_run"] and entry["est_usd"] == pytest.approx(S.estimate_cost(len(song.audio) / SR))


def test_missing_stem_in_the_response_is_an_error(run_dir):
    song, out = run_dir
    with pytest.raises(S.StemsError, match="no 'piano' stem"):
        S.separate(out, client=FakeFal(song, missing=("piano",)))


def test_real_client_is_refused_in_tests(run_dir):
    _, out = run_dir
    with pytest.raises(AssertionError, match="real fal client"):
        S.separate(out)


# ------------------------------------------------------------ local stems


def test_stems_from_a_folder_are_aligned_and_missing_ones_reported(run_dir, tmp_path):
    song, out = run_dir
    folder = song.write_stems(tmp_path / "my_stems")
    result = S.from_dir(folder, out)
    assert set(result.paths) == {"drums", "bass", "piano"}
    assert result.source == "local: my_stems"
    assert any("no vocals, guitar, other" in w for w in result.warnings)


def test_empty_folder_is_an_error(run_dir, tmp_path):
    _, out = run_dir
    (tmp_path / "empty").mkdir()
    with pytest.raises(S.StemsError, match="no stem files"):
        S.from_dir(tmp_path / "empty", out)


@pytest.mark.parametrize("lag", [0, 500, -300])
def test_find_offset_recovers_the_shift(lag):
    rng = np.random.default_rng(0)
    ref = rng.standard_normal(SR * 3)
    other = np.roll(ref, lag)
    assert S.find_offset(ref, other, SR) == lag


# ------------------------------------------------------------ instrument levels


def grid_of(song):
    return build_grid(song.beats, song.downbeats, 0.5)


def test_drums_are_silent_in_a_drumless_intro_and_present_after():
    song = make_song(bpm=120, bars=8, drumless_bars=2)
    g = grid_of(song)
    times = [b.time for b in g.beats]
    drums = stem_levels(song.stems["drums"].mean(axis=1), SR, times, g.grid_end_time)
    bass = stem_levels(song.stems["bass"].mean(axis=1), SR, times, g.grid_end_time)
    assert np.all(drums[:8] == 0) and np.all(drums[8:] > 0.5)
    assert np.all(bass > 0.5)
    assert drums.min() >= 0 and drums.max() <= 1


def test_a_stem_that_is_only_bleed_counts_as_absent():
    song = make_song(bpm=120, bars=4)
    g = grid_of(song)
    bleed = song.stems["drums"].mean(axis=1) * 10 ** ((ABSENT_DB - 20) / 20)  # far below -45 dBFS
    assert np.all(stem_levels(bleed, SR, [b.time for b in g.beats], g.grid_end_time) == 0)


def test_drum_break_is_found_but_not_inside_a_silence():
    song = make_song(bpm=120, bars=12, drum_break=(4, 6))  # bars 4-5: no drums, bass and chords go on
    g = grid_of(song)
    times = [b.time for b in g.beats]
    e = compute_energy(song.audio.mean(axis=1), SR, times, g.grid_end_time,
                       [(c.start_time, c.end_time) for c in g.counts8])
    drums = stem_levels(song.stems["drums"].mean(axis=1), SR, times, g.grid_end_time)
    pauses = find_all_pauses(e, g, drum_levels=drums)
    breaks = [(p.start_beat, p.end_beat) for p in pauses if p.kind == "drum_break"]
    assert breaks == [(16, 24)]
    assert all(p.kind != "drum_break" or p.level_db > -40 for p in pauses)


def test_short_drum_gap_is_not_a_break():
    song = make_song(bpm=120, bars=12, drum_break=(4, 5))  # one bar = 4 beats < 8
    g = grid_of(song)
    times = [b.time for b in g.beats]
    e = compute_energy(song.audio.mean(axis=1), SR, times, g.grid_end_time,
                       [(c.start_time, c.end_time) for c in g.counts8])
    drums = stem_levels(song.stems["drums"].mean(axis=1), SR, times, g.grid_end_time)
    assert [p for p in find_all_pauses(e, g, drum_levels=drums) if p.kind == "drum_break"] == []


# ------------------------------------------------------------ CLI


@pytest.mark.model
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_cli_with_local_stems_adds_instruments_and_drum_breaks(tmp_path):
    from analysis.__main__ import main
    from analysis.schema import AnalysisFile

    song = make_song(bpm=120, bars=12, drum_break=(4, 6))
    src = song.write(tmp_path / "Song.wav")
    folder = song.write_stems(tmp_path / "stems_src")
    out = tmp_path / "out"
    assert main(["analyze", str(src), "--out", str(out), "--stems-dir", str(folder)]) == 0

    a = AnalysisFile.model_validate_json((out / "analysis.json").read_text())
    assert a.schema_version == "1.3" and a.provenance.stems == "local: stems_src"
    assert set(a.beats[0].instruments) == {"drums", "bass", "piano"}
    assert any(p.kind == "drum_break" for p in a.pauses)


@pytest.mark.model
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_cli_stems_dry_run_sends_nothing(tmp_path, capsys):
    from analysis.__main__ import main
    from analysis.schema import AnalysisFile

    src = make_song(bpm=120, bars=8).write(tmp_path / "Song.wav")
    out = tmp_path / "out"
    assert main(["analyze", str(src), "--out", str(out), "--stems", "--dry-run"]) == 0  # real client would raise
    assert "nothing sent" in capsys.readouterr().out
    a = AnalysisFile.model_validate_json((out / "analysis.json").read_text())
    assert a.beats[0].instruments is None and a.provenance.stems is None
    assert json.loads((out / "costs.jsonl").read_text().splitlines()[-1])["dry_run"]
