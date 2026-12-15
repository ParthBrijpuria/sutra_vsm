// Inspector · Tasks, for delegate units (absorbs v1 components/Delegation.tsx): the task DAG,
// tasks with packets, attempts, checks and merges, S2 coordination and the worker lanes.
import type { Coordination, Unit } from "../../api";
import { Badge, CodeBlock, Money, StatusBadge, Duration } from "../../ui";
import { unitTasks, type TaskRow } from "./model";
import { ChecksList, Disclosure, Items, Label, Verdict } from "./parts";

type Run = NonNullable<TaskRow["state"]>["runs"][number] & { duration_s?: number };

/** Longest-path levels: tasks with no dependencies first. */
function levels(tasks: TaskRow[]): TaskRow[][] {
  const lvl = new Map<string, number>();
  const visit = (t: TaskRow, seen: Set<string>): number => {
    if (lvl.has(t.id)) return lvl.get(t.id)!;
    if (seen.has(t.id)) return 0;
    seen.add(t.id);
    const n = Math.max(-1, ...t.deps.map((d) => { const dt = tasks.find((x) => x.id === d); return dt ? visit(dt, seen) : -1; })) + 1;
    lvl.set(t.id, n);
    return n;
  };
  tasks.forEach((t) => visit(t, new Set()));
  const out: TaskRow[][] = [];
  for (const t of tasks) (out[lvl.get(t.id) ?? 0] ??= []).push(t);
  return out.filter(Boolean);
}

export function TasksPane({ unit, selected, onSelect }: { unit: Unit; selected?: string | null; onSelect: (task: string | null) => void }) {
  const tasks = unitTasks(unit);
  if (!tasks.length) return <p className="rc-muted">The planner hasn’t proposed tasks yet.</p>;
  const task = tasks.find((t) => t.id === selected) ?? null;
  const s2 = unit.s2;
  return (
    <div className="rc-stack">
      <div>
        <Label right={<span className="rc-muted rc-small ui-mono">{tasks.length} tasks · {levels(tasks).length} levels</span>}>Task graph</Label>
        <div className="rc-dag" role="list" aria-label="Task graph">
          {levels(tasks).map((col, i) => (
            <div className="rc-dag-col" key={i} role="presentation">
              {col.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="listitem"
                  className={"rc-dag-node" + (t.id === task?.id ? " is-selected" : "")}
                  onClick={() => onSelect(t.id === task?.id ? null : t.id)}
                  aria-pressed={t.id === task?.id}
                  title={t.title}
                >
                  <span className={`rc-dot-s ui-tone-${t.status === "done" ? "ok" : t.status === "failed" ? "err" : t.status === "running" ? "live" : "neutral"}`} />
                  <b className="ui-mono">{t.id}</b>
                  <span className="rc-dag-title">{t.title}</span>
                  {!!t.deps.length && <span className="rc-dag-deps ui-mono">after {t.deps.join(", ")}</span>}
                </button>
              ))}
            </div>
          ))}
        </div>
      </div>

      <table className="rc-table" aria-label="Tasks">
        <thead><tr><th>Task</th><th>Status</th><th>Worker</th><th className="rc-num">Tries</th><th className="rc-num">Cost</th></tr></thead>
        <tbody>
          {tasks.map((t) => {
            const runs = (t.state?.runs ?? []) as Run[];
            return (
              <tr key={t.id} className={t.id === task?.id ? "is-selected" : undefined} onClick={() => onSelect(t.id === task?.id ? null : t.id)}>
                <td><button type="button" className="rc-link-btn" onClick={(e) => { e.stopPropagation(); onSelect(t.id === task?.id ? null : t.id); }}>
                  <b className="ui-mono">{t.id}</b> <span className="rc-muted">{t.title}</span></button></td>
                <td><StatusBadge status={t.status} /></td>
                <td className="ui-mono">{t.worker ?? "–"}</td>
                <td className="rc-num ui-mono">{runs.length}</td>
                <td className="rc-num"><Money value={runs.reduce((n, r) => n + (r.cost_usd ?? 0), 0)} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {task && <TaskDetail task={task} s2={s2} />}
      {s2 && <Coordination s={s2} />}
      <Lanes unit={unit} />
    </div>
  );
}

function TaskDetail({ task: t, s2 }: { task: TaskRow; s2?: Coordination }) {
  const runs = (t.state?.runs ?? []) as Run[];
  const merges = s2?.merges.filter((m) => m.task_id === t.id) ?? [];
  const conflicts = s2?.conflicts.filter((m) => m.task_id === t.id) ?? [];
  return (
    <section className="rc-subcard" aria-label={`Task ${t.id}`}>
      <header className="rc-card-head">
        <h4 className="rc-card-title"><span className="ui-mono">{t.id}</span> · {t.title}</h4>
        <StatusBadge status={t.status} />
      </header>
      <div className="rc-grid-2">
        <div><Label>Owns</Label><ul className="rc-files">{t.owns.map((p) => <li key={p} className="ui-mono">{p}</li>)}</ul></div>
        <div>
          <Label>Done checks</Label><span className="ui-mono rc-small">{t.doneChecks.join(", ") || "–"}</span>
          <Label>Depends on</Label><span className="ui-mono rc-small">{t.deps.join(", ") || "nothing"}</span>
        </div>
      </div>
      <Label>Attempts</Label>
      <ol className="rc-attempts">
        {runs.map((r, i) => (
          <li key={i}>
            <div className="rc-row-meta">
              <b>#{r.attempt}</b> <span className="ui-mono">{r.kind}</span> <span className="rc-muted">· {r.worker}</span>
              <StatusBadge status={r.status} />
              {r.check_passed != null && <Verdict passed={r.check_passed} label={["checks pass", "checks fail"]} />}
              <span className="rc-spacer" />
              <Duration seconds={r.duration_s} /> <Money value={r.cost_usd} />
            </div>
            {r.cause && r.cause !== "none" && <div className="rc-small rc-muted">Cause · {r.cause}</div>}
            {r.summary && <div className="rc-small">{r.summary}</div>}
            {r.packet && (
              <Disclosure summary="Packet sent to the worker" meta={`${r.packet.length.toLocaleString()} chars`}>
                <CodeBlock code={r.packet} lineNumbers={false} wrap maxHeight={320} />
              </Disclosure>
            )}
          </li>
        ))}
        {!runs.length && <li className="rc-muted">Not started.</li>}
      </ol>
      {!!t.state?.checks.length && (
        <>
          <Label>Checks</Label>
          {t.state.checks.map((c, i) => (
            <Disclosure key={i} summary={<span className="ui-inline">Round {c.round} <Verdict passed={c.passed} /></span>} meta={`${c.checks.filter((x) => x.passed).length}/${c.checks.length}`}>
              <ChecksList checks={c.checks} />
            </Disclosure>
          ))}
        </>
      )}
      {!!t.state?.reads_outside.length && (<><Label>Read outside its packet</Label><Items items={t.state.reads_outside} /></>)}
      {(merges.length > 0 || conflicts.length > 0) && (
        <>
          <Label>Merges</Label>
          {merges.map((m, i) => <div key={i} className="rc-small ui-mono">{m.files.join(", ") || "No files changed"}</div>)}
          {conflicts.map((m, i) => <div key={i} className="rc-small ui-tone-err rc-tone-text">Merge conflict · {m.files.join(", ")}</div>)}
        </>
      )}
    </section>
  );
}

function Coordination({ s }: { s: Coordination }) {
  return (
    <section className="rc-subcard" aria-label="S2 coordination">
      <header className="rc-card-head">
        <h4 className="rc-card-title">S2 coordination</h4>
        <span className="rc-muted rc-small ui-mono">interfaces v{s.interfaces_version}</span>
      </header>
      {s.ownership_blocks.map((b, i) => <div key={i} className="rc-alert">Ownership block · {b.task_id} / {b.worker} · {b.problems.join(", ")}</div>)}
      {s.conflicts.map((c, i) => <div key={i} className="rc-alert">Merge conflict · {c.task_id} · {c.files.join(", ")}</div>)}
      <InterfaceList items={s.interfaces.map((x) => ({ ...x, users: [] }))} />
      <Label right={<span className="rc-muted rc-small">{s.proposals.length}</span>}>Proposals</Label>
      {s.proposals.length ? s.proposals.map((p, i) => (
        <div key={i} className="rc-prop">
          <div className="rc-row-meta">
            <Badge tone={p.accept == null ? "warn" : p.accept ? "ok" : "err"} dot>{p.accept == null ? "Pending" : p.accept ? "Accepted" : "Refused"}</Badge>
            <span className="ui-mono">{p.interface}</span><span className="rc-muted">from {p.task_id}</span>
          </div>
          <code className="rc-code-inline">{p.proposal?.change}</code>
          {p.proposal?.why && <div className="rc-small rc-muted">Why · {p.proposal.why}</div>}
          {p.reason && <div className="rc-small">Decision · {p.reason}</div>}
          {!!p.requeued.length && <div className="rc-small">Requeued · {p.requeued.join(", ")}</div>}
          {!!p.stale?.length && <div className="rc-small">Ran on the old notes, redone · {p.stale.join(", ")}</div>}
        </div>
      )) : <p className="rc-muted rc-small">No interface change proposals.</p>}
      <Label right={<span className="rc-muted rc-small">{s.merges.length}</span>}>Merges</Label>
      <ul className="rc-files">{s.merges.map((m, i) => <li key={i}><b className="ui-mono">{m.task_id}</b> <span className="ui-mono rc-muted">{m.files.join(", ") || "no files"}</span></li>)}</ul>
    </section>
  );
}

export function InterfaceList({ items }: { items: { name: string; kind: string; signature: string; owner: string; users?: string[]; notes: string }[] }) {
  if (!items.length) return <p className="rc-muted rc-small">No shared interfaces.</p>;
  return (
    <ul className="rc-ifaces">
      {items.map((x) => (
        <li key={x.name}>
          <div className="rc-row-meta">
            <b className="ui-mono">{x.name}</b><span className="rc-muted">{x.kind}</span>
            <span className="rc-spacer" />
            <span className="rc-small rc-muted">owner <span className="ui-mono">{x.owner}</span>{x.users?.length ? <> → <span className="ui-mono">{x.users.join(", ")}</span></> : null}</span>
          </div>
          {x.signature && <code className="rc-code-inline">{x.signature}</code>}
          {x.notes && <div className="rc-small rc-muted">{x.notes}</div>}
        </li>
      ))}
    </ul>
  );
}

function Lanes({ unit }: { unit: Unit }) {
  const lanes = unit.lanes ?? [];
  if (!lanes.length) return null;
  const t = (s: string | null, fallback: string) => Date.parse(s ?? fallback);
  const start = Math.min(...lanes.map((l) => Date.parse(l.start)));
  const span = Math.max(1, ...lanes.map((l) => t(l.end, l.start) - start));
  const workers = [...new Set(lanes.map((l) => l.worker))].sort();
  return (
    <section className="rc-subcard" aria-label="Worker lanes">
      <header className="rc-card-head">
        <h4 className="rc-card-title">Worker lanes</h4>
        <span className="rc-muted rc-small ui-mono">{lanes.length} attempts · {(span / 1000).toFixed(1)}s</span>
      </header>
      <div className="rc-lanes">
        {workers.map((w) => (
          <div className="rc-lane" key={w}>
            <span className="ui-mono rc-small">{w}</span>
            <div className="rc-lane-track">
              {lanes.filter((l) => l.worker === w).map((l, i) => {
                const left = (100 * (Date.parse(l.start) - start)) / span;
                const width = Math.max(1.5, (100 * (t(l.end, l.start) - Date.parse(l.start))) / span);
                const blocked = unit.s2?.ownership_blocks.some((b) => b.task_id === l.task_id && b.worker === w);
                const tone = blocked || l.status === "failed" ? "err" : l.status === "done" ? "ok" : l.status === "running" ? "live" : "neutral";
                return (
                  <span key={i} className={`rc-lane-bar ui-tone-${tone}`} style={{ left: `${left}%`, width: `${width}%` }}
                    title={`${l.task_id} · ${l.kind} · ${l.status} · ${((t(l.end, l.start) - Date.parse(l.start)) / 1000).toFixed(1)}s`}>
                    {width > 14 && <span className="ui-mono">{l.task_id}{l.kind !== "task" ? ` ${l.kind}` : ""}</span>}
                  </span>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
