// Pure event helpers shared by the v2 Timeline/Raw tabs and the v1 Timeline (no React).
// One plain line per event, its kind (for filters) and whether it is an error.
// Every field is guarded: events come from many stages and partial payloads must never throw
// (real run 830da318 has integration_round events with fix_tasks and no fix_units).
import type { VsmEvent } from "../../api";
import { choicePhrase, toolOf } from "../../lib/choice";
import { decisionStep } from "../../lib/restructure";
import { checkText, decisionText, fixText, overText, triggerText } from "../../lib/unfold";

type Data = VsmEvent["data"];
const arr = (v: unknown): any[] => (Array.isArray(v) ? v : []);
const join = (...parts: unknown[]) => parts.filter((p) => p != null && p !== "" && p !== false).join(" · ");
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** Row labels that differ from the type in words (old structure events say what they were). */
const ACTION_LABEL: Record<string, string> = {
  unit_choice: "unit choice", unit_choice_checked: "choice checked", work_mode_chosen: "structure chosen",
  unfold_decision: "structure evidence",
};

/** Short action label for a row: the tool name for tool calls, else the type in words. */
export function eventAction(ev: VsmEvent): string {
  if (ev.type === "tool_call") return String(ev.data?.tool ?? "tool");
  return ACTION_LABEL[ev.type] ?? ev.type.replace(/_/g, " ");
}

const count = (v: unknown) => (Array.isArray(v) ? v.length : typeof v === "number" ? v : null);

/** The one-line summary for an event (may throw on very odd payloads: use eventSummary). */
export function rawEventSummary(event: VsmEvent): string {
  const { unit_id, type, summary } = event;
  const d: Data = event.data ?? {};
  const id = d.unit_id;
  switch (type) {
    case "unit_created": return join(id, d.title, d.attempt != null && "attempt " + d.attempt, d.path && d.depth != null && "depth " + d.depth);
    case "cancel_propagated": return join(d.by, d.reason, arr(d.units).join(", "), num(d.killed) != null && d.killed + " processes killed");
    case "parent_context": return join(id, d.purpose, d.children != null && d.children + " children",
      d.prompt_tokens != null && d.prompt_tokens + " estimated tokens",
      d.tokens_in == null ? "usage unavailable" : d.tokens_in + " input tokens");
    case "alarm_raised": return join(d.alarm_id, id, d.type, d.source, d.text, d.suppressed && "suppressed");
    case "alarm_routed": return join(d.alarm_id, d.to_unit, "level " + (d.level ?? "human"));
    case "alarm_resolved": return join(d.alarm_id, d.by, d.action);
    case "s4_triggered": return join(id, d.trigger);
    case "s4_proposal": return join(id, d.n != null && "#" + d.n, d.action, d.why);
    case "s5_decision": return join(id, d.subject, d.decision, d.rule, d.detail);
    case "functions_table": return join(d.version != null && "v" + d.version, arr(d.rows).length + " units");
    case "unit_status": return join(id, d.status);
    case "budget_carved": return join(id, d.usd != null && "$" + d.usd, d.attempt != null && "attempt " + d.attempt);
    case "budget_returned": {
      const returned = num(d.returned) ?? 0;
      return join(id, d.spent != null && "spent $" + d.spent, (returned < 0 ? "overspent" : "returned") + " $" + Math.abs(returned),
        (num(d.over_usd) ?? 0) > 0 && "overspent $" + d.over_usd);
    }
    case "over_carve": return join(id, overText(d));
    case "child_decision": return join(id, decisionText(d), d.reason);
    case "parent_fix": return fixText(d);
    case "integration_round": {
      // Unfold parents list fix_units; delegate units list fix_tasks (no fix_units at all).
      const units = arr(d.fix_units).map((f) => (f?.unit_id === unit_id ? "Parent fix · " + arr(f?.paths).join(", ") : f?.unit_id));
      const tasks = arr(d.fix_tasks).map((t) => "fix " + t?.task_id);
      return join("Round " + (d.round ?? "?"), ...units, ...tasks);
    }
    case "orggraph_version": return join(d.version != null && "v" + d.version, d.orggraph?.units && arr(d.orggraph.units).length + " units", d.op, d.reason, d.approved_by);
    case "unit_paused": return join(id, d.safe === false ? "Pause failed" : "Paused", d.reason);
    case "unit_resumed": return join(id, d.reason, arr(d.lost).length && arr(d.lost).length + " files changed");
    case "activities_proposed": return join("Round " + (d.round ?? "?"), arr(d.activities).length + " activities", arr(d.errors).length + " errors");
    case "activities_accepted": return arr(d.activities).map((a) => a?.name).filter(Boolean).join(" · ") || summary;
    case "drivers_set": return join(arr(d.drivers).length + " activities", (d.coupling?.total ?? 0) + " coupling links");
    case "unfold_decision": return d.reason ?? summary;
    case "unit_choice": {
      const tool = toolOf(d.tool);
      return join(d.when === "mid_work" && "mid-work", d.when === "mid_work" && d.by && d.by !== id && d.by, d.by === "kernel" && "kernel",
        choicePhrase(tool, count(tool === "divide" ? d.parts : d.tasks)), d.forced && "forced", d.attempt > 1 && "try " + d.attempt, d.reason);
    }
    case "unit_choice_checked": {
      const fails = arr(d.rules).filter((r) => r?.hard && !r?.passed).map((r) => r?.rule);
      return join(choicePhrase(toolOf(d.tool)), d.accepted ? "accepted" : "refused", !d.accepted && (d.refused || fails.join(", ")),
        d.next === "re_choose" ? "choose again" : d.next === "fallback" ? "fallback: work itself" : null);
    }
    case "registry_version": return join(d.version != null && "v" + d.version, d.reason);
    case "interface_notified": return join(d.interface + (d.version != null ? " v" + d.version : ""), arr(d.units).join(", "),
      arr(d.pushed).length && "Pushed to " + arr(d.pushed).join(", "));
    case "commitment_sample": return join(id, d.done != null && d.done + "/" + d.total + " done", num(d.spend) != null && Math.round(100 * d.spend) + "% spent");
    case "renegotiation": return join(id, d.action, triggerText(d), d.usd == null ? null : "$" + d.usd, d.reason);
    case "child_report": return join(id, d.status, d.detail || d.report?.summary);
    case "spot_check": return join(id, d.passed ? "Pass" : "MISMATCH", checkText(d), d.detail);
    default: return decisionStep(event) ?? summary ?? "";
  }
}

/** Safe summary: never throws, falls back to the event's own summary line. */
export function eventSummary(event: VsmEvent): string {
  try {
    return rawEventSummary(event);
  } catch {
    return event.summary ?? "";
  }
}

/** True for events that mean something went wrong (red row). */
export function isErrorEvent(ev: VsmEvent, result?: VsmEvent): boolean {
  const d = ev.data ?? {};
  return !!(ev.type === "permission_denied" || d.is_error || result?.data?.is_error ||
    (ev.type === "spot_check" && !d.passed) || ev.type === "over_carve" ||
    (ev.type === "child_decision" && d.action === "fail") ||
    (ev.type === "parent_fix" && d.status !== "done") ||
    (ev.type === "budget_returned" && ((num(d.returned) ?? 0) < 0 || (num(d.over_usd) ?? 0) > 0)) ||
    (ev.type === "audit_verdict" && d.passed === false) ||
    (ev.type === "check_result" && d.passed === false) ||
    (ev.type === "task_check" && d.passed === false) ||
    (ev.type === "restructure_rolled_back") ||
    (ev.type === "alarm_raised" && !d.suppressed) ||
    (ev.type === "unit_choice_checked" && d.accepted === false) ||
    ["guard_blocked", "report_mismatch", "infra_error", "auth_error", "usage_limited", "config_file_written"].includes(ev.type));
}

// --- kinds (Timeline filter) -------------------------------------------------------------------

export const EVENT_KINDS = ["calls", "audit", "decisions", "alarms", "health", "restructure", "budget", "guard", "human", "units", "other"] as const;
export type EventKind = (typeof EVENT_KINDS)[number];

export const KIND_LABELS: Record<EventKind, string> = {
  calls: "Calls", audit: "Audit", decisions: "Decisions", alarms: "Alarms", health: "Health",
  restructure: "Restructure", budget: "Budget", guard: "Guard", human: "Human", units: "Units", other: "Other",
};

const KIND_OF: Record<string, EventKind> = {};
const put = (kind: EventKind, types: string) => types.split(/\s+/).filter(Boolean).forEach((t) => (KIND_OF[t] = kind));
put("calls", "call_started call_finished session_started message thinking tool_call tool_result limit_info final notice other followup_sent worker_result task_started task_finished task_status read_outside_packet merge_done");
put("audit", "check_result review_findings audit_verdict rework_sent task_check task_rework spot_check integration_round parent_fix report_mismatch tests_checked unit_report child_report");
put("decisions", "unit_choice unit_choice_checked work_mode_chosen unfold_decision child_decision interface_decided interface_proposed plan_proposed plan_accepted s4_triggered s4_proposal s5_decision renegotiation activities_proposed activities_accepted drivers_set replan registry_version interface_notified charter_set charter_repair invented_scope");
put("alarms", "alarm_raised alarm_routed alarm_resolved");
put("health", "health_signal diagnosis");
put("restructure", "restructure_proposed restructure_checked restructure_applied restructure_rolled_back orggraph_version unit_paused unit_resumed functions_table");
put("budget", "budget_carved budget_returned over_carve commitment_sample load_sample parent_context limits_set");
put("guard", "guard_blocked permission_denied config_file_written");
put("human", "needs_human human_answer run_resumed requirement_added cancel_propagated");
put("units", "run_started unit_started unit_created unit_status unit_finished run_finished sandbox_created sandbox_deleted freeze_done run_closed gap_planted usage_limited auth_error infra_error");

export function eventKind(ev: VsmEvent): EventKind {
  return KIND_OF[ev.type] ?? "other";
}

/** Short unit label: the last part of a dotted id ("u-830da318.c2" → "c2"); the root keeps its id. */
export function shortUnit(id: string | null | undefined): string {
  if (!id) return "run";
  const parts = id.split(".");
  return parts.length > 1 ? parts.slice(1).join(".") : id;
}
