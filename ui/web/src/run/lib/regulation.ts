// Pure Regulation-tab logic (DESIGN.md §4.7). Everything is folded from events so the tab
// works on live runs; the finished report's numbers are preferred where they exist.
import type { Unit, VsmEvent } from "../../api";
import { traceChanges } from "../../lib/restructure";

type Data = VsmEvent["data"];
const arr = (v: unknown): any[] => (Array.isArray(v) ? v : []);

// --- alarms -------------------------------------------------------------------------------------

export type AlarmState = "open" | "routed" | "resolved" | "suppressed";
export interface Alarm {
  id: string;
  raised?: VsmEvent;
  routed: VsmEvent[];
  resolved?: VsmEvent;
  state: AlarmState;
}

export function foldAlarms(events: VsmEvent[]): Alarm[] {
  const byId = new Map<string, Alarm>();
  for (const e of events) {
    if (!e.type.startsWith("alarm_")) continue;
    const id = e.data?.alarm_id ?? `#${e.seq}`;
    const a: Alarm = byId.get(id) ?? { id, routed: [], state: "open" };
    if (e.type === "alarm_raised") a.raised = e;
    else if (e.type === "alarm_routed") a.routed.push(e);
    else if (e.type === "alarm_resolved") a.resolved = e;
    byId.set(id, a);
  }
  for (const a of byId.values())
    a.state = a.raised?.data?.suppressed ? "suppressed" : a.resolved ? "resolved" : a.routed.length ? "routed" : "open";
  return [...byId.values()];
}

/** Not yet resolved and not suppressed by the rate limit. */
export const isOpen = (a: Alarm) => a.state === "open" || a.state === "routed";

// --- health -------------------------------------------------------------------------------------

/** The six Stage 5 health signals (kernel/health.py), in display order. */
export const HEALTH_SIGNALS = [
  { id: "budget_ahead_of_progress", label: "Budget ahead", help: "Spend share runs ahead of the share of done checks met." },
  { id: "repeated_audit_failures", label: "Audit failures", help: "Failed audits, task checks or spot checks in one window." },
  { id: "escalation_rising", label: "Escalations", help: "More alarms and questions this window than the one before." },
  { id: "heavy_messaging", label: "Messaging", help: "Interface proposals and notices between one pair of units." },
  { id: "few_decisions", label: "Few decisions", help: "A middle manager with work going on and no decisions in two windows." },
  { id: "report_mismatch", label: "Report mismatch", help: "The unit said done, the checks said otherwise." },
] as const;
export type HealthSignalId = (typeof HEALTH_SIGNALS)[number]["id"];

export function normaliseSignal(s: unknown): string {
  const v = String(s ?? "");
  return v === "report_mismatches" ? "report_mismatch" : v;
}

export interface HealthRow {
  unit: string;
  cells: Record<string, VsmEvent[]>;
  total: number;
}

/** Units × signals. Units come from the org (unit_created / unit_started) and from the signals. */
export function healthMatrix(events: VsmEvent[]): { rows: HealthRow[]; total: number; units: number; triggers: Map<number, number> } {
  const order: string[] = [];
  const add = (u?: string | null) => { if (u && !order.includes(u)) order.push(u); };
  for (const e of events) {
    if (e.type === "unit_started") add(e.data?.unit_id ?? e.unit_id);
    if (e.type === "unit_created") add(e.data?.unit_id);
  }
  const cells = new Map<string, Record<string, VsmEvent[]>>();
  for (const e of events) {
    if (e.type !== "health_signal") continue;
    const u = e.data?.unit_id ?? e.unit_id ?? "unknown";
    add(u);
    const row = cells.get(u) ?? {};
    const sig = normaliseSignal(e.data?.signal);
    (row[sig] ??= []).push(e);
    cells.set(u, row);
  }
  const rows = order.map((unit) => {
    const c = cells.get(unit) ?? {};
    return { unit, cells: c, total: Object.values(c).reduce((n, l) => n + l.length, 0) };
  });
  const total = rows.reduce((n, r) => n + r.total, 0);
  return { rows, total, units: rows.filter((r) => r.total).length, triggers: traceChanges(events).triggers };
}

// --- load ---------------------------------------------------------------------------------------

const WORK = new Set(["task", "work"]);
export interface UnitLoad {
  management_tokens: number;
  work_tokens: number;
  management_calls: number;
  work_calls: number;
  max_context_tokens: number;
  cost_usd: number;
  ratio: number | null;
}

const tok = (t: Data | undefined) =>
  ["input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"].reduce((n, k) => n + (Number(t?.[k]) || 0), 0);

/** kernel/loadmeter.py org_load, folded from call events (so it works while the run is live). */
export function computeLoad(events: VsmEvent[], rootId?: string): { units: Record<string, UnitLoad>; ratio: number | null; management: number; work: number } {
  const purpose = new Map<string, string>();
  const unitOf = new Map<string, string>();
  const units: Record<string, UnitLoad> = {};
  for (const e of events) {
    const uid = e.unit_id ?? rootId ?? "run";
    if (e.type === "call_started" && e.call_id) {
      purpose.set(e.call_id, e.data?.purpose);
      unitOf.set(e.call_id, uid);
    } else if (e.type === "call_finished" && e.call_id && purpose.has(e.call_id)) {
      const u = (units[unitOf.get(e.call_id)!] ??= { management_tokens: 0, work_tokens: 0, management_calls: 0, work_calls: 0, max_context_tokens: 0, cost_usd: 0, ratio: null });
      const t = e.data?.tokens ?? {};
      const ctx = (Number(t.input_tokens) || 0) + (Number(t.cache_read_input_tokens) || 0) + (Number(t.cache_creation_input_tokens) || 0);
      if (WORK.has(purpose.get(e.call_id)!)) { u.work_tokens += tok(t); u.work_calls++; }
      else { u.management_tokens += tok(t); u.management_calls++; u.max_context_tokens = Math.max(u.max_context_tokens, ctx); }
      u.cost_usd += Number(e.data?.cost_usd) || 0;
    }
  }
  let m = 0, w = 0;
  for (const u of Object.values(units)) {
    u.ratio = u.work_tokens ? Math.round((1000 * u.management_tokens) / u.work_tokens) / 1000 : null;
    m += u.management_tokens;
    w += u.work_tokens;
  }
  return { units, ratio: w ? Math.round((1000 * m) / w) / 1000 : null, management: m, work: w };
}

/** The run's management:work ratio: the report's (unfold), the delegate load meter's, else folded. */
export function mgmtRatio(unit: Unit | null | undefined, events: VsmEvent[]): number | null {
  return unit?.report?.structure?.load?.management_to_work ?? unit?.load?.manager_ratio ?? computeLoad(events, unit?.unit_id).ratio;
}

export interface SeriesPoint { t: number; v: number }

/** Cumulative decisions over time per managing unit (load_sample events; delegate units). */
export function decisionSeries(events: VsmEvent[]): Map<string, SeriesPoint[]> {
  const out = new Map<string, SeriesPoint[]>();
  for (const e of events) {
    if (e.type !== "load_sample" || typeof e.data?.t_s !== "number") continue;
    const u = e.unit_id ?? "run";
    const l = out.get(u) ?? [];
    l.push({ t: e.data.t_s, v: Number(e.data.decisions) || 0 });
    out.set(u, l);
  }
  return out;
}

/** Decisions per minute from a cumulative series. */
export function perMinute(points: SeriesPoint[]): number | null {
  const last = points.at(-1);
  if (!last || last.t <= 0) return null;
  return Math.round((100 * last.v * 60) / last.t) / 100;
}

/** Each parent's context size per call (Stage 4: should stay flat as children grow). */
export function parentContext(events: VsmEvent[]): Map<string, { seq: number; tokens: number; purpose: string; children: number; estimated: boolean }[]> {
  const out = new Map<string, { seq: number; tokens: number; purpose: string; children: number; estimated: boolean }[]>();
  for (const e of events) {
    if (e.type !== "parent_context") continue;
    const u = e.data?.unit_id ?? e.unit_id ?? "run";
    const l = out.get(u) ?? [];
    const estimated = e.data?.tokens_in == null;
    l.push({ seq: e.seq, tokens: Number(estimated ? e.data?.prompt_tokens : e.data?.tokens_in) || 0, purpose: String(e.data?.purpose ?? ""), children: Number(e.data?.children) || 0, estimated });
    out.set(u, l);
  }
  return out;
}

// --- commitments --------------------------------------------------------------------------------

export interface CommitmentPoint { t: number; progress: number; spend: number; drift: number; done: number; total: number; seq: number }

/** Progress vs spend over time per child (commitment_sample events, sampled by the parent). */
export function commitments(events: VsmEvent[]): Map<string, CommitmentPoint[]> {
  const out = new Map<string, CommitmentPoint[]>();
  for (const e of events) {
    if (e.type !== "commitment_sample" || !e.data?.unit_id) continue;
    const l = out.get(e.data.unit_id) ?? [];
    l.push({ t: Number(e.data.t_s) || 0, progress: Number(e.data.progress) || 0, spend: Number(e.data.spend) || 0,
      drift: Number(e.data.drift) || 0, done: Number(e.data.done) || 0, total: Number(e.data.total) || 0, seq: e.seq });
    out.set(e.data.unit_id, l);
  }
  return out;
}

// --- org-graph versions -------------------------------------------------------------------------

export interface OrgVersion {
  ev: VsmEvent;
  version: number | null;
  op: string | null;
  units: number | null;
  rolledBack: boolean;
}

export function orgVersions(events: VsmEvent[]): { versions: OrgVersion[]; latest: number | null; rollbacks: number; structural: number } {
  const { reverted } = traceChanges(events);
  const versions = events.filter((e) => e.type === "orggraph_version").map((ev) => ({
    ev,
    version: typeof ev.data?.version === "number" ? ev.data.version : null,
    op: ev.data?.op ?? null,
    units: Array.isArray(ev.data?.orggraph?.units) ? ev.data.orggraph.units.length : null,
    rolledBack: typeof ev.data?.version === "number" && reverted.has(ev.data.version),
  }));
  const nums = versions.map((v) => v.version).filter((v): v is number => v != null);
  const rollbackVersions = versions.filter((v) => v.op === "rollback").length;
  return {
    versions,
    latest: nums.length ? Math.max(...nums) : null,
    rollbacks: rollbackVersions || events.filter((e) => e.type === "restructure_rolled_back").length,
    structural: versions.filter((v) => v.op).length,
  };
}

export interface DiffLineItem { kind: "add" | "del" | "change" | "channel"; text: string; before?: string; after?: string }

export function versionDiff(diff: Data | undefined): DiffLineItem[] {
  if (!diff) return [];
  const show = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v) ?? "null");
  const out: DiffLineItem[] = [];
  for (const u of arr(diff.added)) out.push({ kind: "add", text: `Added unit ${u}` });
  for (const u of arr(diff.removed)) out.push({ kind: "del", text: `Removed unit ${u}` });
  for (const [unit, fields] of Object.entries((diff.changed ?? {}) as Record<string, Record<string, [unknown, unknown]>>))
    for (const [field, pair] of Object.entries(fields ?? {}))
      out.push({ kind: "change", text: `${unit} · ${field.replaceAll("_", " ")}`, before: show(arr(pair)[0]), after: show(arr(pair)[1]) });
  for (const c of arr(diff.channels_added)) out.push({ kind: "channel", text: `Channel added · ${arr(c).join(" → ")}` });
  for (const c of arr(diff.channels_removed)) out.push({ kind: "channel", text: `Channel removed · ${arr(c).join(" → ")}` });
  return out;
}

// --- functions table ----------------------------------------------------------------------------

export function functionTables(events: VsmEvent[]): Data[] {
  return events.filter((e) => e.type === "functions_table" && Array.isArray(e.data?.rows)).map((e) => e.data);
}

export const FUNCTION_SKIP = new Set(["unit_id", "depth", "parent", "unmapped"]);
