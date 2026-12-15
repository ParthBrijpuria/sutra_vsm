// UI v3 Timeline: one quiet line per step (DESIGN.md §4, Run page). A model call (call_started …
// call_finished, with everything that happened inside it) collapses to ONE step; every other row is a
// step of its own. Each step has a plain-English line, a state (done = tick, running = live dot, failed
// = red dot) and the row its line opens in the detail drawer. Pure, no React.
import type { VsmEvent } from "../../api";
import type { Row } from "../../lib/timeline";
import { eventAction, eventSummary, isErrorEvent, shortUnit } from "./events";

export type StepState = "done" | "running" | "stopped" | "failed" | "error" | "plain";

export interface Step {
  key: string;
  /** "call" = a collapsed model call; "event" = a single row. */
  kind: "call" | "event";
  rows: Row[];
  /** The row the line opens (the call_finished row when there is one). */
  head: Row;
  state: StepState;
  text: string;
  /** Muted second part of the line (the latest thing inside a running call). */
  note?: string;
  /** Highest seq in the step: what "newest" means. */
  last: number;
}

/** call_id → its call_started / call_finished events, from the whole stream (filters may hide them). */
export interface CallIndex {
  started: Map<string, VsmEvent>;
  finished: Map<string, VsmEvent>;
}

export function callIndex(events: VsmEvent[]): CallIndex {
  const started = new Map<string, VsmEvent>();
  const finished = new Map<string, VsmEvent>();
  for (const e of events) {
    if (!e.call_id) continue;
    if (e.type === "call_started" && !started.has(e.call_id)) started.set(e.call_id, e);
    if (e.type === "call_finished") finished.set(e.call_id, e);
  }
  return { started, finished };
}

// purpose → [done, running] in plain words
const PURPOSE: Record<string, [string, string]> = {
  charter: ["Wrote down what the unit must do", "Writing down what the unit must do"],
  activities: ["Listed the parts of the work", "Listing the parts of the work"],
  drivers: ["Mapped how the parts depend on each other", "Mapping how the parts depend on each other"],
  registry: ["Set the shared interfaces", "Setting the shared interfaces"],
  contract: ["Agreed an interface", "Agreeing an interface"],
  contracts: ["Agreed the interfaces", "Agreeing the interfaces"],
  work: ["Did the work", "Doing the work"],
  plan: ["Planned the tasks", "Planning the tasks"],
  review: ["Reviewed the work", "Reviewing the work"],
  s4: ["Looked for a better plan", "Looking for a better plan"],
  decide: ["Made a decision", "Making a decision"],
  choose: ["Chose how to do the work", "Choosing how to do the work"],
  renegotiate: ["Asked for more budget or time", "Asking for more budget or time"],
  diagnosis: ["Looked into a problem", "Looking into a problem"],
};

/** "Did the work" / "Doing the work", with the task and round when there is one. */
export function callLine(start: VsmEvent | undefined, any: VsmEvent, running: boolean): string {
  const d = start?.data ?? any.data ?? {};
  const purpose = String(d.purpose ?? "");
  const task = any.task_id ?? start?.task_id;
  let text: string;
  if (purpose === "task" && task) text = running ? `Working on task ${task}` : `Did task ${task}`;
  else if (PURPOSE[purpose]) text = PURPOSE[purpose][running ? 1 : 0];
  else text = purpose ? (running ? `Running the ${purpose} call` : `Finished the ${purpose} call`) : running ? "Working" : "Finished a call";
  const round = typeof d.round === "number" ? d.round : null;
  if (round && round > 0) text += ` (round ${round + 1})`;
  return text;
}

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const clip = (s: string, n = 140) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

/** A plain line for one event: a short sentence for the common ones, else its summary. */
export function stepLine(ev: VsmEvent, result?: VsmEvent): string {
  const d = ev.data ?? {};
  switch (ev.type) {
    // setup lines: plain words; the raw values stay one click away in the detail drawer
    case "run_started":
      return "The run started.";
    case "unit_started":
      return "The unit started.";
    case "sandbox_created":
      return "Set up its own work folder.";
    case "limits_set":
      return "Set its time and memory limits.";
    case "unit_finished":
      return d.status === "done" ? "Finished its work." : `Stopped: ${String(d.status ?? "unknown")}${d.detail ? `, ${d.detail}` : ""}.`;
    case "audit_verdict":
      return d.passed ? "The audit passed." : `The audit failed${Array.isArray(d.reasons) && d.reasons.length ? `: ${d.reasons.join("; ")}` : "."}`;
    case "check_result":
      return `Check ${d.name ?? ""} ${d.passed ? "passed" : "failed"}${d.detail ? `: ${d.detail}` : "."}`.replace("  ", " ");
    case "task_finished":
      return `Task ${ev.task_id ?? d.task_id ?? ""} ${d.status === "done" ? "is done" : `stopped (${d.status ?? "unknown"})`}${d.summary ? `: ${clip(String(d.summary))}` : "."}`;
    case "needs_human":
      return "Asked you a question.";
    case "human_answer":
      return "You answered.";
    case "run_finished":
      return `The run ${d.status === "done" ? "finished" : `ended: ${d.status ?? "unknown"}`}${d.detail ? `, ${d.detail}` : "."}`;
    case "tool_call": {
      const s = eventSummary(ev) || ev.summary || "";
      return result?.data?.is_error ? `${String(d.tool ?? "Tool")} failed: ${s}` : s;
    }
    case "alarm_raised":
      return `${d.suppressed ? "An alarm was held back" : "Raised an alarm"}: ${String(d.text ?? d.type ?? "no detail")}`;
    case "alarm_routed":
      return `Sent the alarm to ${d.to_unit ? shortUnit(String(d.to_unit)) : "you"}.`;
    case "alarm_resolved":
      return `The alarm was resolved${d.action ? `: ${d.action}` : "."}`;
    default:
      return eventSummary(ev) || ev.summary || cap(eventAction(ev));
  }
}

const DONE_TYPES = new Set(["unit_finished", "audit_verdict", "check_result", "task_finished", "task_check", "spot_check", "run_finished", "tests_checked"]);

function eventState(ev: VsmEvent, result?: VsmEvent): StepState {
  if (isErrorEvent(ev, result)) return "error";
  const d = ev.data ?? {};
  if (!DONE_TYPES.has(ev.type)) return "plain";
  if (ev.type === "unit_finished" || ev.type === "task_finished") return d.status === "done" ? "done" : "plain";
  if (ev.type === "run_finished") return d.status === "done" ? "done" : "error";
  if (ev.type === "tests_checked") return d.total != null && d.passed === d.total ? "done" : "plain";
  return d.passed ? "done" : "plain";
}

/** Steps for one unit group, in first-appearance order. Rows of a call (anywhere in the group, so
 *  parallel workers interleaving still collapse) join the step of their first row, when the group
 *  shows that call's start or finish; otherwise each row is its own step. */
export function buildSteps(rows: Row[], calls: CallIndex, live: boolean): Step[] {
  const callable = new Set<string>();
  for (const r of rows) if (r.ev.call_id && (r.ev.type === "call_started" || r.ev.type === "call_finished")) callable.add(r.ev.call_id);
  const steps: Step[] = [];
  const byCall = new Map<string, Step>();
  for (const r of rows) {
    const cid = r.ev.call_id;
    if (cid && callable.has(cid)) {
      const s = byCall.get(cid);
      if (s) { s.rows.push(r); s.last = Math.max(s.last, r.ev.seq); continue; }
      const step: Step = { key: "c" + r.ev.seq, kind: "call", rows: [r], head: r, state: "plain", text: "", last: r.ev.seq };
      byCall.set(cid, step);
      steps.push(step);
      continue;
    }
    steps.push({ key: "e" + r.ev.seq, kind: "event", rows: [r], head: r, state: eventState(r.ev, r.result), text: stepLine(r.ev, r.result), last: r.ev.seq });
  }
  for (const [cid, s] of byCall) {
    const fin = calls.finished.get(cid);
    const start = calls.started.get(cid);
    const finRow = s.rows.find((r) => r.ev.type === "call_finished");
    s.head = finRow ?? s.rows[s.rows.length - 1];
    if (fin) {
      const bad = !!fin.data?.is_error || (fin.data?.status != null && fin.data.status !== "ok" && fin.data.status !== "done");
      s.state = bad ? "failed" : "done";
      s.text = callLine(start, fin, false) + (bad ? ` (${String(fin.data?.status ?? "failed")})` : "");
    } else {
      s.state = live ? "running" : "stopped";
      s.text = callLine(start, s.head.ev, live) + (live ? "" : " (no finish recorded)");
      const latest = [...s.rows].reverse().find((r) => r.ev.type !== "call_started" && r.ev.type !== "session_started");
      if (live && latest) s.note = clip(stepLine(latest.ev, latest.result), 100);
    }
  }
  return steps;
}

/** The key of the newest running step (only it sweeps), or null. */
export function newestRunning(groups: Step[][]): string | null {
  let best: Step | null = null;
  for (const g of groups) for (const s of g) if (s.state === "running" && (!best || s.last > best.last)) best = s;
  return best?.key ?? null;
}
