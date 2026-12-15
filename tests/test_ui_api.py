"""Workbench UI backend: API, SSE stream, new runs via the kernel, and growth-readiness
(unknown event types and unit ids pass straight through)."""

import json
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient

from kernel import config
from log.events import EventLog
from tests.test_store_viewer import RID, fake_run
from ui.server import app as ui_app


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    ui_app._indexed_mtimes.clear()
    ui_app._active.clear()
    (tmp_path / "logs").mkdir()
    return tmp_path


@pytest.fixture
def client(env):
    return TestClient(ui_app.create_app())


def sse_events(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            out.append((name, data))
    return out


def test_runs_list_detail_and_filters(client, env):
    fake_run(env / "logs")
    (env / "runs" / RID).mkdir(parents=True)
    (env / "runs" / RID / "diff.patch").write_text("diff --git a/x b/x\n")
    (env / "runs" / RID / "tests.json").write_text(json.dumps({"total": 3, "passed": 3, "cases": []}))
    rows = client.get("/api/runs").json()
    assert len(rows) == 1 and rows[0]["status"] == "ok" and rows[0]["task"] == "demo-01"
    assert {"work_mode", "units", "depth"} <= rows[0].keys() and rows[0]["units"] is None  # plain run: no tree
    assert client.get("/api/runs?status=ok").json() and not client.get("/api/runs?status=timed_out").json()
    assert client.get("/api/runs?task=demo-01").json() and not client.get("/api/runs?task=demo-02").json()
    assert client.get("/api/runs?q=sonnet").json() and not client.get("/api/runs?q=zzz").json()

    d = client.get(f"/api/runs/{RID}").json()
    assert d["closed"] and d["has_diff"] and d["has_tests"]
    assert d["header"]["cli_version"] == "2.1.346"
    by_type = {e["type"]: e for e in d["events"]}
    assert by_type["tool_call"]["meaningful"] and not by_type["run_closed"]["meaningful"]
    assert client.get(f"/api/runs/{RID}/diff").text.startswith("diff --git")
    assert client.get(f"/api/runs/{RID}/tests").json()["passed"] == 3
    raw = client.get(f"/api/runs/{RID}/raw").text.splitlines()
    assert json.loads(raw[0])["type"] == "system"  # engine's own format, only here


def test_run_rows_carry_work_mode_units_and_depth(client, env):
    from tests.test_store_viewer import tree_run
    tree_run(env / "logs")
    row = client.get("/api/runs").json()[0]
    assert (row["work_mode"], row["units"], row["depth"]) == ("unfold", 4, 2)


def test_bad_and_missing_run_ids(client):
    assert client.get("/api/runs/does-not-exist").status_code == 404
    assert client.get("/api/runs/..%5C..%5Csecret").status_code in (400, 404)
    assert client.get("/api/runs/a.b").status_code == 400


def test_sse_replays_a_closed_run_then_ends(client, env):
    path = fake_run(env / "logs")
    n = sum(1 for _ in open(path))
    with client.stream("GET", f"/api/runs/{RID}/stream") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    evs = sse_events(body)
    assert [name for name, _ in evs].count("event") == n and evs[-1][0] == "end"
    with client.stream("GET", f"/api/runs/{RID}/stream?after={n - 3}") as r:
        assert [name for name, _ in sse_events("".join(r.iter_text()))].count("event") == 2


def test_sse_streams_a_live_run(client, env):
    """Events appended by another process (e.g. `vsm run` in a terminal) arrive live."""
    rid = "live-run"
    log = EventLog(env / "logs" / f"{rid}.events.jsonl", rid, "claude")
    log.ours("run_started", "x", header={"task": "demo-01"})

    def writer():
        time.sleep(0.8)
        log.ours("sandbox_created", "y")
        time.sleep(0.5)
        log.ours("run_finished", "ok", status="ok")
        log.ours("run_closed", "ok")

    threading.Thread(target=writer).start()
    t0 = time.monotonic()
    with client.stream("GET", f"/api/runs/{rid}/stream") as r:
        evs = sse_events("".join(r.iter_text()))
    assert time.monotonic() - t0 >= 1.0  # it really waited for the appends
    assert [d["type"] for name, d in evs if name == "event"] == ["run_started", "sandbox_created", "run_finished", "run_closed"]
    assert evs[-1][0] == "end"


def test_unknown_event_types_and_units_pass_through(client, env):
    path = fake_run(env / "logs")
    log = EventLog(path, RID, "claude")
    ev = log._write("ours", "s3_star_audit", "audit of unit u-1", {"verdict": "pass", "score": 0.9})
    lines = path.read_text().splitlines()
    rec = json.loads(lines[-1])
    rec.update(unit_id="u-1", parent_unit_id="u-root")
    lines[-1] = json.dumps(rec)
    path.write_text("\n".join(lines) + "\n")
    d = client.get(f"/api/runs/{RID}").json()
    last = d["events"][-1]
    assert last["type"] == "s3_star_audit" and last["seq"] == ev.seq
    assert last["unit_id"] == "u-1" and last["parent_unit_id"] == "u-root"
    assert last["meaningful"] and last["data"]["verdict"] == "pass"


def test_tasks_and_meta(client):
    tasks = {t["id"]: t for t in client.get("/api/tasks").json()}
    assert {"demo-01", "demo-02"} <= set(tasks)
    assert "split_equally" in tasks["demo-01"]["prompt"] and tasks["demo-01"]["size"] == "tiny"
    meta = client.get("/api/meta").json()
    assert {e["name"]: e["available"] for e in meta["engines"]} == {"claude": True, "codex": True}


def test_new_run_from_a_fresh_goal_goes_through_the_kernel(client, env, monkeypatch):
    from kernel import unit_runner
    from tests.test_unit import GOAL, Script, ScriptedEngine, goal_work

    watched = env / "watched"
    watched.mkdir()
    monkeypatch.setattr(config, "guard_roots", lambda: [watched])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda p: {"commit": None, "dirty": True})
    gate = threading.Event()

    class SlowEngine(ScriptedEngine):
        def run(self, spec, executor, on_event=None):
            gate.wait(10)
            return super().run(spec, executor, on_event)

    monkeypatch.setattr(unit_runner, "make_engine", lambda name: SlowEngine(Script(work=goal_work), config.LOGS))
    assert client.post("/api/runs", json={"task": "nope"}).status_code == 404
    assert client.post("/api/runs", json={"goal": GOAL, "engine": "gemini"}).status_code == 400
    assert client.post("/api/runs", json={}).status_code == 400  # neither a goal nor a task
    assert client.post("/api/runs", json={"goal": "   "}).status_code == 400
    assert client.post("/api/runs", json={"goal": GOAL, "task": "demo-01"}).status_code == 400
    assert client.post("/api/runs", json={"goal": GOAL, "plant_gap": True}).status_code == 400
    assert "modes" not in client.get("/api/meta").json()
    assert client.post("/api/runs", json={"goal": GOAL, "budget_usd": 0}).status_code == 400
    assert client.post("/api/runs", json={"goal": GOAL, "budget_usd": 500}).status_code == 400

    r = client.post("/api/runs", json={"goal": GOAL, "engine": "claude", "budget_usd": 1.5})
    assert r.status_code == 202
    rid = r.json()["run_id"]
    assert client.post("/api/runs", json={"goal": "another"}).status_code == 409  # one at a time
    gate.set()
    deadline = time.monotonic() + 30
    while ui_app._active and time.monotonic() < deadline:
        time.sleep(0.1)
    d = client.get(f"/api/runs/{rid}").json()
    assert d["closed"] and d["unit"]["status"] == "done"
    row = client.get("/api/runs").json()[0]
    assert row["run_id"] == rid and row["task"] == "goal" and row["title"].startswith("Add expenses/split.py")
    started = [json.loads(l) for l in (config.LOGS / f"{rid}.events.jsonl").read_text(encoding="utf-8").splitlines()
               if '"unit_started"' in l]
    assert started[0]["data"]["budget"]["budget_usd"] == 1.5  # the New run budget is the run's budget
    assert client.post(f"/api/runs/{rid}/continue", json={}).status_code == 409  # a done run can't be continued


def test_spa_fallback_never_shadows_api(client):
    assert client.get("/api/nope").status_code == 404
    page = client.get("/runs/whatever")
    assert page.status_code == 200 and "html" in page.headers["content-type"]


def test_architecture_page_serves_the_doc_with_mermaid(client):
    doc = client.get("/api/architecture").json()
    assert doc["path"] == "docs/architecture.md"
    assert doc["markdown"].count("```mermaid") >= 3
    assert 'click runner href "../kernel/unit_runner.py"' in doc["markdown"]


def test_every_diagram_link_points_at_a_real_file(client):
    import re
    md = client.get("/api/architecture").json()["markdown"]
    targets = (set(re.findall(r'^\s*click \w+ href "\.\./([^"]+)"', md, re.M))
               | set(re.findall(r"^\s*link \w+: .*@ \.\./(\S+)", md, re.M)))
    assert len(targets) > 10
    for t in targets:
        assert client.get("/api/source", params={"path": t}).status_code == 200, t


def test_source_viewer_reads_files_and_folders(client):
    f = client.get("/api/source", params={"path": "kernel/unit_runner.py"}).json()
    assert f["kind"] == "file" and "def run_unit" in f["text"]
    root = client.get("/api/source", params={"path": ""}).json()
    names = {e["name"] for e in root["entries"]}
    assert {"kernel", "adapters", "cli.py"} <= names
    assert not {"var", ".venv", ".git"} & names


@pytest.mark.parametrize("path,code", [
    ("../README.md", 400), ("..\\..\\Windows", 400), ("C:/Windows/win.ini", 400),
    ("var/index.sqlite", 403), (".venv/pyvenv.cfg", 403), (".git/config", 403),
    ("kernel/nope.py", 404),
])
def test_source_viewer_refuses_outside_hidden_and_missing(client, path, code):
    assert client.get("/api/source", params={"path": path}).status_code == code


# --- Stage 1: unit runs through the API ------------------------------------------------------

@pytest.mark.slow  # over 5 s on its own
def test_unit_run_detail_raw_per_call_and_answer(client, env, monkeypatch):
    from kernel import unit_runner
    from tests.test_unit import Script, ScriptedEngine as UnitEngine, draft

    watched = env / "watched"
    watched.mkdir()
    monkeypatch.setattr(config, "guard_roots", lambda: [watched])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda p: {"commit": None, "dirty": True})
    q = [("Captain first, or strictly sorted?", "The captain must always be listed first")]
    eng = UnitEngine(Script(charters=[draft(questions=q), draft()]), config.LOGS)
    monkeypatch.setattr(unit_runner, "make_engine", lambda name: eng)

    def wait():
        deadline = time.monotonic() + 60
        while ui_app._active and time.monotonic() < deadline:
            time.sleep(0.1)

    rid = client.post("/api/runs", json={"task": "demo-01"}).json()["run_id"]
    wait()
    d = client.get(f"/api/runs/{rid}").json()
    assert d["unit"]["status"] == "needs_human" and d["unit"]["questions"][0]["question"].startswith("Captain")
    assert client.post(f"/api/runs/{rid}/answer", json={"answer": "  "}).status_code == 400
    assert client.post(f"/api/runs/{rid}/answer", json={"answer": "Captain first."}).status_code == 202
    wait()
    d = client.get(f"/api/runs/{rid}").json()
    assert d["unit"]["status"] == "done" and [c["purpose"] for c in d["unit"]["calls"]] == [
        "charter", "charter", "choose", "work", "review"]
    assert client.post(f"/api/runs/{rid}/answer", json={"answer": "again"}).status_code == 409
    call = d["unit"]["calls"][3]["call_id"]
    raw = client.get(f"/api/runs/{rid}/raw", params={"call_id": call}).text
    assert raw.startswith("{") and call in raw
    assert client.get(f"/api/runs/{rid}/raw", params={"call_id": "nope"}).status_code == 404
    assert client.get(f"/api/runs/{rid}/raw").text.count("# call ") == 5
    assert client.get(f"/api/runs/{rid}/report").json()["status"] == "done"
    row = client.get("/api/runs").json()[0]
    assert row["mode"] == "unit" and row["status"] == "done" and row["calls"] == 5


def test_stream_continues_past_a_paused_units_first_run_closed(client, env):
    log = EventLog(env / "logs" / "r1.events.jsonl", "r1", "claude")
    for t in ("run_started", "needs_human", "run_closed", "run_resumed", "unit_finished", "run_closed"):
        log.ours(t, t)
    names = [d["type"] for n, d in sse_events(client.get("/api/runs/r1/stream").text) if n == "event"]
    assert names == ["run_started", "needs_human", "run_closed", "run_resumed", "unit_finished", "run_closed"]


def test_deliverable_is_listed_served_sandboxed_and_zipped(client, env):
    final = env / "runs" / "r1" / "final"
    (final / "tests").mkdir(parents=True)
    (final / "index.html").write_text("<script src='game.js'></script>")
    (final / "game.js").write_text("var x = 1;")
    (final / "tests" / "test_game.py").write_text("def test_x(): pass")
    (env / "secret.txt").write_text("outside")
    d = client.get("/api/runs/r1/deliverable").json()
    assert d["kind"] == "web" and d["entry"] == "index.html" and d["url"] == "/deliverable/r1/index.html"
    assert {f["path"]: f["test"] for f in d["files"]} == {"game.js": False, "index.html": False,
                                                         "tests/test_game.py": True}
    page = client.get(d["url"])
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert page.headers["content-security-policy"].startswith("sandbox allow-scripts")
    assert "allow-same-origin" not in page.headers["content-security-policy"]
    assert client.get("/deliverable/r1/tests/test_game.py").headers["content-type"].startswith("text/plain")
    for bad in ("/deliverable/r1/../secret.txt", "/deliverable/r1/..%2Fsecret.txt", "/deliverable/r1/..%2F..%2Fsecret.txt"):
        assert "outside" not in client.get(bad).text, bad
    import io, zipfile
    z = zipfile.ZipFile(io.BytesIO(client.get(d["zip_url"]).content))
    assert sorted(z.namelist()) == ["game.js", "index.html", "tests/test_game.py"]
    assert client.get("/api/runs/nope/deliverable").json()["available"] is False


def test_cross_origin_writes_are_refused(client):
    # a sandboxed deliverable page has Origin "null"; it must never start a run
    r = client.post("/api/runs", json={"goal": "x"}, headers={"Origin": "null"})
    assert r.status_code == 403
    r = client.post("/api/runs", json={}, headers={"Origin": "http://testserver"})
    assert r.status_code == 400  # same origin gets through to normal validation


def test_cancel_reaches_a_live_tree_in_this_process_only(client, env):
    from types import SimpleNamespace

    from kernel.tree import CancelScope, RunTree, live_tree
    from log.events import read_events

    fake_run(env / "logs")
    path = env / "logs" / f"{RID}.events.jsonl"
    assert client.post("/api/runs/bbbbbbbb-0000-0000-0000-000000000000/cancel").status_code == 404
    # a finished run (or one started from the terminal) has no tree here
    assert client.post(f"/api/runs/{RID}/cancel").status_code == 409

    # a fake root: no sandbox, so nothing is killed and no process is ever started
    root = SimpleNamespace(unit_id=f"u-{RID[:8]}", run_id=RID, options={}, cancel=CancelScope(),
                           log=EventLog(path, RID, "claude"))
    tree = RunTree(root, cfg={})
    assert live_tree(RID) is tree
    r = client.post(f"/api/runs/{RID}/cancel", json={"reason": "wrong goal"}, headers={"Origin": "null"})
    assert r.status_code == 403  # the same-origin write rule still holds
    assert not root.cancel.is_set()
    r = client.post(f"/api/runs/{RID}/cancel", json={"reason": "wrong goal"})
    assert r.status_code == 202 and r.json() == {"run_id": RID, "cancelled": True}
    assert root.cancel.is_set() and tree.cancelled_by == "human"
    ev = [e for e in read_events(path) if e.type == "cancel_propagated"]
    assert len(ev) == 1 and ev[0].data["by"] == "human" and ev[0].data["reason"] == "wrong goal"
    assert ev[0].data["units"] == [root.unit_id]
    # no body: a default reason; a second cancel is a no-op in the kernel (logged once)
    assert client.post(f"/api/runs/{RID}/cancel").status_code == 202
    assert len([e for e in read_events(path) if e.type == "cancel_propagated"]) == 1

    tree.close()
    assert live_tree(RID) is None
    assert client.post(f"/api/runs/{RID}/cancel").status_code == 409
