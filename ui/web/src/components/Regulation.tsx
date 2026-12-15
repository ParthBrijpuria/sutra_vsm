import { useState } from "react";
import type { Organization, Unit, VsmEvent } from "../api";
import { StatusBadge } from "./common";
import { regulationTypes } from "../lib/timeline";
import { Restructuring } from "./Restructuring";

type Data = VsmEvent["data"];
type Candidate = NonNullable<Organization["decision"]>["candidates"][number];
const label = (value: string) => value.replaceAll("_", " ");
const money = (value: number) => "$" + value.toFixed(4);
const describe = (value: unknown) => typeof value === "string" ? value : JSON.stringify(value);

function OrgTree({ unit, events }: { unit: Unit; events: VsmEvent[] }) {
  const root = unit.unit_id;
  const nodes = new Map<string, Data>([[root, { unit_id: root, depth: 0, title: "Root" }]]);
  const decisions = new Map<string, Data>();
  const status = new Map<string, string>();
  const carved = new Map<string, number>();
  const spent = new Map<string, number>();
  const ledger = new Map<string, number>();
  for (const e of events) {
    const d = e.data ?? {};
    const id = d.unit_id ?? e.unit_id;
    switch (e.type) {
      case "unit_created": nodes.set(id, d); status.set(id, "running"); break;
      case "orggraph_version":
        for (const row of d.orggraph?.units ?? []) status.set(row.unit_id, row.status);
        break;
      case "unfold_decision": decisions.set(id, d); break;
      case "unit_finished":
      case "unit_status":
      case "child_report": status.set(id, d.status); break;
      case "budget_carved": carved.set(id, (carved.get(id) ?? 0) + d.usd); break;
      case "budget_returned": spent.set(id, (spent.get(id) ?? 0) + d.spent); break;
    }
    // A returned carve updates the emitting parent's ledger, not the child's.
    if (e.unit_id && d.ledger?.spent_usd != null) ledger.set(e.unit_id, d.ledger.spent_usd);
  }
  status.set(root, unit.status);
  const units = [...nodes.values()];
  function branch(node: Data) {
    const id: string = node.unit_id;
    const decision = decisions.get(id);
    const candidates: Candidate[] = decision?.candidates ?? [];
    const children = units.filter(u => (u.parent_unit_id ?? u.path?.at(-2)) === id);
    const cost = id === root ? unit.report?.spend.spent_usd ?? ledger.get(id) ?? unit.spent_usd
      : spent.get(id) ?? ledger.get(id);
    const budget = id === root ? unit.budget.budget_usd : carved.get(id);
    return <li key={id}>
      <div className="reg-node">
        <header>
          <b>{node.title}</b><code>{id}</code><span className="muted">Depth {node.depth}</span>
          <StatusBadge status={status.get(id) ?? "running"} />
          <span className="reg-cost">{id === root ? "Budget" : "Carved"} {budget == null ? "—" : money(budget)}
            {" · "}Spent {cost == null ? "—" : money(cost)}</span>
        </header>
        {decision ? <div><small>{decision.chosen}</small> · {decision.reason}</div> : "Awaiting decision"}
        {candidates.map(c => c.rules.filter(r => !r.passed).map(r =>
          <div key={c.name + r.rule}><span className="fail">{c.name} failed · {r.rule}</span> · {r.detail}</div>))}
      </div>
      {!!children.length && <ul>{children.map(branch)}</ul>}
    </li>;
  }
  return <article className="unit-card">
    <h2>Organization tree <small>{nodes.size} {nodes.size === 1 ? "unit" : "units"}</small></h2>
    <ul className="reg-tree">{branch(nodes.get(root)!)}</ul>
  </article>;
}

function Alarms({ events }: { events: VsmEvent[] }) {
  const alarms = new Map<string, Record<string, Data>>();
  for (const { type, data } of events) {
    const id = data.alarm_id;
    if (id) alarms.set(id, { ...alarms.get(id), [type]: data });
  }
  const suppressed = [...alarms.values()].filter(a => a.alarm_raised?.suppressed).length;
  return <article className="unit-card">
    <h2>Alarms <small>{alarms.size} raised · {suppressed} suppressed</small></h2>
    {!alarms.size && <span className="muted">No alarms raised</span>}
    {[...alarms].map(([id, { alarm_raised: a, alarm_routed: route, alarm_resolved: result }]) =>
      <section className="reg-row" key={id}>
        <header><b>{label(a?.type ?? "Alarm")}</b><code>{id} · {a?.unit_id}</code>
          <span className={result ? "pass" : a?.suppressed ? "muted" : "fail"}>
            {a?.suppressed ? "Suppressed · rate limit" : result ? "Resolved" : route ? "Routed" : "Raised"}
          </span>
        </header>
        <div>Raised by {a?.source} · {a?.text}</div>
        {route && <div>Routed to {route.to_unit} · Level {route.level ?? "human"}
          <details><summary>Routing rule</summary><code>{describe(route.rule)}</code></details></div>}
        {result && <div>Resolved by {result.by} · {result.action}</div>}
      </section>)}
  </article>;
}

function Decisions({ events }: { events: VsmEvent[] }) {
  const steps = events.filter(e => e.type.startsWith("s4_") || e.type === "s5_decision");
  return <article className="unit-card">
    <h2><small>S4 / S5</small> Proposals and decisions</h2>
    {!steps.length && <span className="muted">No proposals or decisions</span>}
    {steps.map(({ type, seq, data: d }) => <section className="reg-row" key={seq}>
      <header><small>#{seq}</small><code>{d.unit_id}</code>
        {type === "s4_triggered" ? <b>S4 triggered · {label(d.trigger)}</b> :
          type === "s4_proposal" ? <b>S4 proposal {d.n} · {label(d.action)}</b> :
          <b>S5 · {d.subject} · <span className={d.decision === "accept" ? "pass" : "fail"}>
            {d.decision === "human" ? "Sent to human" : d.decision}</span></b>}
      </header>
      {type === "s4_proposal" && <div>{d.why} · {describe(d.details)}</div>}
      {type === "s5_decision" && <div>Rule · <code>{describe(d.rule)}</code> · {describe(d.detail)}</div>}
    </section>)}
  </article>;
}

function Functions({ tables }: { tables: Data[] }) {
  const [version, select] = useState("");
  const table = tables.find(t => String(t.version) === version) ?? tables.at(-1)!;
  const rows: Data[] = table.rows;
  const columns = [...new Set(rows.flatMap(row => Object.keys(row)))].filter(k => !["unit_id", "depth", "parent"].includes(k));
  return <article className="unit-card">
    <header><h2>Functions table</h2>
      <select aria-label="Functions table version" value={version} onChange={e => select(e.target.value)}>
        <option value="">Latest · v{tables.at(-1)!.version}</option>
        {tables.map(t => <option key={t.version} value={t.version}>v{t.version}</option>)}
      </select>
    </header>
    <div className="org-scroll"><table className="reg-rights">
      <thead><tr><th>Unit</th>{columns.map(k => <th key={k}>{label(k)}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.unit_id}><th scope="row">{row.unit_id}</th>
        {columns.map(k => <td key={k} className={row[k] === "decide" ? "pass" : row[k] === "never" ? "muted" : "org-progress"}>
          {Array.isArray(row[k]) ? row[k].map(item => item?.text ? `${item.right} · ${item.text}` : describe(item)).join(", ") || "—" : row[k] ?? "—"}</td>)}
      </tr>)}</tbody>
    </table></div>
  </article>;
}

function Context({ samples }: { samples: VsmEvent[] }) {
  const parents = [...new Set(samples.map(e => e.data.unit_id))];
  const peak = Math.max(1, ...samples.map(e => e.data.tokens_in ?? e.data.prompt_tokens));
  const top = Math.ceil(peak / 100) * 100;
  const first = samples[0].seq, last = samples.at(-1)!.seq;
  return <article className="unit-card">
    <h2>Parent context</h2>
    <p className="muted">Input tokens by event · Prompt estimate when engine usage is unavailable</p>
    <div className="org-grid">{parents.map(id => {
      const series = samples.filter(e => e.data.unit_id === id);
      const points = series.map(({ seq, data: d }) => {
        const tokens = d.tokens_in ?? d.prompt_tokens;
        return { seq, d, tokens, x: 42 + 248 * (seq - first) / Math.max(1, last - first), y: 105 - 88 * tokens / top };
      });
      return <section key={id}>
        <header><b>{id}</b><small>Depth {series[0].data.depth}</small></header>
        <svg viewBox="0 0 310 130" role="img" aria-label={id + " input tokens by event"}>
          {[0, 0.5, 1].map(f => <g key={f}>
            <text x="36" textAnchor="end" y={109 - f * 88}>{top * f}</text>
            <path d={"M42 " + (105 - f * 88) + "h248"} stroke="var(--line-2)" />
          </g>)}
          <polyline fill="none" stroke="var(--fg-muted)" strokeWidth="2" points={points.map(p => p.x + "," + p.y).join(" ")} />
          {points.map(p => <circle key={p.seq} cx={p.x} cy={p.y} r="3" fill="var(--fg-muted)">
            <title>#{p.seq} · {p.d.purpose} · {p.d.children} children · {p.tokens} tokens</title>
          </circle>)}
          <text x="42" y="122">#{first}</text>
          {first !== last && <text x="290" textAnchor="end" y="122">#{last}</text>}
        </svg>
        {points.length} calls · Peak {Math.max(...points.map(p => p.tokens))} tokens
      </section>;
    })}</div>
  </article>;
}

export function Regulation({ unit, events }: { unit: Unit; events: VsmEvent[] }) {
  const signals = events.filter(e => regulationTypes.has(e.type));
  if (!signals.length && !events.some(e => (e.type === "unit_created" && e.data.path) ||
    (e.type === "orggraph_version" && e.data?.op))) return null;
  const tables = signals.filter(e => e.type === "functions_table").map(e => e.data);
  const context = signals.filter(e => e.type === "parent_context");
  return <div className="org-view">
    <OrgTree unit={unit} events={events} />
    <Restructuring events={events} />
    <Alarms events={signals} />
    <Decisions events={signals} />
    {!!tables.length && <Functions tables={tables} />}
    {!!context.length && <Context samples={context} />}
  </div>;
}
