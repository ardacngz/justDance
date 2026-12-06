import hashlib

import pytest

from justdance.runs import render_dir, render_id, slugify, song_dir, song_id


def test_song_id_is_slug_plus_hash(tmp_path):
    song = tmp_path / "TRALALA (Radio Edit).mp3"
    song.write_bytes(b"some audio bytes")
    digest = hashlib.sha256(b"some audio bytes").hexdigest()[:8]
    assert song_id(song) == f"tralala-radio-edit-{digest}"
    assert song_dir(song, tmp_path / "runs") == tmp_path / "runs" / f"tralala-radio-edit-{digest}"


def test_same_file_same_id_different_file_different_id(tmp_path):
    a = tmp_path / "a" / "song.mp3"
    b = tmp_path / "b" / "song.mp3"
    c = tmp_path / "c" / "song.mp3"
    for path, data in ((a, b"x"), (b, b"x"), (c, b"y")):
        path.parent.mkdir()
        path.write_bytes(data)
    assert song_id(a) == song_id(b)
    assert song_id(a) != song_id(c)


def test_source_inside_its_song_folder_keeps_the_folder_id(tmp_path):
    first = tmp_path / "TRALALA.mp3"
    first.write_bytes(b"audio")
    folder = tmp_path / "runs" / song_id(first)
    folder.mkdir(parents=True)
    source = folder / "source.mp3"
    source.write_bytes(b"audio")
    assert song_id(source) == folder.name


def test_render_id_and_dir(tmp_path):
    assert render_id(84, 212) == "b0084-b0212"
    assert render_dir(tmp_path / "song-1", 84, 212) == tmp_path / "song-1" / "renders" / "b0084-b0212"
    with pytest.raises(ValueError):
        render_id(10, 10)


def test_slugify_matches_the_analysis_stage():
    audio = pytest.importorskip("analysis.audio")  # needs soundfile
    for name in ("My Song (Remix).mp3", "TRALALA.mp3", "???.wav", "a_b-c.flac"):
        assert slugify(name) == audio.slugify(name)
