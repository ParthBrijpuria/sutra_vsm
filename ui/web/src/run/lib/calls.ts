// Pure Raw-tab helpers: every model call of the run (all units), folded from call events so it
// also works while the run is live. No React.
import type { RunDetail, Unit, VsmEvent } from "../../api";

/** The VSM system each call purpose serves. The kernel fills `vsm` for some purposes only. */
export const PURPOSE_VSM: Record<string, string> = {
  charter: "S5", work: "S1", task: "S1", review: "S3*", activities: "S4", drivers: "S4", s4: "S4",
  registry: "S2", contract: "S2", plan: "S3", decide: "S3", renegotiate: "S3",
};

export interface CallRow {
  n: number;
  call_id: string;
  unit_id: string | null;
  task_id: string | null;
  worker: string | null;
  purpose: string;
  round: number | null;
  vsm: string | null;
  vsmInferred: boolean;
  engine: string | null;
  model: string | null;
  status: string | null; // null = still running
  turns: number | null;
  cost_usd: number | null;
  duration_s: number | null;
  tokens_in: number | null;
  tokens_out: number | null;
  first_seq: number;
}

function unitCalls(u: Unit | null | undefined): Unit["calls"] {
  if (!u) return [];
  return [...(u.calls ?? []), ...(u.children ?? []).flatMap(unitCalls)];
}

export function callRows(detail: RunDetail, events: VsmEvent[]): CallRow[] {
  const known = new Map(unitCalls(detail.unit).map((c) => [c.call_id, c]));
  const rows = new Map<string, CallRow>();
  for (const e of events) {
    if (!e.call_id) continue;
    if (e.type === "call_started") {
      const d = e.data ?? {};
      const k = known.get(e.call_id);
      const purpose = String(d.purpose ?? k?.purpose ?? "call");
      const vsm = k?.vsm ?? null;
      rows.set(e.call_id, {
        n: rows.size + 1, call_id: e.call_id, unit_id: e.unit_id, task_id: e.task_id ?? k?.task_id ?? null, worker: e.worker ?? k?.worker ?? null,
        purpose, round: d.round ?? k?.round ?? null, vsm: vsm ?? PURPOSE_VSM[purpose] ?? null, vsmInferred: !vsm && !!PURPOSE_VSM[purpose],
        engine: d.engine ?? k?.engine ?? null, model: d.model ?? null, status: null, turns: null, cost_usd: null, duration_s: null,
        tokens_in: null, tokens_out: null, first_seq: e.seq,
      });
    } else if (e.type === "session_started") {
      const r = rows.get(e.call_id);
      if (r && e.data?.model) r.model = e.data.model;
    } else if (e.type === "call_finished") {
      const r = rows.get(e.call_id);
      if (!r) continue;
      const d = e.data ?? {};
      r.status = d.status ?? "ok";
      r.model = d.model ?? r.model;
      r.turns = d.turns ?? null;
      r.cost_usd = d.cost_usd ?? null;
      r.duration_s = d.duration_s ?? null;
      r.tokens_in = d.tokens ? (Number(d.tokens.input_tokens) || 0) + (Number(d.tokens.cache_read_input_tokens) || 0) + (Number(d.tokens.cache_creation_input_tokens) || 0) : null;
      r.tokens_out = d.tokens?.output_tokens ?? null;
    }
  }
  // Older runs without call events: fall back to the folded unit calls.
  if (!rows.size)
    unitCalls(detail.unit).forEach((c, i) => rows.set(c.call_id, {
      n: i + 1, call_id: c.call_id, unit_id: detail.unit?.unit_id ?? null, task_id: c.task_id ?? null, worker: c.worker ?? null,
      purpose: c.purpose, round: c.round, vsm: c.vsm ?? PURPOSE_VSM[c.purpose] ?? null, vsmInferred: !c.vsm, engine: c.engine, model: c.model,
      status: c.status, turns: c.turns ?? null, cost_usd: c.cost_usd ?? null, duration_s: c.duration_s ?? null, tokens_in: null, tokens_out: null, first_seq: 0,
    }));
  return [...rows.values()];
}

/** Events the guard or the engine's permission layer stopped (plus config writes the guard flags). */
export const GUARD_TYPES = new Set(["guard_blocked", "permission_denied", "config_file_written"]);
