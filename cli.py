"""vsm: the Stage 1 workbench CLI. One unit per run.

  vsm run "your goal in plain words" [--engine claude] [--model sonnet] [--keep]
  vsm run --task demo-01 [--plant-gap]

There are no modes: every unit's agent chooses for itself (work_myself, hand_out, divide,
ask_for_help, raise_alarm) and the kernel enforces the hard limits (kernel/choice.py).
  vsm answer <run_id|prefix|last> "your answer"     (a unit waiting with needs_human)
  vsm continue <run_id|prefix|last> [--add 2.0]     (a stopped run: budget_short, cancelled, ...)
  vsm require <run_id|prefix|last> "new requirement"
  vsm show <run_id|prefix|last> [--follow] [--full] [--diff] [--raw] [--call <call_id prefix>]
  vsm reindex
  vsm list
  vsm check-task [demo-01 ...]
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

import typer

from kernel import config

app = typer.Typer(add_completion=False, no_args_is_help=True)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


@app.command()
def run(goal: str = typer.Argument(None, help="what you want built, in plain words"),
        task: str = typer.Option(None, "--task", help="or a demo task id, e.g. demo-01"),
        engine: str = typer.Option(None, help="override the worker's engine for this run"),
        model: str = typer.Option(None, help="override the worker's model"),
        timeout: int = typer.Option(None, help="wall-clock limit per call in seconds"),
        keep: bool = typer.Option(False, help="keep the temp run folder for inspection"),
        budget: float = typer.Option(None, help="the whole run's money budget in USD (default $2 for a goal)"),
        no_check: bool = typer.Option(False, "--no-check", help="skip hidden acceptance tests (demo tasks)"),
        quiet: bool = typer.Option(False, help="don't stream steps while running"),
        mode: str = typer.Option("auto", hidden=True,  # debug/tests only: forces the root's tool (logged forced)
                                 help="debug: force the root unit's tool: execute (work_myself), delegate "
                                      "(hand_out), unfold (divide); auto = the agent chooses"),
        plant_gap: bool = typer.Option(False, "--plant-gap", help="demo tasks: hide one done check's tests "
                                                                  "after the first work round")):
    """Give Sutra a goal (or a demo task). The unit writes its charter, chooses how to do the work
    (itself, parallel tasks, or child units), audits it and reports."""
    from kernel.unit_runner import run_unit_with_retries
    from viewer.show import step_line

    if bool(goal) == bool(task):
        typer.echo('give a goal ("vsm run \"build ...\"") or --task <id>, not both', err=True)
        raise typer.Exit(2)
    if mode not in ("execute", "delegate", "unfold", "auto"):
        typer.echo("--mode must be execute, delegate, unfold or auto", err=True)
        raise typer.Exit(2)
    if plant_gap and not task:
        typer.echo("--plant-gap only works with a demo --task", err=True)
        raise typer.Exit(2)

    t0: dict = {}

    def live(ev):
        if quiet:
            return
        t0.setdefault("t", datetime.fromisoformat(ev.time))
        line = step_line(ev, t0["t"])
        if line:
            typer.echo(line)

    outcomes = run_unit_with_retries(task, goal=goal, engine=engine, model=model, timeout_s=timeout,
                                     keep=keep, check=not no_check, listener=live, plant_gap=plant_gap, mode=mode, budget_usd=budget)
    _finish(outcomes[-1])


def _finish(last) -> None:
    tests = f" · hidden tests {last.tests['passed']}/{last.tests['total']}" if last.tests else ""
    typer.echo(f"\n{last.status.value}{tests} · run {last.run_id}   (vsm show {last.run_id[:8]})")
    if last.status.value == "needs_human":
        typer.echo(f"The unit has questions (see above). Answer with: vsm answer {last.run_id[:8]} \"...\"")
        raise typer.Exit(3)
    if last.status.value == "auth_error":
        typer.echo("Sign-in problem: run `claude` once interactively to log in again. Not retried.", err=True)
    if last.status.value == "usage_limited":
        typer.echo(f"Usage limit hit; re-run after it resets. {last.detail or ''}", err=True)
    raise typer.Exit(0 if last.status.value in ("ok", "done") else 1)


@app.command()
def answer(run_id: str = typer.Argument(..., help="run id, unique prefix, or 'last'"),
           text: str = typer.Argument(..., help="your answer to the unit's questions"),
           quiet: bool = typer.Option(False, help="don't stream steps while running")):
    """Answer a unit that stopped with needs_human; it continues from the charter."""
    from kernel.runner import resolve_run_id
    from kernel.unit_runner import answer_unit
    from viewer.show import step_line

    rid = resolve_run_id(run_id)
    t0: dict = {}

    def live(ev):
        if not quiet:
            t0.setdefault("t", datetime.fromisoformat(ev.time))
            line = step_line(ev, t0["t"])
            if line:
                typer.echo(line)
    try:
        out = answer_unit(rid, text, listener=live)
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2)
    _finish(out)


@app.command("continue")
def continue_(run_id: str = typer.Argument(..., help="run id, unique prefix, or 'last'"),
              add: float = typer.Option(0.0, "--add", help="more money for the run, in USD"),
              quiet: bool = typer.Option(False, help="don't stream steps while running")):
    """Continue a stopped run (out of budget, stopped by you, timed out) from where it left off."""
    from kernel.runner import resolve_run_id
    from kernel.unit_runner import continue_unit
    from viewer.show import step_line

    rid = resolve_run_id(run_id)
    t0: dict = {}

    def live(ev):
        if not quiet:
            t0.setdefault("t", datetime.fromisoformat(ev.time))
            line = step_line(ev, t0["t"])
            if line:
                typer.echo(line)
    try:
        out = continue_unit(rid, add_usd=add, listener=live)
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2)
    _finish(out)


@app.command()
def require(run_id: str, text: str):
    """Queue a new requirement for a running unit."""
    from kernel.runner import resolve_run_id
    from kernel.s4 import submit_requirement

    try:
        rid = resolve_run_id(run_id)
        submit_requirement(rid, text)
    except (KeyError, ValueError, OSError) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2) from e
    typer.echo(f"Queued requirement for {rid}.")


@app.command()
def show(run_id: str = typer.Argument("last", help="run id, unique prefix, or 'last'"),
         follow: bool = typer.Option(False, "--follow", "-f", help="live: tail the event file"),
         full: bool = typer.Option(False, "--full", help="complete messages and tool output"),
         diff: bool = typer.Option(False, "--diff", help="the agent's code changes"),
         raw: bool = typer.Option(False, "--raw", help="the engine's original event lines"),
         call: str = typer.Option(None, "--call", help="only this call's steps (call id prefix)")):
    """Replay a run (or follow one live from another terminal)."""
    from kernel.runner import resolve_run_id
    from log.events import follow_events, read_events
    from viewer.show import footer_lines, header_lines, raw_lines, render, step_line

    try:
        rid = resolve_run_id(run_id)
    except KeyError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2)
    events_path = config.LOGS / f"{rid}.events.jsonl"

    if raw:
        engine = read_events(events_path)[0].engine
        paths = sorted(config.LOGS.glob(f"{rid}.{engine}.jsonl"))  # Stage 0: one raw file
        if (config.LOGS / rid).is_dir():  # Stage 1: one raw file per call
            paths += sorted((config.LOGS / rid).glob(f"{call or ''}*.jsonl"), key=lambda p: p.stat().st_mtime)
        for path in paths:
            typer.echo(f"# {path.name}")
            for line in raw_lines(path):
                typer.echo(line)
        return
    if diff:
        p = config.RUNS / rid / "diff.patch"
        typer.echo(p.read_text(encoding="utf-8") if p.exists() else "(no diff yet)")
        return
    if follow:
        seen = []
        t0 = None
        for ev in follow_events(events_path):
            seen.append(ev)
            if ev.type == "run_started":
                for line in header_lines([ev]):
                    typer.echo(line)
            t0 = t0 or datetime.fromisoformat(ev.time)
            line = step_line(ev, t0, full)
            if line:
                typer.echo(line)
        for line in footer_lines(seen):
            typer.echo(line)
        return
    for line in render(read_events(events_path), full=full, call=call):
        typer.echo(line)


@app.command()
def reindex():
    """Rebuild var/index.sqlite from the JSONL logs alone."""
    from log.store import reindex as _reindex
    n = _reindex(config.DB, config.LOGS)
    typer.echo(f"reindexed {n} runs into {config.DB}")


@app.command("list")
def list_runs(limit: int = 20):
    """Recent runs from the index."""
    from log.store import connect
    con = connect(config.DB)
    rows = con.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    for r in rows:
        tests = f"{r['tests_passed']}/{r['tests_total']}" if r["tests_total"] is not None else "-"
        cost = f"${r['cost_usd']:.3f}" if r["cost_usd"] is not None else "-"
        typer.echo(f"{r['run_id'][:8]}  {(r['started_at'] or '')[:19]}  {r['task'] or '?':<8} {r['engine']:<6} "
                   f"{(r['model'] or '?'):<20} {r['status'] or 'running':<13} tests {tests:<6} {cost}")


@app.command("check-task")
def check_task(tasks: list[str] = typer.Argument(None)):
    """Verify tasks: no agent config, tests fail on starter, pass on reference."""
    from kernel.taskcheck import check_task as _check
    from kernel.tasks import list_tasks
    bad = 0
    for tid in tasks or list_tasks():
        rep = _check(tid)
        label = "OK  " if rep["ok"] else ("TODO" if rep.get("todo") else "FAIL")
        bad += label == "FAIL"
        typer.echo(f"{label} {tid}  starter={rep.get('starter')}  reference={rep.get('reference')}")
        for p in rep["problems"]:
            typer.echo(f"     - {p}")
        for f in rep.get("reference_failures", []):
            typer.echo(f"       {f['name']}: {f['message']}")
    raise typer.Exit(1 if bad else 0)


@app.command()
def ui(port: int = typer.Option(8787, help="port on 127.0.0.1"),
       open_browser: bool = typer.Option(True, "--open/--no-open", help="open the browser"),
       rebuild: bool = typer.Option(False, help="force a frontend rebuild")):
    """Start the workbench web UI on http://localhost:8787 (localhost only)."""
    import threading
    import webbrowser

    import uvicorn

    from ui.server.app import create_app
    from ui.server.build import ensure_built

    ensure_built(force=rebuild, echo=typer.echo)
    url = f"http://localhost:{port}"
    typer.echo(f"vsm workbench on {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    # 127.0.0.1 only: the UI can start agent runs, so it must never be reachable from the network.
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    app()
