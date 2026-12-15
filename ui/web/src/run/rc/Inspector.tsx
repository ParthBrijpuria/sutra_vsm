// Organisation · unit inspector (DESIGN.md §4.4): Charter, TASCOI, Rights (functions table),
// Budget (carved / spent / returned), Audit (rounds, child report), Tasks (delegate) and Interfaces.
// Absorbs the inspector parts of v1 Unfold (child decisions, carve/return, spot checks) and UnitView.
import type { Charter, Organization, Unit, VsmEvent } from "../../api";
import { diffEntries } from "../../lib/restructure";
import { checkText, decisionText, overText } from "../../lib/unfold";
import { runHref } from "../../lib/router";
import { Badge, Callout, Id, KeyValue, Meter, Money, StatusBadge, Tabs, Duration } from "../../ui";
import { choiceTag } from "../../lib/choice";
import {
  functionsTable, pauseState, RIGHTS, shortUnit, unitAttempts, unitBudget, unitMode, unitTitle, unitTrust, type UnitIndex,
} from "./model";
import { AuditView, CharterView, ChecksList, Disclosure, Items, Label, RemovedScope, ReportView } from "./parts";
import { InterfaceList, TasksPane } from "./Tasks";

export const PANES = ["charter", "tascoi", "rights", "budget", "audit", "tasks", "interfaces"] as const;
export type Pane = (typeof PANES)[number];
const PANE_LABELS: Record<Pane, string> = {
  charter: "Charter", tascoi: "TASCOI", rights: "Rights", budget: "Budget", audit: "Audit", tasks: "Tasks", interfaces: "Interfaces",
};

export function availablePanes(u: Unit): Pane[] {
  return PANES.filter((p) => p !== "tasks" || unitMode(u) === "delegate");
}

export function InspectorHeader({ idx, unit: u, events }: { idx: UnitIndex; unit: Unit; events: VsmEvent[] }) {
  const root = idx.root?.unit_id;
  const trust = unitTrust(idx, u.unit_id);
  const attempts = unitAttempts(idx, u.unit_id);
  const { paused, count } = pauseState(events);
  return (
    <div className="rc-insp-head">
      <div className="rc-insp-title">
        <span className="ui-mono rc-insp-id">{shortUnit(u.unit_id, root)}</span>
        <span className="rc-insp-name">{unitTitle(idx, u.unit_id)}</span>
      </div>
      <div className="rc-row-meta rc-wrap">
        <StatusBadge status={u.status === "running" ? null : u.status} />
        <Badge title="What this unit chose to do with its work">{choiceTag(unitMode(u))}</Badge>
        <Badge tone={trust === "low" ? "err" : "neutral"}>trust: {trust}</Badge>
        {paused.has(u.unit_id) && <Badge tone="warn" dot>Paused at checkpoint</Badge>}
        {!paused.has(u.unit_id) && !!count.get(u.unit_id) && <span className="rc-small rc-muted">paused {count.get(u.unit_id)}× · resumed</span>}
        {attempts > 1 && <span className="rc-small rc-muted">{attempts} attempts</span>}
        <span className="rc-spacer" />
        <Id value={u.unit_id} length={14} />
      </div>
    </div>
  );
}

export function InspectorTabs({ id, unit, pane, query }: { id: string; unit: Unit; pane: Pane; query: URLSearchParams }) {
  const base = Object.fromEntries(query.entries());
  return (
    <Tabs
      className="rc-insp-tabs"
      label="Unit details"
      current={pane}
      items={availablePanes(unit).map((p) => ({
        id: p, label: PANE_LABELS[p], href: runHref(id, "organisation", { ...base, unit: unit.unit_id, pane: p }),
        count: p === "tasks" ? Object.keys(unit.tasks ?? {}).length || null : null,
      }))}
    />
  );
}

export function InspectorBody({ idx, unit: u, pane, events, task, onTask }: {
  idx: UnitIndex; unit: Unit; pane: Pane; events: VsmEvent[]; task: string | null; onTask: (t: string | null) => void;
}) {
  switch (pane) {
    case "charter": return <CharterPane idx={idx} unit={u} events={events} />;
    case "tascoi": return <TascoiPane unit={u} />;
    case "rights": return <RightsPane unit={u} events={events} />;
    case "budget": return <BudgetPane idx={idx} unit={u} events={events} />;
    case "audit": return <AuditPane idx={idx} unit={u} events={events} />;
    case "tasks": return <TasksPane unit={u} selected={task} onSelect={onTask} />;
    case "interfaces": return <InterfacesPane idx={idx} unit={u} events={events} />;
  }
}

function CharterPane({ idx, unit: u, events }: { idx: UnitIndex; unit: Unit; events: VsmEvent[] }) {
  const g = idx.graph.get(u.unit_id);
  const s5 = events.filter((e) => e.type === "s5_decision" && e.data.subject === "charter" && e.data.unit_id === u.unit_id);
  return (
    <div className="rc-stack">
      {s5.map((e) => (
        <div key={e.seq} className="rc-row-meta rc-small">
          <Badge tone={e.data.decision === "accept" ? "ok" : "warn"} dot>S5 {e.data.decision}</Badge>
          <span className="rc-muted">{e.data.rule} · {e.data.detail}</span>
        </div>
      ))}
      {u.charter ? <CharterView charter={u.charter} showGoal /> : (
        <><Label>Goal</Label><p className="rc-p">{u.goal}</p><p className="rc-muted rc-small">The charter is written when the unit starts.</p></>
      )}
      {!!g?.owns?.length && (<div><Label>Owns</Label><ul className="rc-files">{g.owns.map((p) => <li key={p} className="ui-mono">{p}</li>)}</ul></div>)}
      {!!u.invented_scope.length && <RemovedScope items={u.invented_scope} />}
      {u.mismatches.map((m, i) => (
        <Callout key={i} tone="err" title={m.kind === "acceptance" ? "Hidden acceptance mismatch" : "Report mismatch"}>
          The worker said {String(m.claimed)}; the checks say {String(m.actual)}.
        </Callout>
      ))}
    </div>
  );
}

type Tascoi = Charter & { transformation?: string; customer?: string; for_whom?: string; actors?: string[]; suppliers?: string[]; owners?: string[]; interveners?: string[] };

function TascoiPane({ unit: u }: { unit: Unit }) {
  const c = u.charter as Tascoi | null;
  if (!c) return <p className="rc-muted">TASCOI is part of the charter, written when the unit starts.</p>;
  const list = (xs: string[] | undefined, open = false) =>
    !xs?.length ? <span className="rc-muted">–</span> : xs.length <= 3 ? <Items items={xs} /> : (
      <Disclosure summary={`${xs.length} items`} defaultOpen={open}><Items items={xs} /></Disclosure>
    );
  return (
    <div className="rc-stack">
      <p className="rc-muted rc-small">Who the unit is: what it transforms, for whom, with which inputs, and who may intervene.</p>
      <KeyValue
        className="rc-kv rc-kv-wide"
        items={[
          ["Transformation", c.transformation ?? c.deliverable],
          ["Actors", list(c.actors)],
          ["Suppliers", list(c.suppliers)],
          ["Customer", c.customer ?? c.for_whom ?? "–"],
          ["Owners", list(c.owners)],
          ["Interveners", list(c.interveners)],
        ]}
      />
    </div>
  );
}

function rightTone(r?: string) {
  return r === "decide" ? "ok" : r === "propose" ? "neutral" : r === "never" ? "err" : "neutral";
}

function RightsPane({ unit: u, events }: { unit: Unit; events: VsmEvent[] }) {
  const table = functionsTable(events);
  const row = table.rows.get(u.unit_id);
  const changes = events.filter((e) => e.type === "orggraph_version" && e.data.diff?.changed?.[u.unit_id]?.rights);
  const dr = u.charter?.decision_rights ?? {};
  return (
    <div className="rc-stack">
      {row ? (
        <div>
          <Label right={<span className="rc-muted rc-small ui-mono">functions table v{table.version}</span>}>Rights by function</Label>
          <table className="rc-table" aria-label="Functions table">
            <tbody>
              {RIGHTS.map((f) => (
                <tr key={f}>
                  <td>{f.replaceAll("_", " ")}</td>
                  <td className="rc-num"><Badge tone={rightTone(row[f])}>{row[f] ?? "–"}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
          {!!row.unmapped?.length && (
            <Disclosure summary="Other rights from the charter" meta={row.unmapped.length}>
              <ul className="rc-items">{row.unmapped.map((x, i) => <li key={i}><Badge tone={rightTone(x.right)}>{x.right}</Badge> {x.text}</li>)}</ul>
            </Disclosure>
          )}
        </div>
      ) : <p className="rc-muted rc-small">No functions table for this run (Stage 4 and later write one per unit).</p>}
      {changes.map((e) => (
        <Callout key={e.seq} tone="info" title={`Rights changed at v${e.data.version} · ${String(e.data.op).replaceAll("_", " ")}`}>
          {diffEntries(e.data.diff).filter((d) => d.kind === "field" && d.unit === u.unit_id).map((d, i) => d.kind === "field" &&
            <div key={i} className="rc-small ui-mono"><del className="rc-del">{d.before}</del> → <ins className="rc-ins">{d.after}</ins></div>)}
          {e.data.reason && <div className="rc-small">{e.data.reason}</div>}
        </Callout>
      ))}
      {Object.entries(dr).map(([k, v]) => (
        <div key={k}><Label>{k.replaceAll("_", " ")}</Label><Items items={v} /></div>
      ))}
    </div>
  );
}

function BudgetPane({ idx, unit: u, events }: { idx: UnitIndex; unit: Unit; events: VsmEvent[] }) {
  const b = unitBudget(idx, u);
  const parent = idx.parent.get(u.unit_id);
  const carves = events.filter((e) => e.type === "budget_carved" && e.data.unit_id === u.unit_id);
  const returns = events.filter((e) => e.type === "budget_returned" && e.data.unit_id === u.unit_id);
  const over = events.filter((e) => e.type === "over_carve" && e.data.unit_id === u.unit_id);
  const reneg = (parent?.org?.renegotiations ?? []).filter((r) => r.unit_id === u.unit_id);
  return (
    <div className="rc-stack">
      <div className="rc-budget">
        <Meter value={b.spent} max={b.carved} width="100%" />
        <div className="rc-budget-grid">
          <div><Label>{parent ? "Carved" : "Budget"}</Label><Money value={b.carved} /></div>
          <div><Label>Spent</Label><Money value={b.spent} /></div>
          <div><Label>Returned</Label>{b.returned == null ? <span className="rc-muted">–</span> : <Money value={b.returned} className={b.returned < 0 ? "rc-tone-err" : undefined} />}</div>
        </div>
      </div>
      <KeyValue className="rc-kv" items={[
        ["Turns", <span className="ui-mono">{b.turns.spent ?? "–"} / {b.turns.budget ?? "–"}</span>],
        ["Time", <span className="ui-inline"><Duration seconds={b.seconds.spent} /> <span className="rc-muted">/</span> <Duration seconds={b.seconds.budget} /></span>],
        !!u.report?.spend?.unknown_cost_calls && ["Unknown cost", `${u.report.spend.unknown_cost_calls} calls`],
      ]} />
      {!!carves.length && (
        <div><Label>Carved by the parent</Label>
          {carves.map((e) => <div key={e.seq} className="rc-small">Attempt {e.data.attempt ?? 1} · <Money value={e.data.usd} /> · <span className="ui-mono">{e.data.turns} turns</span></div>)}
        </div>
      )}
      {returns.map((e) => (
        <div key={e.seq} className={"rc-small" + (e.data.over_usd > 0 || e.data.returned < 0 ? " rc-tone-err" : "")}>
          Returned to the parent · <Money value={e.data.returned} />{e.data.over_usd > 0 && <> · overspent <Money value={e.data.over_usd} /></>}
        </div>
      ))}
      {over.map((e) => <Callout key={e.seq} tone="err">{overText(e.data)}</Callout>)}
      {reneg.map((r, i) => (
        <div key={i} className="rc-small"><Badge>Renegotiation · {r.action}</Badge> {r.usd != null && <Money value={r.usd} />} <span className="rc-muted">{[r.source, r.reason].filter(Boolean).join(" · ")}</span></div>
      ))}
      {!!u.ledger?.length && (
        <Disclosure summary="Spend by call" meta={u.ledger.length}>
          <table className="rc-table" aria-label="Spend by call">
            <thead><tr><th>#</th><th>Purpose</th><th className="rc-num">Cumulative</th><th className="rc-num">Elapsed</th></tr></thead>
            <tbody>{u.ledger.map((l, i) => (
              <tr key={l.call_id}><td className="ui-mono">{i + 1}</td><td>{l.purpose}</td><td className="rc-num"><Money value={l.spent_usd} /></td><td className="rc-num"><Duration seconds={l.elapsed_s} /></td></tr>
            ))}</tbody>
          </table>
        </Disclosure>
      )}
    </div>
  );
}

function AuditPane({ idx, unit: u, events }: { idx: UnitIndex; unit: Unit; events: VsmEvent[] }) {
  const parent = idx.parent.get(u.unit_id);
  const decisions = events.filter((e) => e.type === "child_decision" && e.data.unit_id === u.unit_id);
  const spots = (parent?.org?.spot_checks ?? []).filter((s) => s.unit_id === u.unit_id);
  const spotEvents = events.filter((e) => e.type === "spot_check" && e.data.unit_id === u.unit_id);
  const childReports = events.filter((e) => e.type === "child_report" && e.data.unit_id === u.unit_id);
  const report = u.status === "running" ? null : u.report;
  return (
    <div className="rc-stack">
      <AuditView unit={u} />
      {!!spots.length && (
        <div><Label>Spot checks by the parent</Label>
          {spots.map((s, i) => (
            <div key={i} className="rc-spot">
              <div className="rc-row-meta"><Badge tone={s.passed ? "ok" : "err"} dot>{s.passed ? "Pass" : "Mismatch"}</Badge><span className="rc-small rc-muted">claimed {s.claimed}</span></div>
              <div className="rc-small">{checkText(spotEvents[i]?.data ?? s)}</div>
              {s.detail && <div className="rc-small rc-muted">{s.detail}</div>}
            </div>
          ))}
        </div>
      )}
      {decisions.map((e) => (
        <Callout key={e.seq} tone="warn" title={decisionText(e.data)}>{e.data.reason}</Callout>
      ))}
      {childReports.length > 1 && (
        <div><Label>Attempts reported to the parent</Label>
          {childReports.map((e, i) => <div key={e.seq} className="rc-small">Attempt {i + 1} · <StatusBadge status={e.data.status} /> {e.data.detail}</div>)}
        </div>
      )}
      <div>
        <Label>{parent ? "Child report" : "Report"}</Label>
        {report ? <ReportView report={report} /> : <p className="rc-muted rc-small">The report appears when the unit finishes.</p>}
      </div>
      {!!u.guard_blocks.length && u.guard_blocks.map((g) => <Callout key={g.seq} tone="err" title={`Blocked by S3 · ${g.kind}`}>{g.reason}</Callout>)}
      {!!u.checks.length && !u.verdicts.length && <ChecksList checks={u.checks} />}
    </div>
  );
}

export function RegistryView({ registry: r, events, root }: { registry: Organization["registry"]; events: VsmEvent[]; root?: string }) {
  const pushed = events.filter((e) => e.type === "interface_notified" && e.data.pushed?.length);
  return (
    <div className="rc-stack-sm">
      <InterfaceList items={r.interfaces.map((x) => ({ ...x, owner: shortUnit(x.owner, root) || x.owner, users: x.users.map((y) => shortUnit(y, root)) }))} />
      {pushed.map((e) => (
        <div key={e.seq} className="rc-small rc-muted">{e.data.interface} v{e.data.version} · pushed to running {e.data.pushed.map((x: string) => shortUnit(x, root)).join(", ")}</div>
      ))}
      <Disclosure summary="Version history" meta={r.history.length}>
        <ol className="rc-items">{r.history.map((h) => <li key={h.version}><span className="ui-mono">v{h.version}</span> · {h.reason}</li>)}</ol>
      </Disclosure>
      <Disclosure summary="Proposals" meta={r.proposals.length}>
        {r.proposals.length ? r.proposals.map((p, i) => (
          <div key={i} className="rc-prop">
            <div className="rc-row-meta">
              <Badge tone={p.accept == null ? "warn" : p.accept ? "ok" : "err"} dot>{p.accept == null ? "Pending" : p.accept ? "Accepted" : "Refused"}</Badge>
              <span className="ui-mono">{p.interface}</span><span className="rc-muted">from {shortUnit(p.unit_id, root)}</span>
            </div>
            <div className="rc-small">{typeof p.proposal === "string" ? p.proposal : [p.proposal.change, p.proposal.why].filter(Boolean).join(" · ")}</div>
            {p.reason && <div className="rc-small rc-muted">{p.reason}</div>}
          </div>
        )) : <p className="rc-muted rc-small">None.</p>}
      </Disclosure>
      <Disclosure summary="Notified" meta={r.notified.length}>
        {r.notified.length ? r.notified.map((n, i) => (
          <div key={i} className="rc-small">{n.interface} v{n.version} · {n.units.map((x) => shortUnit(x, root)).join(", ") || "nobody"}</div>
        )) : <p className="rc-muted rc-small">None.</p>}
      </Disclosure>
    </div>
  );
}

function InterfacesPane({ idx, unit: u, events }: { idx: UnitIndex; unit: Unit; events: VsmEvent[] }) {
  const root = idx.root?.unit_id;
  if (u.org?.registry) {
    return (
      <div className="rc-stack">
        <Label right={<span className="rc-muted rc-small ui-mono">registry v{u.org.registry.version}</span>}>Interfaces between its children</Label>
        <RegistryView registry={u.org.registry} events={events} root={root} />
      </div>
    );
  }
  const parent = idx.parent.get(u.unit_id);
  const reg = parent?.org?.registry;
  const mine = reg?.interfaces.filter((x) => x.owner === u.unit_id || x.users.includes(u.unit_id)) ?? [];
  return (
    <div className="rc-stack">
      {u.s2 && (<div><Label right={<span className="rc-muted rc-small ui-mono">v{u.s2.interfaces_version}</span>}>Between its tasks (S2)</Label><InterfaceList items={u.s2.interfaces} /></div>)}
      {reg && (
        <div>
          <Label right={<span className="rc-muted rc-small ui-mono">registry v{reg.version}</span>}>With its siblings</Label>
          <InterfaceList items={mine.map((x) => ({ ...x, owner: shortUnit(x.owner, root), users: x.users.map((y) => shortUnit(y, root)) }))} />
        </div>
      )}
      {!u.s2 && !reg && <p className="rc-muted">No shared interfaces: a single unit owns the whole job.</p>}
    </div>
  );
}
