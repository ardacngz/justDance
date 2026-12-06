"""The local website's server (web/server.py), with a fake analysis step."""

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from web.server import Store, make_server

EXAMPLE_ANALYSIS = Path(__file__).parent.parent / "analysis" / "examples" / "analysis.example.json"
# Stands in for `python -m analysis analyze <song> --out <folder>`: copies the example analysis.json.
FAKE_ANALYZE = [sys.executable, "-c",
                f"import shutil, sys; shutil.copy({str(EXAMPLE_ANALYSIS)!r}, sys.argv[-1] + '/analysis.json')"]



def fake_stage(stage, output):
    """Stands in for `python -m justdance.<stage> <render folder>`: writes its file, marks it done."""
    return [sys.executable, "-c", (
        "import json, sys, pathlib; d = pathlib.Path(sys.argv[-1]); r = json.loads((d / 'render.json').read_text()); "
        f"r['stages'][{stage!r}] = {{'status': 'done', 'message': {stage!r} + ' ok'}}; "
        f"(d / {output!r}).write_text('x'); (d / 'render.json').write_text(json.dumps(r))")]


FAKE_STAGES = dict(routine_cmd=fake_stage("routine", "routine.json"), video_cmd=fake_stage("video", "raw_video.mp4"),
                   assembly_cmd=fake_stage("assembly", "just_dance.mp4"))


@pytest.fixture
def site(tmp_path):
    store = Store(tmp_path / "runs", analyze_cmd=FAKE_ANALYZE, **FAKE_STAGES)
    store.use_default_coach = True  # whatever config/character.toml says: no real coach design in tests
    server = make_server("127.0.0.1", 0, store)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", tmp_path / "runs"
    server.shutdown()
    server.server_close()


def call(url, method="GET", data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, res.read(), dict(res.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def upload(base, name="TRALALA.mp3", data=b"ID3 fake mp3 bytes"):
    status, body, _ = call(f"{base}/api/songs?name={name}", "POST", data)
    return status, json.loads(body)


def wait_for_analysis(base, sid):
    for _ in range(50):
        _, body, _ = call(f"{base}/api/songs/{sid}")
        song = json.loads(body)
        if song["analysis"]["status"] in ("done", "failed"):
            return song
        time.sleep(0.1)
    raise AssertionError("analysis did not finish")


def test_upload_saves_the_song_in_runs_and_analyses_it(site):
    base, runs = site
    status, song = upload(base)
    assert status == 201
    sid = song["song_id"]
    assert sid.startswith("tralala-")
    assert (runs / sid / "source.mp3").read_bytes() == b"ID3 fake mp3 bytes"

    song = wait_for_analysis(base, sid)
    assert song["analysis"]["status"] == "done"
    assert song["analysis_summary"]["bpm"] == pytest.approx(118.124)
    assert len(song["analysis_summary"]["counts8"]) == 6

    _, body, _ = call(f"{base}/api/songs")
    assert [s["song_id"] for s in json.loads(body)] == [sid]


def test_same_file_same_folder(site):
    base, runs = site
    _, a = upload(base)
    _, b = upload(base)
    _, c = upload(base, data=b"other bytes")
    assert a["song_id"] == b["song_id"] != c["song_id"]
    assert len([d for d in runs.iterdir() if not d.name.startswith(".")]) == 2


def test_only_mp3_is_accepted(site):
    base, _ = site
    status, body = upload(base, name="song.wav")
    assert status == 400


def test_render_creates_render_json(site):
    base, runs = site
    _, song = upload(base)
    sid = song["song_id"]
    wait_for_analysis(base, sid)

    body = json.dumps({"start_beat": 1, "end_beat": 17}).encode()
    status, raw, _ = call(f"{base}/api/songs/{sid}/renders", "POST", body, {"Content-Type": "application/json"})
    assert status == 201
    render = json.loads(raw)
    assert render["render_id"] == "b0001-b0017"
    assert render["stages"]["video"]["status"] == "waiting"
    saved = json.loads((runs / sid / "renders" / "b0001-b0017" / "render.json").read_text())
    assert saved["trim"]["start_s"] == pytest.approx(1.012)

    status, raw, _ = call(f"{base}/api/songs/{sid}/renders/b0001-b0017")
    assert status == 200 and json.loads(raw)["render_id"] == "b0001-b0017"

    bad = json.dumps({"start_beat": 10, "end_beat": 5}).encode()
    status, _, _ = call(f"{base}/api/songs/{sid}/renders", "POST", bad)
    assert status == 400


def test_render_longer_than_15_seconds_is_refused(site):
    base, runs = site
    _, song = upload(base)
    sid = song["song_id"]
    wait_for_analysis(base, sid)

    # beats 1..33 of the example analysis span about 16 s
    body = json.dumps({"start_beat": 1, "end_beat": 33}).encode()
    status, raw, _ = call(f"{base}/api/songs/{sid}/renders", "POST", body, {"Content-Type": "application/json"})
    assert status == 400
    assert "maximum is 15 s" in json.loads(raw)["error"]
    assert not (runs / sid / "renders").exists() or not any((runs / sid / "renders").iterdir())


def test_render_waits_for_the_analysis(tmp_path):
    store = Store(tmp_path / "runs", analyze_cmd=[sys.executable, "-c", "import sys; sys.exit(1)"])
    song = store.add_song("song.mp3", b"bytes")
    for _ in range(50):
        if store.song(song["song_id"])["analysis"]["status"] == "failed":
            break
        time.sleep(0.1)
    with pytest.raises(ValueError):
        store.add_render(song["song_id"], 0, 8)


def test_files_are_served_with_ranges_and_stay_inside_the_song_folder(site):
    base, _ = site
    _, song = upload(base, data=b"0123456789")
    sid = song["song_id"]

    status, body, headers = call(f"{base}/files/{sid}/source.mp3", headers={"Range": "bytes=2-5"})
    assert status == 206 and body == b"2345"
    assert headers["Content-Range"] == "bytes 2-5/10"

    status, _, _ = call(f"{base}/files/{sid}/..%2F..%2Fetc%2Fpasswd")
    assert status == 404
    status, _, _ = call(f"{base}/files/..%2Fsecret/source.mp3")
    assert status == 404


def test_the_page_is_served(site):
    base, _ = site
    status, body, headers = call(f"{base}/")
    assert status == 200 and b"Dance Video Generator" in body
    assert call(f"{base}/app.js")[0] == 200
    assert call(f"{base}/../server.py")[0] == 404


def test_delete_song_removes_its_whole_folder(site):
    base, runs = site
    _, song = upload(base)
    sid = song["song_id"]
    wait_for_analysis(base, sid)
    body = json.dumps({"start_beat": 1, "end_beat": 17}).encode()
    call(f"{base}/api/songs/{sid}/renders", "POST", body, {"Content-Type": "application/json"})
    (runs / sid / "coach.png").write_bytes(b"png")
    assert (runs / sid / "renders").is_dir()

    status, raw, _ = call(f"{base}/api/songs/{sid}", "DELETE")
    assert status == 200 and json.loads(raw) == {"deleted": sid}
    assert not (runs / sid).exists()
    _, raw, _ = call(f"{base}/api/songs")
    assert json.loads(raw) == []
    status, _, _ = call(f"{base}/api/songs/{sid}", "DELETE")
    assert status == 404


def test_delete_is_refused_while_the_song_is_busy(tmp_path):
    slow = [sys.executable, "-c", "import time; time.sleep(5)"]
    store = Store(tmp_path / "runs", analyze_cmd=slow)
    song = store.add_song("song.mp3", b"bytes")
    with pytest.raises(RuntimeError, match="analysis is still running"):
        store.delete_song(song["song_id"])
    assert (tmp_path / "runs" / song["song_id"]).exists()


def test_delete_rejects_bad_ids(site):
    base, runs = site
    (runs / "keep-me").mkdir()
    for sid in ("..", "keep-me", "%2e%2e", "a/b"):
        status, _, _ = call(f"{base}/api/songs/{sid}", "DELETE")
        assert status == 404
    assert (runs / "keep-me").exists() and runs.exists()


def test_song_reports_the_coach_status_and_delete_waits_for_it(site):
    from datetime import datetime, timedelta, timezone

    base, runs = site
    _, song = upload(base)
    sid = song["song_id"]
    wait_for_analysis(base, sid)
    status_path = runs / sid / "coach_status.json"

    def write_status(minutes_ago):
        updated = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")
        status_path.write_text(json.dumps({"status": "running", "step": "checking", "progress": 0.5,
                                           "message": "Checking image 2 of 3", "updated_at": updated}))

    write_status(0)
    _, raw, _ = call(f"{base}/api/songs/{sid}")
    assert json.loads(raw)["coach_status"]["message"] == "Checking image 2 of 3"
    _, raw, _ = call(f"{base}/api/songs")
    assert json.loads(raw)[0]["coach_status"]["status"] == "running"

    status, raw, _ = call(f"{base}/api/songs/{sid}", "DELETE")
    assert status == 409 and "coach" in json.loads(raw)["error"]

    write_status(30)  # a run that stopped writing long ago is not blocking
    status, _, _ = call(f"{base}/api/songs/{sid}", "DELETE")
    assert status == 200


def test_songs_get_the_default_coach_after_the_analysis(site):
    base, runs = site
    _, song = upload(base)
    sid = song["song_id"]
    wait_for_analysis(base, sid)
    _, raw, _ = call(f"{base}/api/songs/{sid}")
    song = json.loads(raw)
    assert song["coach_url"] == f"/files/{sid}/coach.png"
    assert song["coach_status"]["message"] == "Using the default coach"
    assert (runs / sid / "character.json").exists()


# Stands in for `python -m justdance.character <song folder> [--reroll]`: writes a designed coach.
FAKE_DESIGN = [sys.executable, "-c", (
    "import json, sys, time, pathlib; d = pathlib.Path(sys.argv[1]); time.sleep(0.3); "
    "(d / 'coach.png').write_bytes(b'designed'); (d / 'character.json').write_text('{}'); "
    "(d / 'coach_status.json').write_text(json.dumps({'status': 'done', 'message': 'Coach ready', 'args': sys.argv[2:]}))")]


def design_store(tmp_path, coach_cmd=FAKE_DESIGN):
    store = Store(tmp_path / "runs", analyze_cmd=FAKE_ANALYZE, coach_cmd=coach_cmd, **FAKE_STAGES)
    store.use_default_coach = False  # coach.mode = "design"
    return store


def wait_until(check, tries=100):
    for _ in range(tries):
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_design_mode_designs_the_coach_after_the_analysis(tmp_path):
    store = design_store(tmp_path)
    sid = store.add_song("song.mp3", b"bytes")["song_id"]
    folder = tmp_path / "runs" / sid
    wait_until(lambda: (folder / "coach.png").exists() and not store._coaches)
    assert (folder / "coach.png").read_bytes() == b"designed"
    assert json.loads((folder / "coach_status.json").read_text())["args"] == []


def test_design_mode_replaces_a_default_coach(tmp_path):
    store = design_store(tmp_path)
    store.use_default_coach = True
    sid = store.add_song("song.mp3", b"bytes")["song_id"]
    folder = tmp_path / "runs" / sid
    wait_until(lambda: store.song(sid)["analysis"]["status"] == "done")
    assert json.loads((folder / "coach_status.json").read_text())["default"]

    store.use_default_coach = False
    store.ensure_coach(sid)
    wait_until(lambda: not store._coaches)
    assert (folder / "coach.png").read_bytes() == b"designed"
    assert json.loads((folder / "coach_status.json").read_text())["args"] == ["--reroll"]


def test_failed_design_falls_back_to_the_default_coach(tmp_path):
    crash = [sys.executable, "-c", "import sys; print('fal is down', file=sys.stderr); sys.exit(1)"]
    store = design_store(tmp_path, coach_cmd=crash)
    sid = store.add_song("song.mp3", b"bytes")["song_id"]
    folder = tmp_path / "runs" / sid
    wait_until(lambda: (folder / "coach.png").exists() and not store._coaches)
    status = json.loads((folder / "coach_status.json").read_text())
    assert status["message"] == "Design failed (fal is down); using the default coach"
    assert (folder / "coach.log").read_text().strip() == "fal is down"


def test_render_waits_for_the_coach_before_the_video(tmp_path):
    slow = [*FAKE_DESIGN[:2], FAKE_DESIGN[2].replace("time.sleep(0.3)", "time.sleep(1.5)")]
    store = design_store(tmp_path, coach_cmd=slow)
    sid = store.add_song("song.mp3", b"bytes")["song_id"]
    wait_until(lambda: store.song(sid)["analysis"]["status"] == "done")
    store.add_render(sid, 1, 17)
    rdir = tmp_path / "runs" / sid / "renders" / "b0001-b0017"
    wait_until(lambda: (rdir / "routine.json").exists())
    time.sleep(0.3)
    assert not (rdir / "raw_video.mp4").exists()  # still designing the coach
    wait_until(lambda: (rdir / "just_dance.mp4").exists(), tries=100)
    assert (tmp_path / "runs" / sid / "coach.png").read_bytes() == b"designed"


def wait_for_render(base, sid, rid):
    for _ in range(200):
        render = json.loads(call(f"{base}/api/songs/{sid}/renders/{rid}")[1])
        statuses = [render["stages"][s]["status"] for s in ("routine", "video", "assembly")]
        if "failed" in statuses or statuses == ["done"] * 3:
            return render
        time.sleep(0.05)
    raise AssertionError("the render never finished")


def test_render_runs_routine_video_and_assembly(site):
    base, runs = site
    _, song = upload(base)
    sid = song["song_id"]
    wait_for_analysis(base, sid)
    body = json.dumps({"start_beat": 1, "end_beat": 17}).encode()
    call(f"{base}/api/songs/{sid}/renders", "POST", body, {"Content-Type": "application/json"})

    render = wait_for_render(base, sid, "b0001-b0017")
    assert [render["stages"][s]["status"] for s in ("routine", "video", "assembly")] == ["done"] * 3
    folder = runs / sid / "renders" / "b0001-b0017"
    for name in ("routine.json", "raw_video.mp4", "just_dance.mp4", "routine.log", "video.log", "assembly.log"):
        assert (folder / name).exists(), name
    status, raw, _ = call(f"{base}{render['video_url']}")
    assert status == 200 and raw == b"x"


def test_a_failed_stage_stops_the_render_and_generate_retries_it(tmp_path):
    crash = [sys.executable, "-c", "import sys; print('fal is down', file=sys.stderr); sys.exit(1)"]
    store = Store(tmp_path / "runs", analyze_cmd=FAKE_ANALYZE, **{**FAKE_STAGES, "video_cmd": crash})
    store.use_default_coach = True
    server = make_server("127.0.0.1", 0, store)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        _, song = upload(base)
        sid = song["song_id"]
        wait_for_analysis(base, sid)
        body = json.dumps({"start_beat": 1, "end_beat": 17}).encode()
        call(f"{base}/api/songs/{sid}/renders", "POST", body, {"Content-Type": "application/json"})
        render = wait_for_render(base, sid, "b0001-b0017")
        assert render["stages"]["routine"]["status"] == "done"
        assert render["stages"]["video"] == {**render["stages"]["video"], "status": "failed", "error": "fal is down"}
        assert render["stages"]["assembly"]["status"] == "waiting"

        store.stage_cmds["video"] = FAKE_STAGES["video_cmd"]
        call(f"{base}/api/songs/{sid}/renders", "POST", body, {"Content-Type": "application/json"})
        # the retry may wait for the failed run to wind down, so poll until everything is done
        done = lambda: [json.loads(call(f"{base}/api/songs/{sid}/renders/b0001-b0017")[1])["stages"][s]["status"]
                        for s in ("routine", "video", "assembly")] == ["done"] * 3
        for _ in range(200):
            if done():
                break
            time.sleep(0.05)
        assert done()
    finally:
        server.shutdown()
        server.server_close()
