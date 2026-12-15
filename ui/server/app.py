"""Workbench UI backend (FastAPI). Localhost only.

It reads ONLY the common event schema (log/events.py) and the SQLite index (log/store.py),
plus the run folder's diff.patch / tests.json. The one exception is /raw, which returns the
engine's original lines verbatim for the Raw tab. Runs are started through the same kernel
function `vsm run` uses; this module never builds or starts an agent command (two doors).
"""

from __future__ import annotations

import asyncio
import io
import json
import mimetypes
import zipfile
import re
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from kernel import config
from kernel.tasks import list_tasks, load_task
from log import store
from log.events import Event, Tail, read_events
from log.units import fold_unit
from viewer.show import is_meaningful

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
RUN_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")

# Stage 0 runs one agent at a time (brief, Part 5); the UI respects that.
_active: dict[str, dict] = {}
_active_lock = threading.Lock()
_indexed_mtimes: dict[Path, float] = {}
_index_lock = threading.Lock()


def refresh_index() -> None:
    """Index any events file that is new or changed since we last looked, so runs started
    from the terminal show up (and update) before the kernel's own end-of-run indexing."""
    with _index_lock:
        con = None
        for path in config.LOGS.glob("*.events.jsonl"):
            m = path.stat().st_mtime
            if _indexed_mtimes.get(path) != m:
                con = con or store.connect(config.DB)
                store.index_run(con, path)
                _indexed_mtimes[path] = m
        if con:
            con.close()


def events_path(run_id: str) -> Path:
    if not RUN_ID_RE.match(run_id):
        raise HTTPException(400, "bad run id")
    p = config.LOGS / f"{run_id}.events.jsonl"
    if not p.exists():
        raise HTTPException(404, "no such run")
    return p


def event_json(ev: Event) -> dict:
    return {**ev.model_dump(), "meaningful": is_meaningful(ev)}


class NewRun(BaseModel):
    goal: str | None = None  # a fresh prompt in plain words ...
    task: str | None = None  # ... or a demo task id (exactly one of the two)
    engine: str = "claude"
    model: str | None = None
    plant_gap: bool = False  # demo aid, demo tasks only
    budget_usd: float | None = None  # the whole run's money budget (default: the task's, $2 for a goal)
    # One mode: no `mode` field. A run is just a goal; every unit's agent chooses its own tool
    # (kernel/choice.py). An old client's "mode" is accepted and ignored (pydantic drops unknown fields);
    # forcing a tool is a debug/test switch of the Python API and the CLI only (`vsm run --mode`, hidden).


class Answer(BaseModel):
    answer: str


class Requirement(BaseModel):
    text: str


class Cancel(BaseModel):
    reason: str = ""


class Continue(BaseModel):
    add_usd: float = 0.0


ENGINE_NOTES = {"codex": "no budget/turn limits: timeout only"}

# The Architecture page's source viewer: read-only, repo files only, never run data or secrets.
ARCHITECTURE_DOC = config.ROOT / "docs" / "architecture.md"
SOURCE_HIDDEN = {"var", ".venv", "node_modules", ".git", "__pycache__", "dist", ".pytest_cache"}
SOURCE_MAX_BYTES = 400_000


def _source_hidden(name: str) -> bool:
    low = name.lower()
    return (name in SOURCE_HIDDEN or low.endswith(".egg-info") or low.startswith(".env")
            or "credential" in low or low in ("auth.json", ".claude", ".codex"))


def source_entry(rel: str) -> dict:
    """A repo file's text or a folder's listing, for links on the Architecture page."""
    rel = rel.strip().strip("/").replace("\\", "/")
    target = (config.ROOT / rel).resolve()
    root = config.ROOT.resolve()
    if target != root and root not in target.parents:
        raise HTTPException(400, "path outside the project")
    parts = target.relative_to(root).parts
    if any(_source_hidden(p) for p in parts):
        raise HTTPException(403, "not shown here")
    if not target.exists():
        raise HTTPException(404, "no such file")
    shown = "/".join(parts)
    if target.is_dir():
        entries = sorted((p for p in target.iterdir() if not _source_hidden(p.name)),
                         key=lambda p: (not p.is_dir(), p.name.lower()))
        return {"path": shown, "kind": "dir",
                "entries": [{"name": p.name, "dir": p.is_dir()} for p in entries]}
    data = target.read_bytes()
    if len(data) > SOURCE_MAX_BYTES:
        return {"path": shown, "kind": "file", "text": None, "note": f"too large to show ({len(data):,} bytes)"}
    if b"\0" in data[:8192]:
        return {"path": shown, "kind": "file", "text": None, "note": "binary file"}
    return {"path": shown, "kind": "file", "text": data.decode("utf-8", errors="replace")}


# --- the deliverable: what the unit made (var/runs/<id>/final), served for opening ----------
# Agent-written pages are untrusted. They are served with a CSP sandbox (an opaque origin, so
# they can't read or call this app's API as the same origin), and the API refuses state-changing
# requests from any other origin.
DELIVERABLE_SKIP = {"tests", "test", "node_modules", "__pycache__", ".pytest_cache", ".git"}
DELIVERABLE_CSP = ("sandbox allow-scripts allow-forms allow-modals allow-popups; default-src 'self' 'unsafe-inline' "
                   "data: blob:; connect-src 'none'")
TEXT_TYPES = {".py", ".md", ".txt", ".toml", ".yaml", ".yml", ".cfg", ".ini", ".ts", ".tsx", ".jsx", ".sh"}


def final_dir(run_id: str) -> Path:
    if not RUN_ID_RE.match(run_id):
        raise HTTPException(400, "bad run id")
    return config.RUNS / run_id / "final"


def deliverable_info(run_id: str) -> dict:
    root = final_dir(run_id)
    if not root.is_dir():
        return {"available": False, "files": [], "entry": None, "kind": None, "url": None}
    files = sorted((p.relative_to(root).as_posix(), p.stat().st_size) for p in root.rglob("*") if p.is_file())
    entries = [f for f, _ in files if f.lower().endswith("index.html")
               and not set(f.lower().split("/")[:-1]) & DELIVERABLE_SKIP]
    entries.sort(key=lambda f: (f.count("/"), f))
    if not entries:
        entries = [f for f, _ in files if "/" not in f and f.lower().endswith((".html", ".htm"))]
    entry = entries[0] if entries else None
    base = f"/deliverable/{run_id}/"
    return {"available": True, "kind": "web" if entry else "files", "entry": entry,
            "url": base + entry if entry else None, "zip_url": f"/api/runs/{run_id}/deliverable.zip",
            "files": [{"path": f, "size": n, "url": base + f,
                       "test": bool(set(f.lower().split("/")[:-1]) & DELIVERABLE_SKIP) or
                       f.split("/")[-1].startswith("test_")} for f, n in files]}


def create_app() -> FastAPI:
    from kernel.runner import ENGINES  # engines the kernel can run

    app = FastAPI(title="vsm workbench", docs_url="/api/docs", openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next):
        # Starting runs costs quota: only this app's own pages (or tools sending no Origin,
        # like curl and tests) may POST. A sandboxed deliverable page has Origin "null".
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None:
            host = request.headers.get("host", "")
            if origin not in (f"http://{host}", f"https://{host}") and origin not in ("http://localhost:5173", "http://127.0.0.1:5173"):
                return PlainTextResponse("cross-origin writes are refused", status_code=403)
        return await call_next(request)

    @app.get("/api/meta")
    def meta():
        cfg = config.load_engines()
        return {
            "engines": [{"name": n, "available": n in ENGINES, "note": ENGINE_NOTES.get(n)}
                        for n in (cfg.get("engines") or {})],
            "roles": list((cfg.get("roles") or {}).keys()),
            "unit_roles": {r: (cfg.get("roles") or {}).get(r) for r in ("charter", "worker", "reviewer")},
            "tasks": list_tasks(),
            "active": list(_active.values()),
        }

    @app.get("/api/runs")
    def runs(task: str | None = None, status: str | None = None, q: str | None = None, limit: int = 500):
        refresh_index()
        con = store.connect(config.DB)
        rows = store.list_runs(con, task=task, status=status, q=q, limit=limit)
        con.close()
        for r in rows:
            r.pop("header", None)  # big; the run page fetches it
        return rows

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: str):
        path = events_path(run_id)
        events = read_events(path)
        start = next((e for e in events if e.type == "run_started"), None)
        run_dir = config.RUNS / run_id
        return {
            "run_id": run_id,
            "header": start.data.get("header", {}) if start else {},
            "events": [event_json(e) for e in events],
            "closed": any(e.type == "run_closed" for e in events),
            "has_diff": (run_dir / "diff.patch").exists(),
            "has_tests": (run_dir / "tests.json").exists(),
            "unit": fold_unit(events),  # None for Stage 0 (plain) runs
        }

    @app.get("/api/runs/{run_id}/stream")
    async def stream(run_id: str, request: Request, after: int = -1):
        """Server-sent events: every common event with seq > `after`, live, until run_closed."""
        path = events_path(run_id)

        async def gen():
            tail = Tail(path)
            last_ping = time.monotonic()
            yield "retry: 2000\n\n"
            while True:
                if await request.is_disconnected():
                    return
                batch = tail.read_new()
                for ev in batch:
                    if ev.seq > after:
                        yield f"id: {ev.seq}\nevent: event\ndata: {json.dumps(event_json(ev), default=str)}\n\n"
                # End only when run_closed is the newest event: a unit paused for a human answer
                # has an earlier run_closed followed by run_resumed and more events.
                if batch and batch[-1].type == "run_closed":
                    yield "event: end\ndata: {}\n\n"
                    return
                if time.monotonic() - last_ping > 15:
                    last_ping = time.monotonic()
                    yield ": ping\n\n"
                await asyncio.sleep(0.3)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/runs/{run_id}/diff", response_class=PlainTextResponse)
    def diff(run_id: str):
        events_path(run_id)
        p = config.RUNS / run_id / "diff.patch"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    @app.get("/api/runs/{run_id}/tests")
    def tests(run_id: str):
        events_path(run_id)
        p = config.RUNS / run_id / "tests.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    @app.get("/api/runs/{run_id}/raw", response_class=PlainTextResponse)
    def raw(run_id: str, call_id: str | None = None):
        """The engine's original JSONL, untouched: the only engine-specific view.
        Stage 1 runs keep one raw file per call (pass call_id); without it, all calls in order."""
        events = read_events(events_path(run_id))
        if call_id is not None and not RUN_ID_RE.match(call_id):
            raise HTTPException(400, "bad call id")
        unit = fold_unit(events)
        if unit:
            calls = [c for c in unit["calls"] if call_id in (None, c["call_id"])]
            if call_id and not calls:
                raise HTTPException(404, "no such call")
            parts = []
            for c in calls:
                p = config.LOGS / run_id / f"{c['call_id']}.{c['engine']}.jsonl"
                text = p.read_text(encoding="utf-8") if p.exists() else ""
                parts.append(text if call_id else f"# call {c['call_id']} · {c['purpose']} · {c['engine']}\n{text}")
            return "".join(parts)
        engine = events[0].engine if events else "claude"
        p = config.LOGS / f"{run_id}.{engine}.jsonl"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    @app.get("/api/runs/{run_id}/report")
    def unit_report(run_id: str):
        events_path(run_id)
        p = config.RUNS / run_id / "report.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    @app.post("/api/runs/{run_id}/requirements", status_code=202)
    def require(run_id: str, body: Requirement):
        """Queue a requirement for the running kernel to read."""
        from kernel.s4 import submit_requirement

        events_path(run_id)
        if not 0 < len(body.text.strip()) <= 2000:
            raise HTTPException(400, "requirement text must have 1 to 2000 characters")
        try:
            submit_requirement(run_id, body.text)
        except (ValueError, FileNotFoundError) as e:
            raise HTTPException(409, str(e)) from e
        return {"run_id": run_id}

    @app.post("/api/runs/{run_id}/cancel", status_code=202)
    def cancel(run_id: str, body: Cancel | None = None):
        """Stop a run this server is running: the kernel's own cancel path (every live unit, every
        process). Runs started elsewhere (the terminal) or already finished can't be reached: 409."""
        from kernel.tree import live_tree

        events_path(run_id)
        tree = live_tree(run_id)
        if tree is None:
            raise HTTPException(409, "this run isn't running in this server")
        reason = (body.reason if body else "").strip()[:500] or "cancelled from the workbench"
        tree.cancel_all("human", reason)
        return {"run_id": run_id, "cancelled": True}

    @app.post("/api/runs/{run_id}/answer", status_code=202)
    def answer(run_id: str, body: Answer):
        """Answer a unit's needs_human questions; it continues in the background (same run)."""
        from kernel.unit_runner import answer_unit  # the same function `vsm answer` calls

        path = events_path(run_id)
        unit = fold_unit(read_events(path))
        if not unit or unit["status"] != "needs_human":
            raise HTTPException(409, "this run isn't waiting for an answer")
        if not body.answer.strip():
            raise HTTPException(400, "empty answer")
        with _active_lock:
            if _active:
                raise HTTPException(409, "a run is already in progress (one at a time)")
            _active[run_id] = {"run_id": run_id, "task": None, "engine": None, "answering": True}

        def work():
            try:
                answer_unit(run_id, body.answer)
            finally:
                with _active_lock:
                    _active.pop(run_id, None)

        threading.Thread(target=work, name=f"answer-{run_id[:8]}", daemon=True).start()
        return {"run_id": run_id}

    @app.post("/api/runs/{run_id}/continue", status_code=202)
    def continue_run(run_id: str, body: Continue | None = None):
        """Continue a stopped run (budget_short, cancelled, ...) from where it left off, in the background."""
        from kernel.unit_runner import RESUMABLE, continue_unit  # the same function `vsm continue` calls

        path = events_path(run_id)
        unit = fold_unit(read_events(path))
        if not unit or unit["status"] not in {s.value for s in RESUMABLE}:
            raise HTTPException(409, "only a stopped run can be continued")
        add = body.add_usd if body else 0.0
        if not 0 <= add <= 20:
            raise HTTPException(400, "add_usd must be between 0 and 20")
        with _active_lock:
            if _active:
                raise HTTPException(409, "a run is already in progress (one at a time)")
            _active[run_id] = {"run_id": run_id, "task": None, "engine": None, "continuing": True}

        def work():
            try:
                continue_unit(run_id, add_usd=add)
            finally:
                with _active_lock:
                    _active.pop(run_id, None)

        threading.Thread(target=work, name=f"continue-{run_id[:8]}", daemon=True).start()
        return {"run_id": run_id}

    @app.post("/api/runs", status_code=202)
    def start_run(body: NewRun):
        from kernel.unit_runner import run_unit_with_retries  # the same function `vsm run` calls

        goal = (body.goal or "").strip() or None
        if bool(goal) == bool(body.task):
            raise HTTPException(400, "give either a goal or a demo task")
        if body.task and body.task not in list_tasks():
            raise HTTPException(404, f"unknown task {body.task}")
        if body.plant_gap and not body.task:
            raise HTTPException(400, "plant_gap only works with a demo task")
        if body.engine not in ENGINES:
            raise HTTPException(400, f"unknown engine {body.engine}")
        from kernel.unit_runner import MAX_RUN_USD, MIN_RUN_USD
        if body.budget_usd is not None and not (MIN_RUN_USD <= body.budget_usd <= MAX_RUN_USD):
            raise HTTPException(400, f"budget must be between ${MIN_RUN_USD} and ${MAX_RUN_USD}")
        with _active_lock:
            if _active:
                raise HTTPException(409, "a run is already in progress (one unit at a time)")
            run_id = str(uuid.uuid4())
            _active[run_id] = {"run_id": run_id, "task": body.task or "goal", "engine": body.engine,
                               "title": (goal or "").splitlines()[0][:120] if goal else None}

        def work():
            try:
                run_unit_with_retries(body.task, goal=goal, engine=body.engine, model=body.model or None,
                                      run_id=run_id, plant_gap=body.plant_gap, budget_usd=body.budget_usd)
            finally:
                with _active_lock:
                    _active.pop(run_id, None)

        threading.Thread(target=work, name=f"run-{run_id[:8]}", daemon=True).start()
        return {"run_id": run_id}

    @app.get("/api/tasks")
    def tasks():
        refresh_index()
        con = store.connect(config.DB)
        out = []
        for tid in list_tasks():
            t = load_task(tid)
            notes = t.path / "notes.md"
            out.append({
                "id": t.id, "size": t.size, "language": t.language, "role": t.role,
                "limits": t.limits.model_dump(), "prompt": t.prompt(),
                "notes": notes.read_text(encoding="utf-8") if notes.exists() else "",
                "change": t.change(), "has_acceptance": t.acceptance.exists(),
                "latest_runs": [{k: r[k] for k in ("run_id", "status", "started_at", "tests_passed", "tests_total",
                                                   "engine", "model", "cost_usd")}
                                for r in store.list_runs(con, task=tid, limit=5)],
            })
        con.close()
        return out

    @app.get("/api/runs/{run_id}/deliverable")
    def deliverable(run_id: str):
        return deliverable_info(run_id)

    @app.get("/api/runs/{run_id}/deliverable.zip")
    def deliverable_zip(run_id: str):
        root = final_dir(run_id)
        if not root.is_dir():
            raise HTTPException(404, "no deliverable (the run has not frozen its output)")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(root.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(root).as_posix())
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="sutra-{run_id[:8]}.zip"'})

    @app.get("/deliverable/{run_id}/{path:path}", include_in_schema=False)
    def deliverable_file(run_id: str, path: str):
        root = final_dir(run_id).resolve()
        target = (root / (path or "index.html")).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(404, "no such file in the deliverable")
        kind = "text/plain; charset=utf-8" if target.suffix.lower() in TEXT_TYPES else \
            (mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        return FileResponse(target, media_type=kind, headers={
            "Content-Security-Policy": DELIVERABLE_CSP, "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    @app.get("/api/architecture")
    def architecture():
        """docs/architecture.md verbatim: the UI renders its Mermaid blocks (single source of truth)."""
        return {"path": "docs/architecture.md", "markdown": ARCHITECTURE_DOC.read_text(encoding="utf-8")}

    @app.get("/api/source")
    def source(path: str = ""):
        return source_entry(path)

    # --- the built frontend (single-page app) ---
    if (WEB_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = WEB_DIST / path
        if path and f.is_file() and WEB_DIST in f.resolve().parents:
            return FileResponse(f)
        index = WEB_DIST / "index.html"
        if index.exists():
            return FileResponse(index)
        return HTMLResponse("<p>Frontend not built. Run <code>vsm ui</code> (it builds once) "
                            "or <code>npm run build</code> in ui/web.</p>")

    return app
