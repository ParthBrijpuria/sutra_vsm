import type { Coordination, Load, Unit } from "../api";
import { fmtCost, fmtNum } from "./common";

function Lanes({ unit, time }: { unit: Unit; time?: string }) {
  const lanes = unit.lanes ?? [];
  if (!lanes.length) return null;
  const start = Math.min(...lanes.map(l => Date.parse(l.start)));
  const end = (l: typeof lanes[number]) => Date.parse(l.end ?? time ?? l.start);
  const span = Math.max(1, ...lanes.map(l => end(l) - start));
  const workers = [...new Set(lanes.map(l => l.worker))].sort();
  return <article className="unit-card">
    <h2><small>S1</small> Worker lanes <span className="muted">{lanes.length} attempts</span></h2>
    <div className="lane-axis">{[0, 1, 2, 3, 4].map(i =>
      <span key={i}>{+(span * i / 4000).toFixed(2)}s</span>)}</div>
    {workers.map(worker => {
      const row = lanes.filter(l => l.worker === worker).map(l => {
        const blocked = unit.s2?.ownership_blocks.some(b => b.task_id === l.task_id && b.worker === worker)
          && unit.tasks?.[l.task_id]?.runs.at(-1)?.attempt === l.attempt;
        return { ...l, outcome: blocked ? "blocked" : l.status };
      });
      return <div className="worker-row" key={worker}>
        <b>{worker}</b>
        <div className="lane-track">{row.map((l, i) => {
          const left = 100 * (Date.parse(l.start) - start) / span;
          const width = 100 * (end(l) - Date.parse(l.start)) / span;
          const { outcome } = l;
          const label = l.task_id + " · " + l.kind + " · " + outcome.replaceAll("_", " ");
          return <div key={i} className={"lane-bar outcome-" + outcome} title={label}
            style={{ left: left + "%", width: width + "%" }}>
            {width > 12 && <span>{l.task_id} · {l.kind}</span>}
          </div>;
        })}</div>
        <div className="lane-key">{row.map((l, i) =>
          <span key={i} className={"outcome-" + l.outcome}>{l.task_id} {l.kind} · {((end(l) - Date.parse(l.start)) / 1000).toFixed(2)}s
            {l.outcome !== "done" && <b> · {l.outcome.replaceAll("_", " ")}</b>}</span>)}</div>
      </div>;
    })}
  </article>;
}

function Coordinator({ s }: { s: Coordination }) {
  return <article className="unit-card coordinator">
    <h2><small>S2</small> Coordination <span className="muted">Interfaces v{s.interfaces_version}</span></h2>
    {s.ownership_blocks.map((b, i) => <div key={i} className="danger">
      Ownership block · {b.task_id} / {b.worker} · {b.problems.join(", ")}
    </div>)}
    {s.conflicts.map((c, i) => <div key={i} className="danger">
      Bug · Merge conflict · {c.task_id} · {c.files.join(", ")}
    </div>)}
    {s.interfaces.map(item => <div className="coord-row" key={item.name}>
      <small>{item.owner}</small>
      <div><code>{item.signature || item.name}</code>
        <div className="muted">{item.kind} {item.notes && " · " + item.notes}</div></div>
    </div>)}
    {!s.interfaces.length && <span className="muted">No shared interfaces</span>}
    <h3>Proposals · {s.proposals.length}</h3>
    {s.proposals.map((p, i) => <div key={i} className="coord-row">
      <small>{p.task_id}</small>
      <div>
        <b className={p.accept == null ? "warn" : p.accept ? "pass" : "fail"}>
          {p.accept == null ? "Pending" : p.accept ? "Accepted" : "Rejected"}
        </b> · {p.interface} · <code>{p.proposal?.change}</code>
        <div className="muted">{p.proposal?.why}</div>
        {p.reason && <div>Decision · {p.reason}</div>}
        {!!p.requeued.length && <div>Requeued · {p.requeued.join(", ")}</div>}
        {!!p.stale?.length && <div>Running on the old notes, redone when they return · {p.stale.join(", ")}</div>}
      </div>
    </div>)}
    <h3>Merges · {s.merges.length}</h3>
    {s.merges.map((m, i) => <div className="coord-row" key={i}>
      <small>{m.task_id}</small><code>{m.files.join(", ") || "No files changed"}</code>
    </div>)}
  </article>;
}

function LoadMeter({ load: l }: { load: Load }) {
  const { manager: m, workers: w, decisions: d, packet: p, interface: iface } = l;
  return <article className="unit-card load-meter">
    <h2><small>S3</small> Load meter <span className="muted">{l.run_s}s run · {l.wall_s}s task wall time</span></h2>
    <div className="load-stats">
      <div>Manager / worker cost<b>{l.manager_ratio == null ? "–" : l.manager_ratio + "×"}</b></div>
      <div>Parallel gain<b>{l.parallel_gain == null ? "–" : l.parallel_gain + "×"}</b></div>
      <div>Decisions<b>{d.total}</b></div>
      <div>Decisions / min<b>{d.per_min ?? "–"}</b></div>
    </div>
    <div>Manager · {m.calls} calls · {fmtNum(m.tokens)} tokens ({fmtNum(m.context_tokens)} input) · {fmtCost(m.cost_usd)}</div>
    <div>Workers · {w.calls} calls · {fmtNum(w.tokens)} tokens · {fmtCost(w.cost_usd)} · {w.time_s}s</div>
    {!!l.series.length && <div className="load-chart">
      {(["decisions", "manager_tokens"] as const).map(key => {
        const max = Math.max(1, ...l.series.map(s => s[key]));
        const points = l.series.map(s => [500 * s.t_s / (l.run_s || 1), 42 - 38 * s[key] / max]);
        return <div key={key}>
          <span>{key === "decisions" ? "Decisions" : "Manager tokens"}<br/>0 – {fmtNum(max)}</span>
          <svg role="img" aria-label={key + " over time"} viewBox="0 0 500 46" preserveAspectRatio="none">
            <polyline points={points.join(" ")} fill="none" stroke="currentColor" strokeWidth="2" />
            {points.map(([x, y], i) => <circle key={i} cx={x} cy={y} r="3" fill="currentColor">
              <title>{l.series[i].t_s + "s · " + l.series[i].trigger + " · " + l.series[i][key]}</title>
            </circle>)}
          </svg>
        </div>;
      })}
      <footer><span>0s</span><span>{l.run_s}s</span></footer>
    </div>}
    <div><b>Decisions</b> · {d.tasks_planned} planned · {d.proposals_decided} proposals decided · {d.replans} replans · {d.reworks} rework · {d.fix_tasks} fixes</div>
    <div><b>Interfaces</b> · {iface.accepted}/{iface.proposals} accepted · {iface.bad_interface_failures} interface failures</div>
    <div><b>Packets</b> · {p.reads_outside} outside reads · {p.extra_reads_reported} extra reads reported · {p.missing_context_failures} missing context failures</div>
  </article>;
}

export function Delegation({ unit, time }: { unit: Unit; time?: string }) {
  return <>
    <Lanes unit={unit} time={time} />
    {unit.s2 && <Coordinator s={unit.s2} />}
    {unit.load && <LoadMeter load={unit.load} />}
  </>;
}
