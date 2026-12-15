// Step-by-step replay. A step is one meaningful structural or system event, never agent tokens:
// the diagram is rebuilt from the prefix up to and including the step's event (model.ts).
//
// The step filter (isStep):
//   - only kernel events (src "ours");
//   - structure: unit_started, unit_created, orggraph_version, restructure_proposed/checked/applied/rolled_back;
//   - the unit's choice: unit_choice, unit_choice_checked, and for old runs unfold_decision / work_mode_chosen;
//   - S5: charter_set, functions_table, s5_decision; S4: diagnosis, requirement_received, s4_proposal, s4_scan;
//   - S3: budget_carved/moved/returned, health_signal; S3*: audit_verdict, spot_check, report_mismatch,
//     review_findings; S2: plan_accepted, interface_proposed/decided, registry_version, merge_done;
//   - S1: task_started, task_finished, task_rework, child_report, unit_report, integration_round;
//   - algedonic: alarm_raised, alarm_resolved; the end: run_finished.
// Left out (too many, no structural change): call_*, task_status, commitment_sample, load_sample,
// check_result, task_check, agent events, and anything not listed.
import type { VsmEvent } from "./types";

export const STEP_TYPES: ReadonlySet<string> = new Set([
  "unit_started", "unit_created", "orggraph_version",
  "restructure_proposed", "restructure_checked", "restructure_applied", "restructure_rolled_back",
  "unit_choice", "unit_choice_checked", "unfold_decision", "work_mode_chosen",
  "charter_set", "functions_table", "s5_decision",
  "diagnosis", "requirement_received", "s4_proposal", "s4_scan",
  "budget_carved", "budget_moved", "budget_returned", "health_signal",
  "audit_verdict", "spot_check", "report_mismatch", "review_findings",
  "plan_accepted", "interface_proposed", "interface_decided", "registry_version", "merge_done",
  "task_started", "task_finished", "task_rework", "child_report", "unit_report", "integration_round",
  "alarm_raised", "alarm_resolved",
  "run_finished",
]);

export function isStep(e: Pick<VsmEvent, "src" | "type">): boolean {
  return e.src === "ours" && STEP_TYPES.has(e.type);
}

/** Indices (into `events`) of the step events, in order. */
export function stepIndices(events: VsmEvent[]): number[] {
  const out: number[] = [];
  for (let i = 0; i < events.length; i++) if (isStep(events[i])) out.push(i);
  return out;
}

/** How many events to fold for step k (1-based, 0 = before anything). Step K (the last) folds
 *  every event, so trailing costs and statuses after the last step still count. */
export function cutForStep(steps: number[], k: number, total: number): number {
  if (k <= 0 || !steps.length) return k <= 0 ? 0 : total;
  if (k >= steps.length) return total;
  return steps[k - 1] + 1;
}

/** The step at or before event index `cut - 1` (inverse of cutForStep, for following a live tail). */
export function stepForCut(steps: number[], cut: number): number {
  let k = 0;
  for (let i = 0; i < steps.length && steps[i] < cut; i++) k = i + 1;
  return k;
}

/** Segments of the progress bar: at most `max`, each covering a run of steps [from, to]. */
export function segments(total: number, max = 48): { from: number; to: number }[] {
  if (total <= 0) return [];
  const n = Math.min(total, max);
  const out: { from: number; to: number }[] = [];
  for (let i = 0; i < n; i++) {
    const from = Math.floor((i * total) / n) + 1;
    const to = Math.floor(((i + 1) * total) / n);
    out.push({ from, to });
  }
  return out;
}

/** "c2 · plan accepted: 3 tasks · width 2" */
export function stepLabel(e: VsmEvent, rootId: string | null): string {
  const who = !e.unit_id ? "run" : e.unit_id === rootId ? "root" : rootId && e.unit_id.startsWith(rootId + ".") ? e.unit_id.slice(rootId.length + 1) : e.unit_id;
  const what = e.type.replace(/_/g, " ");
  const s = (e.summary || "").split("\n")[0];
  return `${who}${e.task_id ? " " + e.task_id : ""} · ${what}${s ? ": " + (s.length > 90 ? s.slice(0, 89) + "…" : s) : ""}`;
}
