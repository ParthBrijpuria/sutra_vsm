import { useEffect, useState } from "react";
import { api, type RunRow } from "../api";
import { AUDIT_ONLY, runLabel, Empty, fmtCost, fmtDur, fmtNum, fmtTime, short, STATUSES, StatusBadge } from "../components/common";
import { go } from "../lib/router";

export function RunsPage() {
  const [rows, setRows] = useState<RunRow[] | null>(null);
  const [tasks, setTasks] = useState<string[]>([]);
  const [task, setTask] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => { api.meta().then((m) => setTasks(m.tasks)).catch(() => {}); }, []);

  useEffect(() => {
    let live = true;
    const load = () => api.runs({ task, status, q }).then((r) => { if (live) { setRows(r); setErr(null); } })
      .catch((e) => live && setErr(String(e)));
    load();
    const t = setInterval(load, 3000); // the list is cheap; run pages use SSE
    return () => { live = false; clearInterval(t); };
  }, [task, status, q]);

  return (
    <div className="page">
      <div className="page-head">
        <h1>Runs</h1>
        <div className="filters">
          <select value={task} onChange={(e) => setTask(e.target.value)} aria-label="Filter by task">
            <option value="">All tasks</option>
            <option value="goal">Custom goals</option>
            {tasks.map((t) => <option key={t}>{t}</option>)}
          </select>
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
            <option value="">All statuses</option>
            <option value="running">running</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
          </select>
          <input type="search" placeholder="Search run id, model, role…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </div>
      {err && <p className="error">{err}</p>}
      {rows && rows.length === 0 && <Empty>No runs match. <a href="#/new">Start a new run</a>.</Empty>}
      {rows && rows.length > 0 && (
        <table className="grid runs-list">
          <thead>
            <tr>
              <th>Run</th><th>Started</th><th>Task</th><th>Role</th><th>Engine</th><th>Model</th>
              <th>Status</th><th className="r">Duration</th><th className="r">Cost</th><th className="r">Tokens out</th><th className="r">Tests</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.run_id} onClick={() => go(`/runs/${r.run_id}`)} className="click">
                <td className="mono"><span className="stage">{r.mode ?? "plain"}</span> {short(r.run_id)}{r.attempt && r.attempt > 1 ? <span className="muted"> ·{r.attempt}</span> : null}</td>
                <td>{fmtTime(r.started_at)}</td>
                <td className="run-label">{runLabel(r.task, r.title)}</td>
                <td>{r.role}</td>
                <td>{r.engine}</td>
                <td className="muted">{r.model}</td>
                <td><StatusBadge status={r.status} /></td>
                <td className="r">{fmtDur(r.duration_s)}</td>
                <td className="r">{fmtCost(r.cost_usd)}</td>
                <td className="r">{fmtNum(r.output_tokens)}</td>
                <td className="r">
                  {r.task === "goal" ? <span className="muted audit-only">{AUDIT_ONLY}</span> : r.tests_total == null ? "–" : (
                    <span className={r.tests_passed === r.tests_total ? "pass" : "fail"}>{r.tests_passed}/{r.tests_total}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
