import type { VsmEvent } from "../api";
import { decisionStep, describe, label, traceChanges } from "../lib/restructure";

type Diff = {
  added: string[];
  removed: string[];
  changed: Record<string, Record<string, [unknown, unknown]>>;
  channels_added: string[][];
  channels_removed: string[][];
};

function Changes({ diff }: { diff: Partial<Diff> }) {
  const { added = [], removed = [], changed = {}, channels_added = [], channels_removed = [] } = diff;
  const fields = Object.entries(changed).flatMap(([unit, changes]) =>
    Object.entries(changes).map(([field, [before, after]]) =>
      <div key={unit + ":" + field}><code>{unit}</code> · {label(field)} · <del>{describe(before)}</del> to <ins>{describe(after)}</ins></div>));
  const count = fields.length + added.length + removed.length + channels_added.length + channels_removed.length;
  if (!count) return <span className="muted">No unit or channel changes</span>;
  return <details>
    <summary>View diff · {count} {count === 1 ? "change" : "changes"}</summary>
    {!!added.length && <div className="pass">Added units · {added.join(", ")}</div>}
    {!!removed.length && <div className="fail">Removed units · {removed.join(", ")}</div>}
    {fields}
    {(["added", "removed"] as const).map(action =>
      (action === "added" ? channels_added : channels_removed).map(([from, to, kind]) =>
        <div key={[action, from, to, kind].join(":")}>Channel {action} · {from} to {to} · {kind}</div>))}
  </details>;
}

export function Restructuring({ events }: { events: VsmEvent[] }) {
  const { versions, reverted, health, triggers, chains } = traceChanges(events);
  return <>
    {!!versions.length && <article className="unit-card">
      <h2>Org-graph timeline <small>{versions.length} structural {versions.length === 1 ? "version" : "versions"}</small></h2>
      {versions.map(({ seq, data: d = {} }) => <section key={seq} className="reg-row">
        <header><small>#{seq}</small><b>{d.version != null && `v${d.version} · `}{label(d.op)}</b>
          {d.parent_version != null && <span className="muted">From v{d.parent_version}</span>}
          {reverted.has(d.version) && <strong className="fail">Rolled back</strong>}
        </header>
        <div>{d.reason}{d.approved_by && <> · Approved by {d.approved_by}</>}</div>
        {d.diff && <Changes diff={d.diff} />}
      </section>)}
    </article>}
    {!!health.size && <article className="unit-card">
      <h2>Unit health <small>By event</small></h2>
      {[...health].map(([id, samples]) => <section className="reg-row" key={id}>
        <header><code>{id}</code></header>
        <div className="org-scroll"><table className="reg-health" aria-label={id + " health signals"}>
          <thead><tr><th>Event</th><th>Signal</th><th>Value</th><th>Threshold</th><th>Window</th><th>Diagnosis</th></tr></thead>
          <tbody>{samples.map(({ seq, data: d = {} }) => <tr key={seq}>
            <th scope="row">#{seq}</th>
            <td><details><summary>{label(d.signal)}</summary>Evidence · {describe(d.evidence)}</details></td>
            <td>{describe(d.value)}</td><td>{describe(d.threshold)}</td><td title={describe(d.window)}>{d.window?.seconds != null ? `${d.window.seconds} s` : describe(d.window)}</td>
            <td>{triggers.has(seq) ? <b className="org-progress">Triggered #{triggers.get(seq)}</b> : "—"}</td>
          </tr>)}</tbody>
        </table></div>
      </section>)}
    </article>}
    {!!chains.length && <article className="unit-card">
      <h2>Decision chains</h2>
      {chains.map(({ steps, outcome }) => <section className="reg-row" key={steps[0].seq}>
        <header><b className={outcome === "Applied" ? "pass" : ["Refused", "Rolled back"].includes(outcome) ? "fail" : ""}>{outcome}</b></header>
        <ol className="reg-chain">{steps.map(e => <li key={e.seq}>
          <small>#{e.seq}</small><b>{label(e.type).replace("restructure ", "")}</b><span>{decisionStep(e)}</span>
        </li>)}</ol>
      </section>)}
    </article>}
  </>;
}
