// Pure timeline logic (no React), unit-tested in timeline.test.ts.
import type { VsmEvent } from "../api";

export const regulationTypes = new Set([
  "health_signal", "diagnosis", "restructure_proposed", "restructure_checked",
  "restructure_applied", "restructure_rolled_back", "unit_paused", "unit_resumed",
  "cancel_propagated", "parent_context", "alarm_raised", "alarm_routed", "alarm_resolved",
  "s4_triggered", "s4_proposal", "s5_decision", "functions_table",
]);

// Event types with a custom row design. Anything else renders as a generic row,
// so new event kinds from later stages appear immediately.
export const KNOWN_TYPES = new Set([
  ...regulationTypes,
  "unit_created", "unit_status", "budget_carved", "budget_returned", "orggraph_version",
  "activities_proposed", "activities_accepted", "drivers_set", "unfold_decision", "registry_version",
  "child_decision", "parent_fix", "over_carve", "integration_round",
  "interface_notified", "commitment_sample", "renegotiation", "child_report", "spot_check",
  "session_started", "message", "thinking", "tool_call", "tool_result", "permission_denied",
  "limit_info", "final", "notice", "other",
  "run_started", "sandbox_created", "limits_set", "followup_sent", "config_file_written",
  "run_finished", "tests_checked", "usage_limited", "auth_error", "infra_error",
  "unit_started", "call_started", "call_finished", "charter_set", "invented_scope", "needs_human",
  "human_answer", "run_resumed", "worker_result", "check_result", "review_findings", "audit_verdict",
  "rework_sent", "guard_blocked", "report_mismatch", "unit_report", "unit_finished", "gap_planted",
  "freeze_done", "sandbox_deleted", "run_closed",
  // Stage 2-5 kernel events (summaries come from the event itself)
  "work_mode_chosen", "charter_repair", "plan_proposed", "plan_accepted", "load_sample", "task_status",
  "task_started", "task_finished", "task_check", "task_rework", "merge_done", "read_outside_packet",
  "interface_proposed", "interface_decided", "replan", "requirement_added",
  // One mode: a unit's own choice and the kernel's check of it
  "unit_choice", "unit_choice_checked",
]);

export function isKnown(ev: VsmEvent): boolean {
  return KNOWN_TYPES.has(ev.type);
}

export interface Row {
  ev: VsmEvent;
  result?: VsmEvent; // tool_result paired with its tool_call
}

/** Rows for the timeline: meaningful events (or all), tool results folded into their calls. */
export function buildRows(events: VsmEvent[], showAll: boolean): Row[] {
  const toolKey = (e: VsmEvent) => JSON.stringify([e.call_id, e.data.call_id]);
  const results = new Map<string, VsmEvent>();
  const callIds = new Set<string>();
  for (const e of events) {
    if (e.type === "tool_result" && e.data.call_id) results.set(toolKey(e), e);
    if (e.type === "tool_call" && e.data.call_id) callIds.add(toolKey(e));
  }
  const rows: Row[] = [];
  for (const e of events) {
    if (e.type === "tool_result" && e.data.call_id && callIds.has(toolKey(e))) continue; // shown inside its call
    if (!showAll && !e.meaningful) continue;
    rows.push({ ev: e, result: e.type === "tool_call" ? results.get(toolKey(e)) : undefined });
  }
  return rows;
}

export interface UnitGroup {
  unit: string | null; // null = run-level (no unit)
  parent: string | null;
  depth: number;
  rows: Row[];
}

/** Group rows by unit_id when any event carries one (Stage 1+); otherwise one flat group.
 * Groups keep first-appearance order; depth follows the parent_unit_id chain. */
export function groupByUnit(rows: Row[]): UnitGroup[] {
  if (!rows.some((r) => r.ev.unit_id)) return [{ unit: null, parent: null, depth: 0, rows }];
  const groups = new Map<string | null, UnitGroup>();
  const parents = new Map<string, string | null>();
  for (const r of rows) {
    const u = r.ev.unit_id ?? null;
    if (u && !parents.has(u)) parents.set(u, r.ev.parent_unit_id ?? null);
    if (!groups.has(u)) groups.set(u, { unit: u, parent: u ? r.ev.parent_unit_id ?? null : null, depth: 0, rows: [] });
    groups.get(u)!.rows.push(r);
  }
  for (const g of groups.values()) {
    let d = g.unit ? 1 : 0;
    let p = g.parent;
    const seen = new Set<string>();
    while (p && parents.has(p) && !seen.has(p)) { seen.add(p); d++; p = parents.get(p) ?? null; }
    g.depth = d;
  }
  return [...groups.values()];
}

export function elapsed(t0: string | undefined, t: string): string {
  if (!t0) return "";
  const s = Math.max(0, Math.floor((Date.parse(t) - Date.parse(t0)) / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

export function jsonPreview(v: unknown, n = 120): string {
  let s = "";
  try { s = JSON.stringify(v) ?? ""; } catch { s = String(v); }
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

/** Outcome folded from the events themselves, so a live run updates without the index. */
export function runOutcome(events: VsmEvent[]) {
  const fin = [...events].reverse().find((e) => e.type === "run_finished");
  const tests = events.find((e) => e.type === "tests_checked");
  const frz = events.find((e) => e.type === "freeze_done");
  // Unit runs: the worker's model (the charter and reviewer calls start their own sessions too).
  const work = events.find((e) => e.type === "call_started" && e.data.purpose === "work");
  const session = work
    ? events.find((e) => e.type === "session_started" && e.call_id === work.call_id)
    : events.find((e) => e.type === "session_started");
  return {
    status: (fin?.data.status as string | undefined) ?? null,
    model: (fin?.data.model as string | undefined) ?? (session?.data.model as string | undefined),
    cost: fin?.data.cost_usd as number | undefined,
    tokens: fin?.data.tokens as Record<string, number> | undefined,
    turns: fin?.data.turns as number | undefined,
    duration: fin?.data.duration_s as number | undefined,
    tests: tests ? { passed: tests.data.passed as number, total: tests.data.total as number } : undefined,
    diff: frz ? { files: frz.data.files_changed as number, add: frz.data.lines_added as number, del: frz.data.lines_deleted as number } : undefined,
  };
}
