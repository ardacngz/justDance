"""Where every stage keeps its files: the runs/ folder.

    runs/<song-id>/                     one folder per uploaded song
    runs/<song-id>/renders/<render-id>/ one folder per trim of that song

Layout and file list: docs/STORAGE.md. This module only uses the standard
library, so every stage can import it.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

RUNS_ROOT = Path("runs")
SOURCE_NAME = "source.mp3"
HASH_CHARS = 8


def slugify(name: str) -> str:
    """'My Song (Remix).mp3' -> 'my-song-remix'. Same rule as analysis.audio.slugify."""
    stem = Path(name).stem
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return slug or "song"


def file_hash(path: Path) -> str:
    """The first HASH_CHARS hex characters of the file's sha256."""
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:HASH_CHARS]


def song_id(song: Path) -> str:
    """'songs/TRALALA.mp3' -> 'tralala-3f9a2c1d': slug + start of the file's sha256.

    The same file always gets the same id, so its analysis, coach and clips are
    reused. A file that already sits in its own song folder
    (runs/tralala-3f9a2c1d/source.mp3) keeps that folder's id.
    """
    song = Path(song)
    digest = file_hash(song)
    parent = song.parent.name
    if parent.endswith(f"-{digest}"):
        return parent
    return f"{slugify(song.name)}-{digest}"


def song_dir(song: Path, runs_root: Path = RUNS_ROOT) -> Path:
    """The folder for this song: runs/<song-id>/."""
    return Path(runs_root) / song_id(song)


def render_id(start_beat: int, end_beat: int) -> str:
    """A trim from beat 84 to beat 212 -> 'b0084-b0212'."""
    if start_beat < 0 or end_beat <= start_beat:
        raise ValueError(f"bad trim: beats {start_beat} to {end_beat}")
    return f"b{start_beat:04d}-b{end_beat:04d}"


def render_dir(song_folder: Path, start_beat: int, end_beat: int) -> Path:
    """The folder for one trim: runs/<song-id>/renders/<render-id>/."""
    return Path(song_folder) / "renders" / render_id(start_beat, end_beat)


RENDER_FILE = "render.json"


def update_stage(render_folder: Path, stage: str, **entry) -> dict:
    """Merge entry into render.json stages.<stage> (the website's progress screen reads it)."""
    import json
    from datetime import datetime, timezone

    path = Path(render_folder) / RENDER_FILE
    render = json.loads(path.read_text(encoding="utf-8"))
    current = render.setdefault("stages", {}).setdefault(stage, {})
    current.update(entry, updated_at=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"))
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(render, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return current
