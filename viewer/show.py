"""`vsm show`: replay a run from its common-schema event file.

It reads only var/logs/<run_id>.events.jsonl (plus diff.patch / the raw file for
--diff / --raw), so runs from any engine look the same, live or afterwards.
"""

from __future__ import annotations

import textwrap
from datetime import datetime
from pathlib import Path
from typing import Iterable

from log.events import Event
from log.units import PURPOSE_VSM, fold_unit

HIDDEN_OURS = {"run_closed"}
WIDTH = 110


def _t(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def elapsed(ev: Event, t0: datetime | None) -> str:
    if t0 is None:
        return "  -  "
    s = max(0, int((_t(ev.time) - t0).total_seconds()))
    return f"{s // 60:02d}:{s % 60:02d}"


def _indent(text: str, n: int = 6000) -> str:
    text = text if len(text) <= n else text[:n] + f"\n… ({len(text) - n} more chars)"
    return textwrap.indent(text.rstrip(), " " * 22)


def is_meaningful(ev: Event) -> bool:
    """Shown in the default (compact) view. Shared by the terminal viewer and the web UI.
    Unknown event types count as meaningful, so new event kinds show up immediately."""
    if ev.src == "agent":
        if ev.type == "tool_result":
            return bool(ev.data.get("is_error"))
        if ev.type == "limit_info":
            return ev.data.get("status") not in (None, "allowed")
        if ev.type in ("thinking", "notice"):
            return False
        return True
    return ev.type not in HIDDEN_OURS


def call_header(ev: Event) -> str:
    d = ev.data
    vsm = PURPOSE_VSM.get(d.get("purpose"), "")
    rnd = f" · round {d['round']}" if d.get("round") else ""
    resumes = f" · resumes {d['resumes'][:8]}" if d.get("resumes") else ""
    return (f"  ── call {ev.call_id[:8]} · {vsm} {d.get('purpose')}{rnd} · {d.get('engine')} "
            f"{d.get('model') or 'default'}{resumes} " + "─" * 20)


def step_line(ev: Event, t0: datetime | None, full: bool = False) -> str | None:
    """One line per meaningful step (None = hidden in this view)."""
    if not (full or is_meaningful(ev)):
        return None
    if ev.call_id:  # Stage 1: the real turn number inside the call
        turn = f"t{ev.turn}" if ev.turn else "  "
    else:  # Stage 0: +1 marks the follow-up invocation
        turn = f"+{ev.turn}" if ev.turn else "  "
    line = f"{elapsed(ev, t0)} {turn:>3} {ev.src:<5} {ev.type:<17} {ev.summary}"
    if ev.type == "call_started":
        line = call_header(ev) + "\n" + line
    line = line if len(line) <= WIDTH or full else line[: WIDTH - 1] + "…"
    if full:
        body = None
        if ev.type in ("message", "thinking"):
            body = ev.data.get("text")
        elif ev.type == "tool_result":
            body = ev.data.get("output")
        elif ev.type == "tool_call" and ev.data.get("tool") in ("Write", "Edit"):
            inp = ev.data.get("input") or {}
            body = inp.get("content") or f"- {inp.get('old_string', '')}\n+ {inp.get('new_string', '')}"
        elif ev.type == "final":
            body = ev.data.get("result")
        elif ev.type == "followup_sent":
            body = ev.data.get("text")
        if body:
            line += "\n" + _indent(str(body))
    return line


def header_lines(events: list[Event]) -> list[str]:
    start = next((e for e in events if e.type == "run_started"), None)
    if not start:
        return [f"run {events[0].run_id if events else '?'} (no run_started event)"]
    h = start.data.get("header", {})
    fin = next((e for e in reversed(events) if e.type == "run_finished"), None)
    model = (next((e.data.get("model") for e in events if e.type == "session_started" and e.data.get("model")), None)
             or (fin.data.get("model") if fin else None) or h.get("model_requested") or "engine default")
    perm = h.get("permission") or {}
    mode = perm.get("mode") or (f"sandbox {perm['sandbox']}" if perm.get("sandbox") else "?")
    tests = next((e for e in events if e.type == "tests_checked"), None)
    status = fin.data.get("status") if fin else "running…"
    t = f" · tests {tests.data['passed']}/{tests.data['total']} passed" if tests else ""
    retry = f" (attempt {h.get('attempt')}, retry of {h['retry_of'][:8]})" if h.get("retry_of") else ""
    unit = fold_unit(events)
    unit_text = f"{unit['unit_id']} · roles " + ", ".join(f"{k} {v}" for k, v in unit["roles"].items()) if unit else ""
    return [
        "─" * 78,
        f"run     {start.run_id}{retry}{' · ' + h.get('mode', 'plain') if h.get('mode') else ''}",
        f"task    {h.get('task')} · role {h.get('role')} · engine {h.get('engine')} {h.get('cli_version') or ''}".rstrip(),
        f"model   {model} · {mode} · {h.get('executor')}" if not unit else f"unit    {unit_text}",
        f"status  {status}{t}",
        "─" * 78,
    ]


def footer_lines(events: list[Event]) -> list[str]:
    fin = next((e for e in reversed(events) if e.type == "run_finished"), None)
    frz = next((e for e in events if e.type == "freeze_done"), None)
    parts = []
    if fin:
        d = fin.data
        if d.get("cost_usd") is not None:
            parts.append(f"cost ${d['cost_usd']:.4f} (est.)")
        tok = d.get("tokens") or {}
        if tok:
            parts.append(f"tokens in {tok.get('input_tokens') or 0:,} / out {tok.get('output_tokens') or 0:,}"
                         f" / cache-read {tok.get('cache_read_input_tokens') or 0:,}")
        if d.get("turns") is not None:
            parts.append(f"turns {d['turns']}")
        if d.get("duration_s") is not None:
            parts.append(f"agent {d['duration_s']:.1f}s")
    second = []
    if events:
        second.append(f"wall {(_t(events[-1].time) - _t(events[0].time)).total_seconds():.1f}s")
    if frz:
        second.append(f"diff {frz.data['files_changed']} files +{frz.data['lines_added']} -{frz.data['lines_deleted']}")
    out = ["─" * 78, " · ".join(parts) if parts else "(no outcome yet)"]
    out += [" · ".join(second)] if second else []
    return out + unit_lines(events)


def unit_lines(events: list[Event]) -> list[str]:
    """Stage 1 footer: charter, calls, audit, spend vs budget, report."""
    u = fold_unit(events)
    if not u:
        return []
    out = ["─" * 78, f"unit {u['unit_id']} · {u['status']}"]
    c = u.get("charter")
    if c:
        out.append(f"  charter   {c.get('transformation') or c.get('deliverable')}")
        for d in c.get("done_checks", []):
            out.append(f"    {d['id']}: {d.get('test_idea') or d.get('text')}   ← \"{d.get('source_trace') or d.get('source')}\"")
    for x in u["invented_scope"]:
        out.append(f"  removed ({x.get('reason') or 'invented scope'}): {x['text']}   ← \"{x.get('source_trace') or x.get('source')}\"")
    for q in u["questions"]:
        out.append(f"  QUESTION  {q.get('question')}")
    for call in u["calls"]:
        cost = f"${call['cost_usd']:.4f}" if call.get("cost_usd") is not None else "-"
        out.append(f"  call {call['call_id'][:8]} {call.get('vsm') or '':<3} {call['purpose']:<7} r{call['round']} "
                   f"{call.get('model') or '?':<26} {call.get('status') or 'running':<12} {cost:>8} "
                   f"{call.get('turns') or 0:>3} turns")
    for v in u["verdicts"]:
        out.append(f"  audit r{v['round']}  {'PASS' if v['passed'] else 'FAIL'}" +
                   (f"  · {'; '.join(v['reasons'])[:100]}" if v.get("reasons") else ""))
    for g in u["guard_blocks"]:
        out.append(f"  BLOCKED   {g['kind']}: {g['reason']}"[:110])
    for m in u["mismatches"]:
        out.append(f"  MISMATCH  {m['kind']}: claimed {m['claimed']}, actual {m['actual']}")
    b = u["budget"] or {}
    if b.get("budget_usd") is not None:
        out.append(f"  spend     ${u['spent_usd']:.4f} of ${b['budget_usd']:.2f} (estimate) · "
                   f"{u['spent_turns']} of {b.get('budget_turns')} turns")
    if u.get("tasks"):
        out.append("  tasks     " + " · ".join(f"{t} {v['status']}" + (f" ({v['worker']})" if v.get("worker") else "")
                                           for t, v in u["tasks"].items())[:200])
    ld = u.get("load")
    if ld:
        out.append(f"  load      {ld['decisions']['total']} decisions · manager {ld['manager']['tokens']} tok "
                   f"${ld['manager']['cost_usd']:.4f} vs workers ${ld['workers']['cost_usd']:.4f} "
                   f"(ratio {ld['manager_ratio']}) · parallel gain {ld['parallel_gain']} · "
                   f"{ld['packet']['reads_outside']} reads outside packets · {ld['interface']['proposals']} proposals")
    r = u.get("report")
    if r and r.get("summary"):
        out.append(f"  summary   {' '.join(str(r['summary']).split())[:200]}")
    return out


def render(events: Iterable[Event], full: bool = False, call: str | None = None) -> list[str]:
    events = list(events)
    t0 = _t(events[0].time) if events else None
    out = header_lines(events)
    shown = [e for e in events if e.call_id and e.call_id.startswith(call)] if call else events
    out += [line for e in shown if (line := step_line(e, t0, full))]
    out += footer_lines(events)
    tests = next((e for e in events if e.type == "tests_checked"), None)
    if tests:
        for c in tests.data.get("cases", []):
            if c["outcome"] != "passed" or full:
                out.append(f"  test {c['outcome']:<7} {c['name']}  {c.get('message', '')[:80]}")
    return out


def raw_lines(path: Path) -> Iterable[str]:
    with open(path, encoding="utf-8") as f:
        for line in f:
            yield line.rstrip("\n")
