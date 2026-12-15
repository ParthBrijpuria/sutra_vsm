// One mode: the S-tag of every event, decision card and Regulation panel. The ONE mapping the UI uses.
// Colours: the --sys-* tokens in ui/tokens.css (light + dark). Shared by the VSM tab, Timeline, Decisions,
// Regulation and the run card glyph. An event may carry its own tag in data.s (unit_choice, unit_choice_checked).
import type { VsmEvent } from "../api";

export type STag = "S1" | "S2" | "S3" | "S3*" | "S4" | "S5" | "alarm" | "none";
export const STAGS: STag[] = ["S5", "S4", "S3", "S3*", "S2", "S1", "alarm"];

export const STAG_NAME: Record<STag, string> = {
  S5: "Policy", S4: "Intelligence", S3: "Control", "S3*": "Audit", S2: "Coordination", S1: "Operations",
  alarm: "Algedonic", none: "Kernel",
};

/** CSS variable names for a tag: fg colour and background. */
export function stagVar(t: STag): { fg: string; bg: string } {
  const k = t === "S3*" ? "s3x" : t === "alarm" ? "alarm" : t === "none" ? "none" : t.toLowerCase();
  return { fg: `var(--sys-${k})`, bg: `var(--sys-${k}-bg)` };
}

const BY_TYPE: Record<string, STag> = {
  // S5: identity, charter, policy, rulings, the kernel's check of a unit's choice
  charter_set: "S5", charter_repair: "S5", invented_scope: "S5", uncovered_goal: "S5", functions_table: "S5",
  function_routed: "S5", unit_report: "S5", human_answer: "S5", needs_human: "S5", unit_choice_checked: "S5",
  restructure_checked: "S5",
  // S4: outside and future: proposals, diagnoses, requirement changes, models of the work
  activities_proposed: "S4", activities_accepted: "S4", drivers_set: "S4", diagnosis: "S4",
  requirement_received: "S4", restructure_proposed: "S4", replan: "S4", rework_sent: "S4",
  integration_round: "S4",
  // S3: inside and now: resources, carves, commitments, structure choices, guards
  unit_choice: "S3", unfold_decision: "S3", work_mode_chosen: "S3", budget_carved: "S3", budget_moved: "S3",
  budget_returned: "S3", over_carve: "S3", commitment_sample: "S3", renegotiation: "S3", child_decision: "S3",
  load_sample: "S3", guard_blocked: "S3", health_signal: "S3", limits_set: "S3", restructure_applied: "S3",
  restructure_rolled_back: "S3", unit_paused: "S3", unit_resumed: "S3", parent_context: "S3", task_waiting: "S3",
  cancel_propagated: "S3", read_outside_packet: "S3", config_file_written: "S3",
  // S3*: audit: code checks, reviewer, spot checks, mismatches
  check_result: "S3*", review_findings: "S3*", audit_verdict: "S3*", spot_check: "S3*", report_mismatch: "S3*",
  task_check: "S3*", tests_checked: "S3*", gap_planted: "S3*",
  // S2: coordination: interfaces, contracts, plan, merges
  plan_proposed: "S2", plan_accepted: "S2", interface_proposed: "S2", interface_decided: "S2",
  interface_notified: "S2", registry_version: "S2", merge_done: "S2", merge_conflict: "S2", task_requeued: "S2",
  // S1: operations: work, tasks, child units
  worker_result: "S1", task_started: "S1", task_finished: "S1", task_status: "S1", task_rework: "S1",
  task_blocked: "S1", child_report: "S1", unit_created: "S1", parent_fix: "S1",
  // algedonic
  alarm_raised: "alarm", alarm_routed: "alarm", alarm_resolved: "alarm",
};

const CALL_ROLE: Record<string, STag> = {
  charter: "S5", work: "S1", task: "S1", review: "S3*", activities: "S4", drivers: "S4", s4: "S4",
  plan: "S2", contracts: "S2", decide: "S2", renegotiate: "S3", choose: "S3", diagnosis: "S4",
};

export function stagOf(e: Pick<VsmEvent, "type" | "data"> & { task_id?: string | null }): STag {
  const own = (e.data as Record<string, unknown> | undefined)?.s;
  if (typeof own === "string" && (STAGS as string[]).includes(own)) return own as STag;
  if (BY_TYPE[e.type]) return BY_TYPE[e.type];
  if (e.type === "call_started" || e.type === "call_finished") {
    const purpose = String((e.data as Record<string, unknown>)?.purpose ?? (e.data as Record<string, unknown>)?.kind ?? "");
    if (CALL_ROLE[purpose]) return CALL_ROLE[purpose];
  }
  if (e.task_id) return "S1"; // agent events inside a task's call
  return "none";
}

// --- B2 additions (kept in one block so other parts can extend the tables above without clashing) ---

Object.assign(BY_TYPE, {
  s4_triggered: "S4", s4_proposal: "S4", s5_decision: "S5", s4_action_failed: "S5", unit_status: "S3", fix_skipped: "S3", task_promoted: "S3", s4_scan: "S4", unit_started: "S1", unit_finished: "S1", orggraph_version: "S3", permission_denied: "S3",
} satisfies Record<string, STag>);
Object.assign(CALL_ROLE, {
  registry: "S2", contract: "S2", chooser: "S3", s5: "S5", alarm: "alarm",
} satisfies Record<string, STag>);

/** The tag of the call an event belongs to, from its call_started purpose: agent events (tool calls,
 *  messages, thinking) carry a call_id but no purpose of their own. */
export function callPurposes(events: Pick<VsmEvent, "type" | "call_id" | "data">[]): Map<string, string> {
  const m = new Map<string, string>();
  for (const e of events) {
    if (e.type === "call_started" && e.call_id) {
      const d = (e.data ?? {}) as Record<string, unknown>;
      const p = d.purpose ?? d.kind;
      if (typeof p === "string") m.set(e.call_id, p);
    }
  }
  return m;
}

/** stagOf, plus the call's purpose for agent events inside a call. Build once per event list. */
export function stagResolver(events: Pick<VsmEvent, "type" | "call_id" | "data">[]) {
  const purposes = callPurposes(events);
  return (e: Pick<VsmEvent, "type" | "data"> & { task_id?: string | null; call_id?: string | null }): STag => {
    const own = stagOf(e);
    if (own !== "none" || !e.call_id) return own;
    const p = purposes.get(e.call_id);
    return (p && CALL_ROLE[p]) || "none";
  };
}

/** Every system tag seen in a run's events (the run card glyph, when events are at hand). */
export function systemsOf(events: Pick<VsmEvent, "type" | "call_id" | "data" | "task_id">[]): Set<STag> {
  const tag = stagResolver(events);
  const out = new Set<STag>();
  for (const e of events) {
    const t = tag(e);
    if (t !== "none") out.add(t);
  }
  return out;
}
