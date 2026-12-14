import { useEffect, useState } from "react";
import { api, type TaskInfo } from "../api";
import { Empty, fmtTime, short, StatusBadge } from "../components/common";

export function TasksPage({ onRun }: { onRun: (task: string) => void }) {
  const [tasks, setTasks] = useState<TaskInfo[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.tasks().then(setTasks).catch((e) => setErr(String(e))); }, []);
  return (
    <div className="page">
      <div className="page-head"><h1>Tasks</h1></div>
      {err && <p className="error">{err}</p>}
      {tasks?.length === 0 && <Empty>No tasks in tasks/.</Empty>}
      <div className="cards">
        {tasks?.map((t) => (
          <div className="card" key={t.id}>
            <div className="card-head">
              <h2>{t.id}</h2>
              <span className="chip">{t.size}</span>
              <span className="chip">{t.language}</span>
              <span className="chip">{t.role}</span>
              {t.change && <span className="chip">has follow-up</span>}
              {!t.has_acceptance && <span className="chip warn">tests TODO</span>}
              <button className="primary sm" onClick={() => onRun(t.id)}>Run</button>
            </div>
            <details>
              <summary>Prompt</summary>
              <div className="prose">{t.prompt}</div>
            </details>
            {t.change && <details><summary>Follow-up (change.md)</summary><div className="prose">{t.change}</div></details>}
            <div className="prose notes">{t.notes.replace(/^# .*\n+/, "").replace(/([^\n])\n(?!\n)/g, "$1 ")}</div>
            <div className="label">Latest runs</div>
            {t.latest_runs.length === 0 ? <div className="muted">none yet</div> : (
              <table className="grid compact">
                <tbody>
                  {t.latest_runs.map((r) => (
                    <tr key={r.run_id} className="click" onClick={() => { window.location.hash = `/runs/${r.run_id}`; }}>
                      <td className="mono">{short(r.run_id)}</td>
                      <td>{fmtTime(r.started_at)}</td>
                      <td><StatusBadge status={r.status} /></td>
                      <td className="muted">{r.model}</td>
                      <td className="r">{r.tests_total == null ? "–" : `${r.tests_passed}/${r.tests_total}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
