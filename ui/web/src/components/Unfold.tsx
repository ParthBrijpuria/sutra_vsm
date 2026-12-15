import { useState, type ReactNode } from "react";
import { Background, Handle, MarkerType, Position, ReactFlow, type BuiltInEdge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { Commitment, Organization, OrganizationLoad, Unit, VsmEvent } from "../api";
import { checkText, decisionText, fixText, overText, triggerText } from "../lib/unfold";
import { StatusBadge } from "./common";

const money = (n: number) => (n < 0 ? "−" : "") + "$" + Math.abs(n).toFixed(4);
const pct = (n: number) => +(100 * n).toFixed(1) + "%";
const short = (id: string) => id.split(".").at(-1);
const label = (key: string) => key.replaceAll("_", " ");

type Card = Node<{ body: ReactNode; root?: boolean }, "card">;

function OrgCard({ data }: NodeProps<Card>) {
  return <div className="org-node">
    {data.root ? <Handle type="source" position={Position.Bottom} /> : <>
      <Handle type="target" position={Position.Top} />
      <Handle type="source" id="out" position={Position.Bottom} style={{left: "58%"}} />
      <Handle type="target" id="in" position={Position.Bottom} style={{left: "42%"}} />
    </>}
    {data.body}
  </div>;
}
const nodeTypes = { card: OrgCard };

type Props = { unit: Unit; org: Organization; events: VsmEvent[]; inspect: (unit: Unit) => ReactNode };

function Tree({ unit, org, events, inspect }: Props) {
  const [selected, select] = useState<string>();
  const child = unit.children?.find(c => c.unit_id === selected);
  const graph = org.orggraph;
  if (!graph) return <p>Waiting for the organization graph…</p>;
  const kids = graph.units.filter(c => c.parent === unit.unit_id);
  const width = Math.max(1, kids.length) * 370 - 100;
  const fixes = events.filter(e => e.type === "parent_fix" && e.unit_id === unit.unit_id);
  const offset = fixes.length ? 100 : 0;
  const nodes: Card[] = [{
    id: unit.unit_id, type: "card", position: { x: (width - 270) / 2, y: 14 },
    data: { root: true, body: <><header><b>Root · {unit.unit_id}</b><StatusBadge status={unit.status} /></header>
      {!!fixes.length && <div className="org-fixes nowheel nodrag">
        {fixes.map(e => <div key={e.seq}>{fixText(e.data)}</div>)}
      </div>}</> },
  }];
  kids.forEach((c, i) => {
    const id = c.unit_id, totals = org.children[id];
    const attempts = totals?.attempts || c.attempts;
    const low = c.trust === "low" || totals?.trust === "low";
    const returns = events.filter(e => e.type === "budget_returned" && e.data.unit_id === id);
    nodes.push({ id, type: "card", position: { x: i * 370, y: 116 + offset }, data: { body:
      <button className="nodrag" aria-expanded={selected === id} onClick={() => select(id === selected ? undefined : id)}>
        <header><b>{short(id)} · {c.title}</b><StatusBadge status={c.status === "absorbed" ? c.status : totals?.status ?? c.status} /></header>
        <span className={low ? "fail" : "muted"}>{low ? "Low" : "Normal"} trust</span> · {attempts} attempt{attempts === 1 ? "" : "s"}
        {c.done_checks && <div>Done checks · {c.done_checks.join(", ") || "none"}</div>}
        <code className="nowheel">{c.owns.join("\n")}</code>
        {totals && <div className="org-money">
          <span>Carved<b>{money(totals.carved_usd)}</b></span>
          <span>Spent<b>{money(totals.spent_usd)}</b></span>
          <span className={totals.returned_usd < 0 ? "fail" : ""}>Returned<b>{money(totals.returned_usd)}</b></span>
        </div>}
        {returns.map(({ data }, j) => data.over_usd > 0 ?
          <strong key={j} className="fail">Attempt {j + 1} overspent · {money(data.over_usd)}</strong> : data.returned < 0 &&
          <strong key={j} className="fail">Attempt {j + 1} overspent · returned {money(data.returned)}</strong>)}
        <small>{selected === id ? "Close inspector" : "Inspect unit"}</small>
      </button> } });
  });
  const edges: BuiltInEdge[] = kids.map(c => ({ id: c.unit_id, source: unit.unit_id, target: c.unit_id, type: "smoothstep" }));
  const channels = graph.channels.filter(c => c.kind.startsWith("interface:"));
  channels.forEach(({ from, to, kind }, i) => {
    edges.push({ id: "interface-" + i, source: from, target: to, type: "smoothstep",
      sourceHandle: "out", targetHandle: "in", pathOptions: { offset: 25 + i * 26 },
      label: kind.slice(10), labelBgStyle: { fill: "var(--panel)" }, labelStyle: { fill: "var(--fg-muted)" },
      style: { stroke: "var(--fg-muted)" }, markerEnd: { type: MarkerType.ArrowClosed, color: "var(--fg-muted)" } });
  });
  return <>
    <div className="org-scroll"><div style={{ width: width + 24, height: 440 + offset + channels.length * 26, margin: "auto" }}>
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} defaultViewport={{ x: 12, y: 0, zoom: 1 }}
        nodesConnectable={false} nodesDraggable={false} elementsSelectable={false} panOnDrag={false}
        zoomOnScroll={false} zoomOnPinch={false} zoomOnDoubleClick={false} preventScrolling={false}>
        <Background />
      </ReactFlow>
    </div></div>
    {selected && <section className="org-inspector" key={selected}>
      <header><b>{short(selected)} · {org.children[selected]?.title}</b><button onClick={() => select(undefined)}>Close</button></header>
      {events.filter(e => e.type === "child_decision" && e.data.unit_id === selected).map(e =>
        <p key={e.seq}><b>{decisionText(e.data)}</b><br/>{e.data.reason}</p>)}
      {child ? inspect(child) : "Waiting for child charter…"}
    </section>}
  </>;
}

function Decision({ decision: d }: { decision: NonNullable<Organization["decision"]> }) {
  const inputs = d.inputs;
  return <article className="unit-card">
    <h2><small>S3</small> Unfold decision</h2>
    <p>Requested {d.requested} · {d.reason}</p>
    <p className="muted">Delegate context {inputs.projected_delegate_context} / {inputs.breaking_context} token breaking point
      · {inputs.est_tasks} estimated tasks · Calibration runs {inputs.calibration_runs?.join(", ") || "none"}</p>
    <div className="org-grid org-candidates">
      {d.candidates.map((c, i) => <section key={i} className={c.chosen ? "chosen" : ""}>
        <header><b>{c.name}</b>{c.chosen && <small>Chosen</small>}</header>
        <header><span className={c.passed ? "pass" : "fail"}>{c.passed ? "Passed" : "Failed"}</span><b>Net {c.net?.toFixed(2) ?? "—"}</b></header>
        {c.children.map(k => <div key={k.cid}>{k.cid} · {k.title} · {k.activities.join(", ")}</div>)}
        {Object.entries(c.terms).map(([key, value]) => <header key={key}><span className="muted">{label(key)}</span>{value}</header>)}
        <details><summary>Rules · {c.rules.filter(r => r.passed).length}/{c.rules.length} passed</summary>
          {c.rules.map((r, j) => <p key={j}><b className={r.passed ? "pass" : "fail"}>{r.passed ? "Pass" : "Fail"}</b> {r.rule}
            {r.hard && <small className="org-limit">Hard limit</small>}<br/><span className="muted">{r.detail}</span></p>)}
        </details>
      </section>)}
    </div>
  </article>;
}

function Activities({ org }: { org: Organization }) {
  return <article className="unit-card">
    <h2><small>S4</small> Activities and drivers</h2>
    <div className="org-scroll"><table>
      <thead><tr><th>Activity / source</th><th>Outputs</th><th>Done checks</th><th>Dependencies</th><th>Uncertainty</th><th>Drivers / source</th></tr></thead>
      <tbody>{org.activities?.map(a => {
        const d = org.drivers?.drivers.find(row => row.id === a.id);
        return <tr key={a.id}>
          <td><b>{a.id} · {a.name}</b><div className="muted">{a.source_trace}</div></td>
          <td>{a.outputs.map(path => <div key={path}>{path}</div>)}</td><td>{a.done_checks.join(", ")}</td>
          <td>{a.depends_on.join(", ") || "None"}</td><td>{a.uncertainty}</td>
          <td>{d && Object.entries(d.labels).map(([key, value]) => <div key={key}>
            {label(key)} · <b>{value}</b> <small>{d.label_source[key]}</small>
          </div>)}</td>
        </tr>;
      })}</tbody>
    </table></div>
    <b>Coupling links · {org.drivers?.coupling.total ?? "pending"}</b>
    {org.drivers?.coupling.links?.map((link, i) => <div key={i}>{link.a} / {link.b} · {label(link.kind)} {link.paths?.join(", ")} {link.services?.join(", ")}</div>)}
  </article>;
}

function Registry({ registry: r, events }: { events: VsmEvent[]; registry: Organization["registry"] }) {
  return <article className="unit-card">
    <h2><small>S2</small> Interface registry · v{r.version}</h2>
    {r.interfaces.map(x => <p key={x.name}><b>{x.name}</b> · {x.kind} · {x.owner} → {x.users.join(", ")}
      <br/><code>{x.signature}</code> · {x.notes}</p>)}
    {!r.interfaces.length && <p>No interfaces registered.</p>}
    {events.filter(e => e.type === "interface_notified" && e.data.pushed?.length).map(({seq, data}) =>
      <p key={seq}>{data.interface} v{data.version} · Pushed to running {data.pushed.map(short).join(", ")}</p>)}
    <details><summary>Version history · {r.history.length}</summary>
      {r.history.map(h => <p key={h.version}>v{h.version} · {h.reason} · <time>{h.time}</time></p>)}
    </details>
    <details><summary>Proposals · {r.proposals.length} · Notifications · {r.notified.length}</summary>
      {r.proposals.map((p, i) => <p key={i}>{p.unit_id} · {p.interface} · {typeof p.proposal === "string" ? p.proposal : [p.proposal.change, p.proposal.why].join(" · ")} ·
        <b> {p.accept == null ? "Pending" : p.accept ? "Accepted" : "Rejected"}</b> {p.reason}</p>)}
      {r.notified.map((n, i) => <p key={i}>{n.interface} v{n.version} · Notified {n.units.join(", ") || "nobody"}</p>)}
    </details>
  </article>;
}


function Chart({ samples }: { samples: Commitment[] }) {
  const last = samples.at(-1);
  if (!last) return <p>Waiting for samples…</p>;
  const max = Math.max(1, ...samples.map(s => s.spend));
  const x = (s: Commitment) => 34 + 272 * s.t_s / (last.t_s || 1);
  const y = (value: number) => 104 - 90 * value / max;
  return <>
    <header><small>Progress {pct(last.progress)}</small><b className="org-spend">Spend {pct(last.spend)}</b></header>
    <svg viewBox="0 0 316 126" role="img" aria-label="Progress and budget spent over time">
      {[0, 1].map(v => <g key={v}>
        <text x="0" y={y(v) + 4}>{pct(v)}</text>
        <path d={"M34 " + y(v) + "h272"} stroke="var(--line-2)" />
      </g>)}
      <text x="34" y="122">0s</text><text x="306" y="122" textAnchor="end">{last.t_s}s</text>
      {(["progress", "spend"] as const).map(key => <g key={key} className={"org-" + key}>
        <polyline points={samples.map(s => x(s) + "," + y(s[key])).join(" ")} fill="none" stroke="currentColor" strokeWidth="2"/>
        {samples.map((s, i) => <circle key={i} cx={x(s)} cy={y(s[key])} r="3" fill="currentColor">
          <title>{s.t_s}s · {key} {pct(s[key])} · drift {pct(s.drift)}</title>
        </circle>)}
      </g>)}
    </svg>
    <details><summary className={last.drift > 0 ? "fail" : ""}>Drift {pct(last.drift)} · {samples.length} samples</summary>
      {samples.map((s, i) => <div key={i}>{s.t_s}s · {s.done}/{s.total} done · {pct(s.spend)} spent · <b className={s.drift > 0 ? "warn" : ""}>{pct(s.drift)} drift</b></div>)}
    </details>
  </>;
}

function Oversight({ org, load, events, root }: { org: Organization; load?: OrganizationLoad; events: VsmEvent[]; root: string }) {
  // The organization snapshot omits audit fields. Match repeated events in run order.
  const audit = (type: string, id?: string) => events.filter(e => e.type === type &&
    e.unit_id === root && (!id || e.data.unit_id === id)).map(e => e.data);
  const spots = audit("spot_check");
  const rounds = audit("integration_round");
  return <>
    <article className="unit-card">
      <h2><small>S3</small> Commitments</h2>
      <div className="org-grid">
        {Object.values(org.children).map(c => <section key={c.unit_id}>
          <b>{short(c.unit_id)} · {c.title}</b>
          <Chart samples={org.commitments[c.unit_id] ?? []} />
          {org.renegotiations.filter(r => r.unit_id === c.unit_id).map((r, i) =>
            <p key={i}><b>Renegotiation · {r.action}</b> {[r.usd == null ? null : money(r.usd), r.source, r.reason,
              triggerText(audit("renegotiation", c.unit_id)[i] ?? r)].filter(Boolean).join(" · ")}</p>)}
          {audit("over_carve", c.unit_id).map((d, i) => <p className="fail" key={i}>{overText(d)}</p>)}
        </section>)}
      </div>
    </article>
    <article className="unit-card">
      <h2><small>S3*</small> Spot checks and integration</h2>
      {org.spot_checks.map((s, i) => {
        const spot = spots[i]?.unit_id === s.unit_id ? spots[i] : s;
        return <p key={i}>Spot check · {short(s.unit_id)} · <b className={s.passed ? "pass" : "fail"}>{s.passed ? "Pass" : "MISMATCH"}</b>
        {" · "}<span className={"hollow" in spot && spot.hollow?.length ? "fail" : ""}>{checkText(spot)}</span>
        {" "}{s.detail} {s.tests?.join(", ")}</p>;
      })}
      {audit("parent_fix").map((d, i) => <section key={i}>
        <b>Root · {root}</b>
        <p>{fixText(d)}</p>
        <p className="muted">{(d.problems ?? []).join(" · ")}</p>
      </section>)}
      {org.integration.map(r => <section key={r.round}>
        <b>Integration round {r.round}</b>
        {(r.fix_units ?? []).map(f => {
          const paths = f.paths ?? rounds.find(d => d.round === r.round)?.fix_units?.find((u: {unit_id: string}) => u.unit_id === f.unit_id)?.paths;
          return <div key={f.unit_id}>Fix requested · {f.unit_id === root ? "Parent fix" : short(f.unit_id)}
            {paths && " · Allowed paths · " + paths.join(", ")} · {(f.problems ?? []).join(" · ")}</div>;
        })}
      </section>)}
      {Object.keys(org.children).map(id => events.filter(e => e.type === "child_report" && e.data.unit_id === id)
        .slice(1).map(({data}, i) => <p key={id + i}>{audit("child_decision", id).some(d => d.attempt === i + 1 && d.action === "retry") ? "Retry" : "Fix"} attempt {i + 2} · {short(id)} · <b className={data.status === "over_budget" ? "fail" : ""}>{data.status}</b> {data.detail}</p>))}
    </article>
    {load && <article className="unit-card">
      <h2>Management load</h2>
      <p>Management / work · {load.management_to_work ?? "—"} · Root peak {load.root_max_context_tokens} tokens · Projected delegate {load.projected_delegate_context}</p>
      <div className="org-scroll"><table>
        <thead><tr><th>Unit</th><th>Management tokens</th><th>Work tokens</th><th>Ratio</th><th>Peak context</th></tr></thead>
        <tbody>{Object.entries(load.units).map(([id, row]) => <tr key={id}><td>{id}</td><td>{row.management_tokens}</td>
          <td>{row.work_tokens}</td><td>{row.ratio ?? "—"}</td><td>{row.max_context_tokens}</td></tr>)}</tbody>
      </table></div>
    </article>}
  </>;
}

export function Unfold(props: Props) {
  const { org, unit, events } = props;
  const structure = unit.report?.structure;
  const trimmed = Object.entries(structure?.trimmed ?? {});
  return <div className="org-view">
    <article className="unit-card">
      <h2>Organization {org.orggraph && <small>v{org.orggraph.version}</small>}</h2>
      {!!structure?.absorbed?.length && <p>Absorbed by parent · {structure.absorbed.join(", ")}</p>}
      {trimmed.map(([id, checks]) => <p key={id}>Trimmed · {id} · Parent took over {checks.join(", ")}</p>)}
      <Tree {...props} />
    </article>
    {org.decision && <Decision decision={org.decision} />}
    <Activities org={org} />
    <Registry events={events} registry={org.registry} />
    <Oversight root={unit.unit_id} org={org} load={unit.report?.structure?.load} events={events} />
  </div>;
}
