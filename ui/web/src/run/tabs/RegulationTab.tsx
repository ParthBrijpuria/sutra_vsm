// Regulation tab (DESIGN.md §4.7): KPIs, alarms, health (units × the six signals, with evidence),
// load meter, commitments, spot checks, the functions table and org-graph versions. Everything is
// folded from events (so it updates live); the report's numbers win where they exist.
import { useMemo, useState, type ReactNode } from "react";
import { HeartPulse } from "lucide-react";
import type { Unit, VsmEvent } from "../../api";
import { decisionStep } from "../../lib/restructure";
import { checkText, overText, triggerText } from "../../lib/unfold";
import { stagOf, stagResolver, type STag as Tag } from "../../lib/stag";
import {
  Badge, EmptyState, KeyValue, Section, Select, Sheet, Stat, STag, Table, Tokens, Tooltip, type Column,
} from "../../ui";
import { EventDetail } from "../EventDetail";
import { eventAction, eventSummary, shortUnit } from "../lib/events";
import {
  commitments, computeLoad, decisionSeries, foldAlarms, functionTables, FUNCTION_SKIP, HEALTH_SIGNALS, healthMatrix, isOpen,
  mgmtRatio, normaliseSignal, orgVersions, parentContext, perMinute, versionDiff, type Alarm, type HealthRow, type OrgVersion,
} from "../lib/regulation";
import { Legend, MiniChart } from "../MiniChart";
import type { RunTabProps } from "../types";
import { Disclosure } from "../rc/parts";
import "../rc/rc.css";
import "./rd-regulation.css";

const pct = (n: number) => `${Math.round(n * 100)}%`;

/** Each panel's system: the tag of the event type it folds (lib/stag.ts, the one mapping). */
const PANEL_EVENT = {
  alarms: "alarm_raised", health: "health_signal", load: "load_sample", commitments: "commitment_sample",
  spot: "spot_check", functions: "functions_table", versions: "orggraph_version",
} as const;
export const PANEL_TAG = Object.fromEntries(
  Object.entries(PANEL_EVENT).map(([k, type]) => [k, stagOf({ type, data: {} })]),
) as Record<keyof typeof PANEL_EVENT, Tag>;

function PanelTitle({ panel, children }: { panel: keyof typeof PANEL_EVENT; children: ReactNode }) {
  return <span className="rd-reg-title" data-panel={panel}><STag tag={PANEL_TAG[panel]} />{children}</span>;
}
const fmtRatio = (r: number | null | undefined) => (r == null ? "–" : r.toFixed(r < 1 ? 2 : 1));

export function RegulationTab({ id, detail, events }: RunTabProps) {
  const unit = detail.unit;
  const alarms = useMemo(() => foldAlarms(events), [events]);
  const health = useMemo(() => healthMatrix(events), [events]);
  const versions = useMemo(() => orgVersions(events), [events]);
  const ratio = mgmtRatio(unit, events);
  const open = alarms.filter(isOpen).length;
  const [evidence, setEvidence] = useState<{ unit: string; signal: string } | null>(null);
  const [eventSeq, setEventSeq] = useState<number | null>(null);
  const t0 = events[0]?.time;
  const inspected = eventSeq != null ? events.find((e) => e.seq === eventSeq) : undefined;
  const tagOf = useMemo(() => stagResolver(events), [events]);

  return (
    <div className="rd-reg">
      <p className="rd-reg-lead">{regulationLead(open, health.total, health.units, versions.rollbacks)}</p>
      <div className="ui-stat-grid" role="group" aria-label="Regulation summary">
        <Stat label="Management : work" value={<span className="ui-mono">{fmtRatio(ratio)}</span>}
          sub={ratio == null ? "no work calls yet" : "management tokens per work token"} />
        <Stat label="Alarms" value={<span className="ui-mono">{open}</span>}
          sub={alarms.length ? `open · ${alarms.length} raised` : "none raised"}
          delta={open ? { value: "needs attention", tone: "warn" } : undefined} />
        <Stat label="Health signals" value={<span className="ui-mono">{health.total}</span>}
          sub={health.total ? `${health.units} ${health.units === 1 ? "unit" : "units"}` : "all units within thresholds"} />
        <Stat label="Org versions" value={<span className="ui-mono">{versions.latest != null ? `v${versions.latest}` : "–"}</span>}
          sub={`${versions.structural} structural · ${versions.rollbacks} ${versions.rollbacks === 1 ? "rollback" : "rollbacks"}`}
          delta={versions.rollbacks ? { value: "rolled back", tone: "err" } : undefined} />
      </div>

      <Section title={<PanelTitle panel="alarms">Alarms</PanelTitle>} description="Algedonic signals: raised by code or a unit, routed up until someone can act.">
        <AlarmsTable alarms={alarms} onOpen={setEventSeq} />
      </Section>

      <Section title={<PanelTitle panel="health">Health</PanelTitle>} description="Signals per unit over a sliding window. Click a count for its evidence and threshold.">
        <HealthGrid rows={health.rows} onCell={(u, s) => setEvidence({ unit: u, signal: s })} />
      </Section>

      <Section title={<PanelTitle panel="load">Load</PanelTitle>} description="Management against work tokens per unit, and how fast managers decide.">
        <LoadMeter unit={unit} events={events} />
      </Section>

      <Section title={<PanelTitle panel="commitments">Commitments</PanelTitle>} description="Each child's progress (done checks met) against its share of budget spent.">
        <Commitments events={events} />
      </Section>

      <Section title={<PanelTitle panel="spot">Spot checks and integration</PanelTitle>} description="The parent re-runs a child's done checks on the merged result (S3*).">
        <SpotChecks events={events} rootId={unit?.unit_id} onOpen={setEventSeq} />
      </Section>

      <Section title={<PanelTitle panel="functions">Functions table</PanelTitle>} description="Who may decide, propose or never touch each function, per unit and version.">
        <FunctionsPanel events={events} />
      </Section>

      <Section title={<PanelTitle panel="versions">Org-graph versions</PanelTitle>} description="Every version of the org graph, with diffs for structural changes and rollbacks.">
        <Versions versions={versions.versions} onOpen={setEventSeq} />
      </Section>

      <Sheet open={!!evidence} onClose={() => setEvidence(null)} width={560}
        title={evidence ? `${HEALTH_SIGNALS.find((s) => s.id === evidence.signal)?.label ?? evidence.signal} · ${shortUnit(evidence.unit)}` : ""}>
        {evidence && <Evidence {...evidence} events={events} triggers={health.triggers} onOpen={setEventSeq} tagOf={tagOf} />}
      </Sheet>
      <Sheet open={!!inspected} onClose={() => setEventSeq(null)} width={560} title={inspected ? eventAction(inspected) : ""}>
        {inspected && <EventDetail ev={inspected} runId={id} t0={t0} tag={tagOf(inspected)} />}
      </Sheet>
    </div>
  );
}

/** One plain sentence first: what needs attention, if anything. */
export function regulationLead(open: number, signals: number, units: number, rollbacks: number): string {
  const parts: string[] = [];
  if (open) parts.push(open === 1 ? "One alarm is still open." : `${open} alarms are still open.`);
  if (signals) parts.push(`${signals} health ${signals === 1 ? "signal" : "signals"} on ${units} ${units === 1 ? "unit" : "units"}.`);
  if (rollbacks) parts.push(rollbacks === 1 ? "One change of structure was rolled back." : `${rollbacks} changes of structure were rolled back.`);
  return parts.length ? parts.join(" ") : "Nothing needs attention: no open alarms, no health signals, no rollbacks.";
}

// --- alarms ---------------------------------------------------------------------------------------

const STATE_TONE = { open: "warn", routed: "warn", resolved: "ok", suppressed: "neutral" } as const;
const STATE_LABEL = { open: "Open", routed: "Routed", resolved: "Resolved", suppressed: "Suppressed · rate limit" } as const;

function AlarmsTable({ alarms, onOpen }: { alarms: Alarm[]; onOpen: (seq: number) => void }) {
  if (!alarms.length) return <EmptyState title="No alarms raised." compact />;
  const cols: Column<Alarm>[] = [
    { key: "type", header: "Type", cell: (a) => <Badge tone={a.state === "resolved" || a.state === "suppressed" ? "neutral" : "warn"}>{String(a.raised?.data?.severity ?? a.raised?.data?.type ?? "alarm").replaceAll("_", " ")}</Badge> },
    { key: "unit", header: "Unit", mono: true, cell: (a) => shortUnit(a.raised?.data?.unit_id ?? a.raised?.unit_id) },
    { key: "msg", header: "Message", cell: (a) => (
      <span className="rd-reg-msg">{a.raised?.data?.text ?? "–"}<span className="ui-faint"> · raised by {a.raised?.data?.source ?? "?"}</span></span>
    ) },
    { key: "to", header: "Delivered to", hideOnMobile: true, cell: (a) => a.routed.length
      ? a.routed.map((r) => `${shortUnit(r.data?.to_unit)} · level ${r.data?.level ?? "human"}`).join(", ") : <span className="ui-faint">–</span> },
    { key: "state", header: "State", cell: (a) => (
      <span className="rd-reg-state">
        <Badge tone={STATE_TONE[a.state]} dot>{STATE_LABEL[a.state]}</Badge>
        {a.resolved && <span className="ui-faint">{a.resolved.data?.by && shortUnit(a.resolved.data.by)} · {a.resolved.data?.action}</span>}
      </span>
    ) },
  ];
  return <Table columns={cols} rows={alarms} rowKey={(a) => a.id} caption="Alarms" onRowClick={(a) => a.raised && onOpen(a.raised.seq)} />;
}

// --- health ---------------------------------------------------------------------------------------

function HealthGrid({ rows, onCell }: { rows: HealthRow[]; onCell: (unit: string, signal: string) => void }) {
  if (!rows.length) return <EmptyState icon={HeartPulse} title="No units yet." compact />;
  const max = Math.max(1, ...rows.flatMap((r) => Object.values(r.cells).map((l) => l.length)));
  return (
    <div className="rd-reg-scroll">
      <table className="rd-hm" aria-label="Health signals per unit">
        <thead>
          <tr>
            <th scope="col">Unit</th>
            {HEALTH_SIGNALS.map((s) => (
              <th scope="col" key={s.id}><Tooltip content={s.help}><span className="rd-hm-th">{s.label}</span></Tooltip></th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.unit}>
              <th scope="row" className="ui-mono" title={r.unit}>{shortUnit(r.unit) === r.unit ? "root" : shortUnit(r.unit)}</th>
              {HEALTH_SIGNALS.map((s) => {
                const n = r.cells[s.id]?.length ?? 0;
                return (
                  <td key={s.id}>
                    {n ? (
                      <button type="button" className="rd-hm-cell" style={{ ["--rd-heat" as string]: String(0.35 + 0.65 * (n / max)) }}
                        onClick={() => onCell(r.unit, s.id)} aria-label={`${s.label} for ${r.unit}: ${n} signals`}>
                        {n}
                      </button>
                    ) : <span className="rd-hm-zero" aria-label="none">·</span>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Evidence({ unit, signal, events, triggers, onOpen, tagOf }: {
  unit: string; signal: string; events: VsmEvent[]; triggers: Map<number, number>; onOpen: (seq: number) => void; tagOf: (e: VsmEvent) => Tag;
}) {
  const meta = HEALTH_SIGNALS.find((s) => s.id === signal);
  const samples = events.filter((e) => e.type === "health_signal" && (e.data?.unit_id ?? e.unit_id) === unit && normaliseSignal(e.data?.signal) === signal);
  const bySeq = new Map(events.map((e) => [e.seq, e]));
  const low = signal === "few_decisions";
  return (
    <div className="rd-reg-ev">
      {meta && <p className="rd-reg-help">{meta.help}</p>}
      {samples.map((s) => {
        const d = s.data ?? {};
        const diag = triggers.get(s.seq);
        const diagEv = diag != null ? bySeq.get(diag) : undefined;
        return (
          <div key={s.seq} className="rd-reg-sample">
            <KeyValue items={[
              ["Value", <span className="ui-mono">{String(d.value)} {low ? "≤" : "≥"} {String(d.threshold)} <span className="ui-faint">threshold</span></span>],
              ["Window", <span className="ui-mono">{d.window?.seconds != null ? `${d.window.seconds}s` : "–"}</span>],
              ["Event", <button type="button" className="rd-link ui-mono" onClick={() => onOpen(s.seq)}>#{s.seq}</button>],
              ...(d.pair ? [["Pair", <span className="ui-mono">{(d.pair as string[]).map(shortUnit).join(" ↔ ")}</span>] as [string, ReactNode]] : []),
              ["Diagnosis", diagEv ? <span>#{diagEv.seq} · {decisionStep(diagEv)}</span> : <span className="ui-faint">none</span>],
            ]} />
            <div className="rd-reg-h">Evidence <span className="ui-faint ui-mono">{(d.evidence ?? []).length}</span></div>
            <ul className="rd-reg-evlist">
              {(d.evidence ?? []).map((seq: number) => {
                const e = bySeq.get(seq);
                return (
                  <li key={seq}>
                    <button type="button" className="rd-reg-evrow" onClick={() => onOpen(seq)} disabled={!e}>
                      <span className="ui-mono ui-faint">#{seq}</span>
                      {e ? <STag tag={tagOf(e)} /> : <span />}
                      <span className="rd-reg-evact">{e ? eventAction(e) : "not loaded"}</span>
                      <span className="rd-reg-evsum">{e ? eventSummary(e) : ""}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

// --- load -----------------------------------------------------------------------------------------

function LoadMeter({ unit, events }: { unit: Unit | null | undefined; events: VsmEvent[] }) {
  const folded = useMemo(() => computeLoad(events, unit?.unit_id), [events, unit?.unit_id]);
  const reported = unit?.report?.structure?.load?.units;
  const units = (reported && Object.keys(reported).length ? reported : folded.units) as Record<string, { management_tokens: number; work_tokens: number; ratio: number | null; max_context_tokens: number }>;
  const entries = Object.entries(units);
  const max = Math.max(1, ...entries.map(([, u]) => u.management_tokens + u.work_tokens));
  const series = decisionSeries(events);
  const delegateSeries = unit?.load?.series?.length ? unit.load.series.map((p) => ({ t: p.t_s, v: p.decisions })) : null;
  if (delegateSeries && unit && !series.has(unit.unit_id)) series.set(unit.unit_id, delegateSeries);
  const context = parentContext(events);
  if (!entries.length && !series.size && !context.size) return <EmptyState title="No finished calls yet." compact />;
  return (
    <div className="rd-reg-load">
      {entries.length > 0 && (
        <div className="rd-load" role="list" aria-label="Tokens per unit">
          <div className="rd-load-legend"><span className="rd-load-key rd-load-m" /> management <span className="rd-load-key rd-load-w" /> work</div>
          {entries.map(([uid, u]) => (
            <div className="rd-load-row" role="listitem" key={uid}>
              <span className="rd-load-unit ui-mono" title={uid}>{shortUnit(uid) === uid ? "root" : shortUnit(uid)}</span>
              <span className="rd-load-bar" aria-label={`${uid}: ${u.management_tokens} management, ${u.work_tokens} work tokens`}>
                <span className="rd-load-m" style={{ width: `${(100 * u.management_tokens) / max}%` }} />
                <span className="rd-load-w" style={{ width: `${(100 * u.work_tokens) / max}%` }} />
              </span>
              <span className="rd-load-nums ui-mono"><Tokens value={u.management_tokens} /> / <Tokens value={u.work_tokens} /></span>
              <span className="rd-load-ratio ui-mono">{fmtRatio(u.ratio)}</span>
            </div>
          ))}
        </div>
      )}
      {(series.size > 0 || context.size > 0) && (
        <div className="rd-multiples">
          {[...series].map(([uid, pts]) => (
            <figure className="rd-mult" key={"d" + uid}>
              <figcaption><span className="ui-mono">{shortUnit(uid) === uid ? "root" : shortUnit(uid)}</span> · decisions <span className="ui-faint ui-mono">{perMinute(pts) ?? "–"}/min</span></figcaption>
              <MiniChart label={`${uid} decisions over time`} series={[{ label: "decisions", tone: "fg", points: pts.map((p) => ({ x: p.t, y: p.v })) }]}
                xFormat={(v) => `${Math.round(v)}s`} yFormat={(v) => String(Math.round(v))} />
            </figure>
          ))}
          {[...context].map(([uid, pts]) => (
            <figure className="rd-mult" key={"c" + uid}>
              <figcaption><span className="ui-mono">{shortUnit(uid) === uid ? "root" : shortUnit(uid)}</span> · parent context per call {pts.some((p) => p.estimated) && <span className="ui-faint">(some estimated)</span>}</figcaption>
              <MiniChart label={`${uid} input tokens by event`} series={[{ label: "tokens", tone: "accent", points: pts.map((p, i) => ({ x: i, y: p.tokens, title: `#${p.seq} · ${p.purpose} · ${p.children} children · ${p.tokens} tokens` })) }]}
                xFormat={(v) => (v === 0 ? "first" : "last")} yFormat={(v) => (v >= 1000 ? `${Math.round(v / 1000)}k` : String(Math.round(v)))} />
            </figure>
          ))}
        </div>
      )}
    </div>
  );
}

// --- commitments ----------------------------------------------------------------------------------

function Commitments({ events }: { events: VsmEvent[] }) {
  const data = useMemo(() => commitments(events), [events]);
  const titles = new Map(events.filter((e) => e.type === "unit_created").map((e) => [e.data?.unit_id, String(e.data?.title ?? "")]));
  if (!data.size) return <EmptyState title="No commitments: this run has no child units." compact />;
  const xMax = Math.max(1, ...[...data.values()].flatMap((l) => l.map((p) => p.t)));
  const notes = events.filter((e) => e.type === "renegotiation" || e.type === "over_carve");
  return (
    <>
      <Legend items={[{ label: "progress", tone: "fg" }, { label: "budget spent", tone: "warn", dashed: true }]} />
      <div className="rd-multiples">
        {[...data].map(([uid, pts]) => {
          const last = pts.at(-1)!;
          const mine = notes.filter((n) => n.data?.unit_id === uid);
          return (
            <figure className="rd-mult" key={uid}>
              <figcaption title={titles.get(uid) ?? uid}>
                <span className="ui-mono">{shortUnit(uid)}</span> <span className="rd-mult-title">{titles.get(uid)}</span>
              </figcaption>
              <MiniChart label={`${uid} progress and budget spent over time`} xMax={xMax} yMax={Math.max(1, ...pts.map((p) => p.spend))}
                xFormat={(v) => `${Math.round(v)}s`} yFormat={pct}
                series={[
                  { label: "progress", tone: "fg", points: pts.map((p) => ({ x: p.t, y: p.progress, title: `${Math.round(p.t)}s · ${p.done}/${p.total} done` })) },
                  { label: "spent", tone: "warn", dashed: true, points: pts.map((p) => ({ x: p.t, y: p.spend, title: `${Math.round(p.t)}s · ${pct(p.spend)} spent · drift ${pct(p.drift)}` })) },
                ]} />
              <div className="rd-mult-foot ui-mono">
                {last.done}/{last.total} done · {pct(last.spend)} spent · <span className={last.drift > 0 ? "rd-warn" : ""}>drift {pct(last.drift)}</span>
              </div>
              {mine.map((n) => (
                <div key={n.seq} className={"rd-mult-note" + (n.type === "over_carve" ? " rd-err" : "")}>
                  {n.type === "over_carve" ? overText(n.data ?? {}) : ["Renegotiation", n.data?.action, triggerText(n.data ?? {}), n.data?.reason].filter(Boolean).join(" · ")}
                </div>
              ))}
            </figure>
          );
        })}
      </div>
    </>
  );
}

// --- spot checks ------------------------------------------------------------------------------------

function SpotChecks({ events, rootId, onOpen }: { events: VsmEvent[]; rootId?: string; onOpen: (seq: number) => void }) {
  const spots = events.filter((e) => e.type === "spot_check");
  const rounds = events.filter((e) => e.type === "integration_round");
  const fixes = events.filter((e) => e.type === "parent_fix");
  if (!spots.length && !rounds.length && !fixes.length) return <EmptyState title="No spot checks or integration rounds." compact />;
  const cols: Column<VsmEvent>[] = [
    { key: "unit", header: "Unit", mono: true, cell: (e) => shortUnit(e.data?.unit_id) },
    { key: "res", header: "Result", cell: (e) => <Badge tone={e.data?.passed ? "ok" : "err"} dot>{e.data?.passed ? "Pass" : "Mismatch"}</Badge> },
    { key: "claimed", header: "Claimed", cell: (e) => e.data?.claimed ?? "–", hideOnMobile: true },
    { key: "checks", header: "Checks", cell: (e) => <span className="rd-reg-msg">{checkText(e.data ?? {}) || "–"}</span> },
    { key: "detail", header: "Detail", hideOnMobile: true, cell: (e) => <span className="rd-reg-msg ui-faint">{e.data?.detail}</span> },
  ];
  return (
    <div className="rd-reg-stack">
      {spots.length > 0 && <Table columns={cols} rows={spots} rowKey={(e) => String(e.seq)} caption="Spot checks" onRowClick={(e) => onOpen(e.seq)} />}
      {(rounds.length > 0 || fixes.length > 0) && (
        <ul className="rd-reg-rounds">
          {rounds.map((e) => {
            const d = e.data ?? {};
            const items = [
              ...(d.fix_units ?? []).map((f: any) => `${f?.unit_id === rootId ? "parent fix" : shortUnit(f?.unit_id)}${f?.paths?.length ? " · " + f.paths.join(", ") : ""}`),
              ...(d.fix_tasks ?? []).map((t: any) => `task ${t?.task_id}`),
            ];
            return (
              <li key={e.seq}>
                <button type="button" className="rd-reg-evrow" onClick={() => onOpen(e.seq)}>
                  <span className="ui-mono ui-faint">{shortUnit(e.unit_id) === e.unit_id ? "root" : shortUnit(e.unit_id)}</span>
                  <STag tag={stagOf(e)} />
                  <span className="rd-reg-evact">Integration round {d.round ?? "?"}</span>
                  <span className="rd-reg-evsum">Fix requested · {items.join(" · ") || "none"}</span>
                </button>
              </li>
            );
          })}
          {fixes.map((e) => (
            <li key={e.seq}>
              <button type="button" className="rd-reg-evrow" onClick={() => onOpen(e.seq)}>
                <span className="ui-mono ui-faint">root</span>
                <STag tag={stagOf(e)} />
                <span className="rd-reg-evact">Parent fix</span>
                <span className="rd-reg-evsum">{eventSummary(e)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// --- functions table ------------------------------------------------------------------------------

const RIGHT_TONE: Record<string, "ok" | "neutral" | "warn"> = { decide: "ok", propose: "neutral", never: "neutral" };

/** The functions table is long: one sentence first, the table one click away. */
function FunctionsPanel({ events }: { events: VsmEvent[] }) {
  const tables = useMemo(() => functionTables(events), [events]);
  if (!tables.length) return <EmptyState title="No functions table: this run made no child units." compact />;
  const last = tables.at(-1)!;
  const n = last.rows.length;
  return (
    <div className="rd-reg-stack">
      <p className="rd-reg-help">{n} {n === 1 ? "unit has" : "units have"} rights in the latest table{tables.length > 1 ? `, after ${tables.length} versions` : ""}.</p>
      <Disclosure summary="Show the table" className="rd-reg-disc">
        <FunctionsTable events={events} />
      </Disclosure>
    </div>
  );
}

function FunctionsTable({ events }: { events: VsmEvent[] }) {
  const tables = useMemo(() => functionTables(events), [events]);
  const [version, setVersion] = useState("");
  if (!tables.length) return <EmptyState title="No functions table: this run made no child units." compact />;
  const table = tables.find((t) => String(t.version) === version) ?? tables.at(-1)!;
  const rows: Record<string, any>[] = table.rows;
  const fns = [...new Set(rows.flatMap((r) => Object.keys(r)))].filter((k) => !FUNCTION_SKIP.has(k));
  const cols: Column<Record<string, any>>[] = [
    { key: "unit", header: "Unit", mono: true, cell: (r) => <span title={r.unit_id}>{"  ".repeat(r.depth ?? 0)}{shortUnit(r.unit_id) === r.unit_id ? "root" : shortUnit(r.unit_id)}</span> },
    ...fns.map((k) => ({
      key: k, header: k.replaceAll("_", " "), cell: (r: Record<string, any>) => {
        const v = r[k];
        if (v == null) return <span className="ui-faint">–</span>;
        if (typeof v !== "string") return <span className="ui-mono">{JSON.stringify(v)}</span>;
        return <Badge tone={RIGHT_TONE[v] ?? "neutral"} className={v === "never" ? "rd-right-never" : undefined}>{v}</Badge>;
      },
    })),
    { key: "unmapped", header: "Charter rights", cell: (r) => {
      const items = (r.unmapped ?? []) as { right: string; text: string }[];
      if (!items.length) return <span className="ui-faint">–</span>;
      return (
        <Tooltip content={<span className="rd-reg-tip">{items.map((i) => `${i.right} · ${i.text}`).join("\n")}</span>}>
          <span className="rd-reg-unmapped">{items.length} · {items[0].right} · {items[0].text}</span>
        </Tooltip>
      );
    } },
  ];
  return (
    <div className="rd-reg-stack">
      <div className="rd-reg-tools">
        <Select size="sm" aria-label="Functions table version" value={version} onChange={(e) => setVersion(e.target.value)}>
          <option value="">Latest · v{tables.at(-1)!.version}</option>
          {tables.map((t, i) => <option key={i} value={String(t.version)}>v{t.version} · {t.rows.length} units</option>)}
        </Select>
      </div>
      <div className="rd-reg-scroll"><Table columns={cols} rows={rows} rowKey={(r) => String(r.unit_id)} caption="Functions table" dense /></div>
    </div>
  );
}

// --- versions -------------------------------------------------------------------------------------

function Versions({ versions, onOpen }: { versions: OrgVersion[]; onOpen: (seq: number) => void }) {
  const [showAll, setShowAll] = useState(false);
  if (!versions.length) return <EmptyState title="No org graph: this run did not unfold." compact />;
  const structural = versions.filter((v) => v.op);
  const list = showAll || !structural.length ? versions : structural;
  return (
    <div className="rd-reg-stack">
      <ol className="rd-ver">
        {list.map((v) => {
          const d = v.ev.data ?? {};
          const diff = versionDiff(d.diff);
          return (
            <li key={v.ev.seq} className={"rd-ver-item" + (v.op ? " is-structural" : "")}>
              <div className="rd-ver-head">
                <span className="rd-ver-num ui-mono">{v.version != null ? `v${v.version}` : "–"}</span>
                <span className="rd-ver-op">{v.op ? v.op.replaceAll("_", " ") : `snapshot · ${v.units ?? "?"} units`}</span>
                {d.parent_version != null && <span className="ui-faint ui-mono">from v{d.parent_version}</span>}
                {v.rolledBack && <Badge tone="err" dot>Rolled back</Badge>}
                {v.op === "rollback" && <Badge tone="neutral">Rollback</Badge>}
                <button type="button" className="rd-link rd-ver-seq ui-mono" onClick={() => onOpen(v.ev.seq)}>#{v.ev.seq}</button>
              </div>
              {(d.reason || d.approved_by) && (
                <div className="rd-ver-reason">{d.reason}{d.approved_by && <span className="ui-faint"> · approved by {shortUnit(d.approved_by)}</span>}</div>
              )}
              {diff.length > 0 && (
                <details className="rd-ver-diff">
                  <summary>Diff · {diff.length} {diff.length === 1 ? "change" : "changes"}</summary>
                  <ul>
                    {diff.map((l, i) => (
                      <li key={i} className={"rd-ver-" + l.kind}>
                        <span>{l.text}</span>
                        {l.kind === "change" && <> <del className="ui-mono">{l.before}</del> → <ins className="ui-mono">{l.after}</ins></>}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </li>
          );
        })}
      </ol>
      {structural.length > 0 && structural.length < versions.length && (
        <button type="button" className="rd-link rd-ver-toggle" onClick={() => setShowAll(!showAll)}>
          {showAll ? "Show structural changes only" : `Show all ${versions.length} versions (${versions.length - structural.length} snapshots)`}
        </button>
      )}
      {!structural.length && <p className="rd-reg-help">No structural changes: every version is a status snapshot.</p>}
    </div>
  );
}
