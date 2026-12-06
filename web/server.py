"""Local website: upload a song, trim it, start a render.

    python -m web                 # http://localhost:8000
    python -m web --port 8080

Standard library only. Everything is stored under runs/ (docs/STORAGE.md):

    runs/<song-id>/source.mp3       the upload
    runs/<song-id>/song.json        name, upload time, analysis status (this server)
    runs/<song-id>/analysis.json    from the analysis stage, started after upload
    runs/<song-id>/renders/<render-id>/render.json   one per trim
    runs/<song-id>/renders/<render-id>/routine.json  then raw_video.mp4, just_dance.mp4: the render's
                                                     stages (justdance.routine, .video, .assembly), run
                                                     one after another when the render is created

API (JSON unless noted):
    GET  /api/songs                               songs, newest first, with their renders
    POST /api/songs?name=<file name>              body = the MP3 bytes -> the song
    GET  /api/songs/<song-id>                     the song + a summary of analysis.json
    POST /api/songs/<song-id>/renders             {"start_beat", "end_beat"} -> render.json
    GET  /api/songs/<song-id>/renders/<render-id> render.json
    GET  /files/<song-id>/<path>                  a file from the song folder (Range supported)
    DELETE /api/songs/<song-id>                    delete the song's whole folder
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from justdance.character.default import default_mode_on, has_coach, use_default_coach
from justdance.runs import RUNS_ROOT, SOURCE_NAME, render_dir, render_id, song_id

STATIC_DIR = Path(__file__).parent / "static"
SONG_FILE = "song.json"
ANALYSIS_FILE = "analysis.json"
RENDER_FILE = "render.json"
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,120}$")
RENDER_STAGES = ("routine", "video", "assembly")
# Written by the coach stage (justdance/character/status.py) while it works.
COACH_STATUS_FILE = "coach_status.json"
# A coach run that has not updated its status for this long is treated as dead.
COACH_STALE_S = 10 * 60
# Longest trim a video is made from, in seconds (the page enforces it too).
MAX_TRIM_S = 15.0


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    tmp.replace(path)


class Store:
    """The runs/ folder, as the website sees it."""

    def __init__(self, root: Path, analyze_cmd: list[str] | None = None, routine_cmd: list[str] | None = None,
                 video_cmd: list[str] | None = None, assembly_cmd: list[str] | None = None,
                 coach_cmd: list[str] | None = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        # The command that analyses a song; the song file's path is appended.
        self.analyze_cmd = analyze_cmd if analyze_cmd is not None else [sys.executable, "-m", "analysis", "analyze"]
        # The commands that run a render's stages, in order; the render folder's path is appended.
        self.stage_cmds = {
            "routine": routine_cmd or [sys.executable, "-m", "justdance.routine"],
            "video": video_cmd or [sys.executable, "-m", "justdance.video"],  # one paid fal call
            "assembly": assembly_cmd or [sys.executable, "-m", "justdance.assembly"],
        }
        self.use_default_coach = default_mode_on()
        # The command that designs a song's coach (coach.mode = "design"); the song folder is appended.
        self.coach_cmd = coach_cmd or [sys.executable, "-m", "justdance.character"]
        self._coaches: dict[str, threading.Event] = {}  # song folders whose coach is being designed, set when done
        self._lock = threading.Lock()
        self._pipelines: set[str] = set()  # render folders whose stages this server is running
        self._retries: set[str] = set()  # ... and that Generate was pressed for meanwhile

    # -- songs ---------------------------------------------------------------

    def song_dir(self, sid: str) -> Path | None:
        if not ID_RE.match(sid):
            return None
        d = self.root / sid
        return d if (d / SOURCE_NAME).exists() else None

    def add_song(self, name: str, data: bytes) -> dict:
        name = Path(name).name or "song.mp3"
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".upload-") as tmp:
            upload = Path(tmp) / name
            upload.write_bytes(data)
            sid = song_id(upload)
            folder = self.root / sid
            with self._lock:
                folder.mkdir(exist_ok=True)
                if not (folder / SOURCE_NAME).exists():
                    shutil.move(str(upload), folder / SOURCE_NAME)
                if not (folder / SONG_FILE).exists():
                    write_json(folder / SONG_FILE, {
                        "song_id": sid,
                        "name": name,
                        "uploaded_at": now(),
                        "analysis": {"status": "waiting", "error": None},
                    })
        self.start_analysis(sid)
        return self.song(sid)

    def start_analysis(self, sid: str) -> None:
        folder = self.root / sid
        if (folder / ANALYSIS_FILE).exists():
            self._set_analysis(sid, "done", None)
            return
        song = read_json(folder / SONG_FILE) or {}
        if song.get("analysis", {}).get("status") == "running":
            return
        self._set_analysis(sid, "running", None)
        threading.Thread(target=self._analyze, args=(sid,), daemon=True).start()

    def _analyze(self, sid: str) -> None:
        folder = self.root / sid
        cmd = [*self.analyze_cmd, str(folder / SOURCE_NAME), "--out", str(folder)]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True)
        except OSError as e:
            self._set_analysis(sid, "failed", str(e))
            return
        (folder / "analysis.log").write_text(result.stdout + result.stderr)
        if result.returncode == 0 and (folder / ANALYSIS_FILE).exists():
            self.ensure_coach(sid)
            self._set_analysis(sid, "done", None)
        else:
            tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
            self._set_analysis(sid, "failed", " / ".join(tail) or f"exit code {result.returncode}")

    def _set_analysis(self, sid: str, status: str, error: str | None) -> None:
        path = self.root / sid / SONG_FILE
        with self._lock:
            song = read_json(path) or {"song_id": sid, "name": SOURCE_NAME, "uploaded_at": now()}
            song["analysis"] = {"status": status, "error": error}
            write_json(path, song)

    def song(self, sid: str) -> dict | None:
        folder = self.song_dir(sid)
        if folder is None:
            return None
        song = read_json(folder / SONG_FILE) or {"song_id": sid, "name": SOURCE_NAME, "analysis": {"status": "waiting"}}
        song["source_url"] = f"/files/{sid}/{SOURCE_NAME}"
        song["coach_url"] = f"/files/{sid}/coach.png" if (folder / "coach.png").exists() else None
        song["coach_status"] = read_json(folder / COACH_STATUS_FILE)
        song["analysis_summary"] = summarize_analysis(read_json(folder / ANALYSIS_FILE))
        song["renders"] = self.renders(sid)
        return song

    def songs(self) -> list[dict]:
        folders = [d for d in self.root.iterdir() if d.is_dir() and (d / SOURCE_NAME).exists()]
        folders.sort(key=lambda d: (d / SONG_FILE).stat().st_mtime if (d / SONG_FILE).exists() else 0, reverse=True)
        out = []
        for d in folders:
            song = read_json(d / SONG_FILE) or {}
            out.append({
                "song_id": d.name,
                "name": song.get("name", SOURCE_NAME),
                "analysis": song.get("analysis", {}),
                "coach_status": read_json(d / COACH_STATUS_FILE),
                "renders": self.renders(d.name),
            })
        return out

    def ensure_coach(self, sid: str) -> None:
        """Make sure the song gets a coach.

        coach.mode = "design" (config/character.toml): design one for this song in the background
        (python -m justdance.character), replacing a default coach. "default": copy assets/coach/.
        """
        folder = self.root / sid
        if not self.use_default_coach:
            self.start_coach(folder)
        elif not has_coach(folder):
            self._copy_default_coach(folder)

    @staticmethod
    def _copy_default_coach(folder: Path, note: str | None = None) -> None:
        try:
            use_default_coach(folder)
        except OSError as e:
            sys.stderr.write(f"could not copy the default coach into {folder}: {e}\n")
            return
        if note:
            status = read_json(folder / COACH_STATUS_FILE) or {}
            write_json(folder / COACH_STATUS_FILE, {**status, "message": note})

    def start_coach(self, folder: Path) -> None:
        status = read_json(folder / COACH_STATUS_FILE) or {}
        if has_coach(folder) and not status.get("default"):
            return  # already designed for this song
        if coach_is_running(status) and str(folder) not in self._coaches:
            return  # another process is designing it
        with self._lock:
            if str(folder) in self._coaches:
                return
            self._coaches[str(folder)] = threading.Event()
        threading.Thread(target=self._design_coach, args=(folder, has_coach(folder)), daemon=True).start()

    def _design_coach(self, folder: Path, replace_default: bool) -> None:
        try:
            cmd = [*self.coach_cmd, str(folder), *(["--reroll"] if replace_default else [])]
            try:
                result = subprocess.run(cmd, capture_output=True, text=True)
                (folder / "coach.log").write_text(result.stdout + result.stderr)
                ok, error = result.returncode == 0, (result.stderr or result.stdout).strip().splitlines()[-1:]
            except OSError as e:
                ok, error = False, [str(e)]
            if not ok or not has_coach(folder):
                # Keep renders going: fall back to the default coach and say why on the page.
                reason = " / ".join(error) or "the coach stage stopped"
                self._copy_default_coach(folder, f"Design failed ({reason}); using the default coach")
        finally:
            with self._lock:
                self._coaches.pop(str(folder)).set()

    def wait_for_coach(self, folder: Path) -> None:
        """Block until the song's coach design (if any) has finished; renders call this before the video."""
        with self._lock:
            event = self._coaches.get(str(folder))
        if event is not None:
            event.wait()
        if not has_coach(folder):
            self._copy_default_coach(folder, "No coach was designed; using the default coach")

    def delete_song(self, sid: str) -> None:
        """Delete runs/<song-id>/: the upload, its analysis, coach, clips and every render.

        Refused while the song's analysis or one of its videos is still being made,
        so nothing writes into a folder that is gone.
        """
        folder = self.song_dir(sid)
        if folder is None:
            raise LookupError("no such song")
        if folder.is_symlink() or folder.resolve().parent != self.root.resolve():
            raise LookupError("no such song")
        with self._lock:
            song = read_json(folder / SONG_FILE) or {}
            if song.get("analysis", {}).get("status") == "running":
                raise RuntimeError("the beat analysis is still running; delete the song when it is done")
            if coach_is_running(read_json(folder / COACH_STATUS_FILE)):
                raise RuntimeError("the coach is still being designed; delete the song when it is done")
            for render in self.renders(sid):
                if any((stage or {}).get("status") == "running" for stage in render.get("stages", {}).values()):
                    raise RuntimeError("a video of this song is still being made; delete the song when it is done")
            shutil.rmtree(folder)

    # -- renders -------------------------------------------------------------

    def renders(self, sid: str) -> list[dict]:
        base = self.root / sid / "renders"
        if not base.is_dir():
            return []
        items = [read_json(p / RENDER_FILE) for p in base.iterdir() if (p / RENDER_FILE).exists()]
        items = [r for r in items if r]
        items.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return [with_video_url(r, sid) for r in items]

    def add_render(self, sid: str, start_beat: int, end_beat: int) -> dict:
        folder = self.song_dir(sid)
        if folder is None:
            raise LookupError("no such song")
        analysis = read_json(folder / ANALYSIS_FILE)
        if not analysis:
            raise ValueError("the beat analysis is not ready yet")
        beats = [b["time"] for b in analysis["beats"]]
        if not (0 <= start_beat < end_beat <= len(beats)):
            raise ValueError(f"beats must be between 0 and {len(beats)}")
        end_time = beats[end_beat] if end_beat < len(beats) else analysis["tempo"]["grid_end_time"]
        if end_time - beats[start_beat] > MAX_TRIM_S + 0.05:
            raise ValueError(f"the trim is {end_time - beats[start_beat]:.1f} s; the maximum is {MAX_TRIM_S:.0f} s")
        self.ensure_coach(sid)
        rdir = render_dir(folder, start_beat, end_beat)
        rdir.mkdir(parents=True, exist_ok=True)
        path = rdir / RENDER_FILE
        render = read_json(path)
        if render is None:
            render = {
                "song_id": sid,
                "render_id": render_id(start_beat, end_beat),
                "trim": {"start_beat": start_beat, "end_beat": end_beat,
                         "start_s": round(beats[start_beat], 3), "end_s": round(end_time, 3)},
                "created_at": now(),
                "stages": {s: {"status": "waiting"} for s in RENDER_STAGES},
                "error": None,
            }
            write_json(path, render)
        self.retry_pipeline(rdir)  # Generate on a trim whose stage failed tries it again
        return with_video_url(read_json(path) or render, sid)

    def start_pipeline(self, rdir: Path) -> None:
        """Run the render's stages that are not done yet (routine, video, assembly) in the background.

        Stops at a failed stage; pressing Generate again retries it (retry_pipeline).
        A stage left "running" by a server that has since stopped is started again."""
        stages = (read_json(rdir / RENDER_FILE) or {}).get("stages", {})
        if any(stages.get(s, {}).get("status") == "failed" for s in RENDER_STAGES):
            return
        if all(stages.get(s, {}).get("status") == "done" for s in RENDER_STAGES):
            return
        with self._lock:
            if str(rdir) in self._pipelines:
                return
            self._pipelines.add(str(rdir))
        threading.Thread(target=self._pipeline, args=(rdir,), daemon=True).start()

    def retry_pipeline(self, rdir: Path) -> None:
        path = rdir / RENDER_FILE
        with self._lock:
            if str(rdir) in self._pipelines:
                self._retries.add(str(rdir))  # a stage may be failing right now: retry when the run ends
                return
            render = read_json(path)
            if render:
                for stage in RENDER_STAGES:
                    if render.get("stages", {}).get(stage, {}).get("status") == "failed":
                        render["stages"][stage] = {"status": "waiting"}
                write_json(path, render)
        self.start_pipeline(rdir)

    def _pipeline(self, rdir: Path) -> None:
        try:
            for stage in RENDER_STAGES:
                status = ((read_json(rdir / RENDER_FILE) or {}).get("stages", {}).get(stage) or {}).get("status")
                if status == "done":
                    continue
                if stage == "video":
                    self.wait_for_coach(rdir.parents[1])
                if not self._run_stage(rdir, stage):
                    return
        finally:
            with self._lock:
                self._pipelines.discard(str(rdir))
                retry = str(rdir) in self._retries
                self._retries.discard(str(rdir))
            if retry:
                self.retry_pipeline(rdir)

    def _run_stage(self, rdir: Path, stage: str) -> bool:
        """Run one stage's command. The stage marks itself in render.json; this covers a crash."""
        try:
            result = subprocess.run([*self.stage_cmds[stage], str(rdir)], capture_output=True, text=True)
            (rdir / f"{stage}.log").write_text(result.stdout + result.stderr)
            ok, error = result.returncode == 0, None
            if not ok:
                tail = (result.stderr or result.stdout).strip().splitlines()[-1:]
                error = " / ".join(tail) or f"exit code {result.returncode}"
        except OSError as e:
            ok, error = False, str(e)
        path = rdir / RENDER_FILE
        with self._lock:
            render = read_json(path)
            entry = (render or {}).get("stages", {}).get(stage, {})
            if render and (not ok or entry.get("status") != "done"):
                entry.update(status="failed", error=entry.get("error") or error or f"the {stage} stage stopped",
                             finished_at=now())
                render["stages"][stage] = entry
                write_json(path, render)
                return False
        return ok

    def render(self, sid: str, rid: str) -> dict | None:
        if self.song_dir(sid) is None or not re.match(r"^b\d{4,}-b\d{4,}$", rid):
            return None
        rdir = self.root / sid / "renders" / rid
        render = read_json(rdir / RENDER_FILE)
        if render:
            self.start_pipeline(rdir)  # renders left waiting by an older or stopped server
            render = read_json(rdir / RENDER_FILE) or render
        return with_video_url(render, sid) if render else None

    # -- files ---------------------------------------------------------------

    def file(self, sid: str, rel: str) -> Path | None:
        folder = self.song_dir(sid)
        if folder is None:
            return None
        path = (folder / rel).resolve()
        if folder.resolve() not in path.parents or not path.is_file():
            return None
        return path


def coach_is_running(status: dict | None) -> bool:
    if not status or status.get("status") != "running":
        return False
    try:
        updated = datetime.fromisoformat(status["updated_at"])
    except (KeyError, TypeError, ValueError):
        return False
    return (datetime.now(timezone.utc) - updated).total_seconds() < COACH_STALE_S


def with_video_url(render: dict, sid: str) -> dict:
    render = dict(render)
    rid = render.get("render_id", "")
    render["video_url"] = f"/files/{sid}/renders/{rid}/just_dance.mp4"
    return render


def summarize_analysis(analysis: dict | None) -> dict | None:
    """The parts of analysis.json the page needs: tempo, beat times, 8-count spans."""
    if not analysis:
        return None
    try:
        return {
            "bpm": analysis["tempo"]["bpm"],
            "grid_end_time": analysis["tempo"]["grid_end_time"],
            "duration_s": analysis["song"]["duration_s"],
            "beats": [b["time"] for b in analysis["beats"]],
            "counts8": [
                {"start_beat": c["start_beat"], "end_beat": c["end_beat"],
                 "start_time": c["start_time"], "end_time": c["end_time"], "is_pickup": c.get("is_pickup", False)}
                for c in analysis["counts8"]
            ],
        }
    except (KeyError, TypeError):
        return None


class Handler(BaseHTTPRequestHandler):
    store: Store  # set by make_server
    server_version = "justDance"

    def log_message(self, fmt: str, *args) -> None:  # quieter console
        if not self.path.startswith("/api/songs/") or "renders/" not in self.path:
            sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    # -- helpers -------------------------------------------------------------

    def send_json(self, data, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def error(self, status: int, message: str) -> None:
        self.send_json({"error": message}, status)

    def send_file(self, path: Path) -> None:
        size = path.stat().st_size
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)$", rng or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with path.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 16, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def read_body(self, limit: int) -> bytes | None:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > limit:
            return None
        return self.rfile.read(length)

    # -- routes --------------------------------------------------------------

    def do_GET(self) -> None:
        url = urlparse(self.path)
        parts = [unquote(p) for p in url.path.split("/") if p]
        try:
            if parts == ["api", "songs"]:
                return self.send_json(self.store.songs())
            if len(parts) == 3 and parts[:2] == ["api", "songs"]:
                song = self.store.song(parts[2])
                return self.send_json(song) if song else self.error(404, "no such song")
            if len(parts) == 5 and parts[:2] == ["api", "songs"] and parts[3] == "renders":
                render = self.store.render(parts[2], parts[4])
                return self.send_json(render) if render else self.error(404, "no such render")
            if len(parts) >= 3 and parts[0] == "files":
                path = self.store.file(parts[1], "/".join(parts[2:]))
                return self.send_file(path) if path else self.error(404, "no such file")
            return self.static(url.path)
        except BrokenPipeError:
            pass

    def do_DELETE(self) -> None:
        parts = [unquote(p) for p in urlparse(self.path).path.split("/") if p]
        if len(parts) == 3 and parts[:2] == ["api", "songs"]:
            try:
                self.store.delete_song(parts[2])
            except LookupError:
                return self.error(404, "no such song")
            except RuntimeError as e:
                return self.error(409, str(e))
            except OSError as e:
                return self.error(500, f"could not delete the song: {e}")
            return self.send_json({"deleted": parts[2]})
        return self.error(404, "not found")

    def do_POST(self) -> None:
        url = urlparse(self.path)
        parts = [unquote(p) for p in url.path.split("/") if p]
        if parts == ["api", "songs"]:
            name = parse_qs(url.query).get("name", ["song.mp3"])[0]
            if not name.lower().endswith(".mp3"):
                return self.error(400, "only MP3 files are accepted")
            data = self.read_body(MAX_UPLOAD_BYTES)
            if data is None:
                return self.error(400, f"send the MP3 as the request body (up to {MAX_UPLOAD_BYTES // 2**20} MB)")
            return self.send_json(self.store.add_song(name, data), 201)
        if len(parts) == 4 and parts[:2] == ["api", "songs"] and parts[3] == "renders":
            body = self.read_body(10_000)
            try:
                req = json.loads(body or b"")
                render = self.store.add_render(parts[2], int(req["start_beat"]), int(req["end_beat"]))
            except LookupError:
                return self.error(404, "no such song")
            except (ValueError, KeyError, TypeError) as e:
                return self.error(400, str(e) or "send start_beat and end_beat")
            return self.send_json(render, 201)
        return self.error(404, "not found")

    def static(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        if STATIC_DIR.resolve() not in target.parents or not target.is_file():
            return self.error(404, "not found")
        self.send_file(target)


def make_server(host: str, port: int, store: Store) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"store": store})
    return ThreadingHTTPServer((host, port), handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m web", description="justDance local website")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1", help="default 127.0.0.1 (this computer only)")
    parser.add_argument("--runs-root", type=Path, default=RUNS_ROOT, help="where song folders live (default: runs)")
    args = parser.parse_args(argv)

    server = make_server(args.host, args.port, Store(args.runs_root))
    print(f"justDance website on http://{'localhost' if args.host == '127.0.0.1' else args.host}:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
