// Pure helpers for the run side panel, the header's "part 2 of 3" and the run's decision card.
// Everything is derived from RunDetail (the folded unit tree) and the events. No React.
import type { RunDetail, Unit, VsmEvent } from "../../api";
import { choiceTag, toolOf } from "../../lib/choice";
import { statusTone } from "../../ui/format";
import { foldAlarms, isOpen } from "../lib/regulation";
import { clip, indexUnits, shortUnit, unitMode, unitTasks, unitTitle, type UnitIndex } from "../rc/model";

const FINISHED_OK = new Set(["done", "ok", "passed", "absorbed"]);
const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

export interface StructureTask { id: string; title: string; status: string | null; worker: string | null }
export interface StructureRow {
  id: string;
  short: string;
  name: string;
  depth: number;
  /** null = still working. */
  status: string | null;
  /** What it is doing: "hands out · 4 tasks", "divides · 3 units", "itself". */
  doing: string;
  tasks: StructureTask[];
  paused: boolean;
}

/** The unit's latest accepted choice (one mode), else its structure word. */
function unitChoice(u: Unit, events: VsmEvent[]): string {
  const checked = [...events].reverse().find((e) => e.type === "unit_choice_checked" && (e.data?.unit_id ?? e.unit_id) === u.unit_id &&
    (e.data?.accepted || e.data?.next === "fallback"));
  if (checked) return checked.data.accepted ? String(checked.data.tool ?? "") : "work_myself";
  return unitMode(u);
}

const liveStatus = (s: string | null | undefined) => (!s || s === "running" ? null : s);

export function structureRows(detail: RunDetail, events: VsmEvent[], idx: UnitIndex = indexUnits(detail.unit)): StructureRow[] {
  const root = idx.root?.unit_id;
  const paused = new Set<string>();
  for (const e of events) {
    const id = (e.data?.unit_id as string) ?? e.unit_id;
    if (!id) continue;
    if (e.type === "unit_paused") paused.add(id);
    if (e.type === "unit_resumed") paused.delete(id);
  }
  return idx.list.map((u) => {
    const choice = unitChoice(u, events);
    const tool = toolOf(choice);
    const tasks = tool === "hand_out" ? unitTasks(u) : [];
    const kids = u.children?.length ?? 0;
    const count = tool === "hand_out" && tasks.length ? plural(tasks.length, "task") : tool === "divide" && kids ? plural(kids, "unit") : "";
    return {
      id: u.unit_id,
      short: shortUnit(u.unit_id, root),
      name: unitTitle(idx, u.unit_id),
      depth: idx.depth.get(u.unit_id) ?? 0,
      status: liveStatus(u.status),
      doing: [choiceTag(choice) || "starting", count].filter(Boolean).join(" · "),
      tasks: tasks.map((t) => ({ id: t.id, title: t.title, status: liveStatus(t.status === "pending" ? "queued" : t.status), worker: t.worker })),
      paused: paused.has(u.unit_id),
    };
  });
}

export interface PlanPart { id: string; title: string; status: string | null; spent: number | null; carved: number | null }
export interface Plan {
  kind: "tasks" | "units" | "single" | "plain";
  parts: PlanPart[];
  done: number;
  spent: number | null;
  budget: number | null;
  note: string;
}

/** The root's plan: its tasks (hands out) or its children (divides), with spend where known. */
export function runPlan(detail: RunDetail, events: VsmEvent[], idx: UnitIndex = indexUnits(detail.unit), live = false): Plan {
  const u = idx.root;
  const spent = u?.report?.spend?.spent_usd ?? u?.spent_usd ?? null;
  const budget = u?.budget?.budget_usd ?? (typeof detail.header?.budget_usd === "number" ? detail.header.budget_usd : null);
  if (!u) return { kind: "plain", parts: [], done: 0, spent, budget, note: "A plain run: one worker, no units." };
  const tool = toolOf(unitChoice(u, events));
  let parts: PlanPart[] = [];
  let kind: Plan["kind"] = "single";
  if (tool === "divide" && u.children?.length) {
    kind = "units";
    parts = u.children.map((c) => {
      const ch = idx.child.get(c.unit_id);
      return {
        id: c.unit_id, title: unitTitle(idx, c.unit_id), status: liveStatus(c.status),
        spent: c.report?.spend?.spent_usd ?? ch?.spent_usd ?? c.spent_usd ?? null, carved: ch?.carved_usd ?? c.budget?.budget_usd ?? null,
      };
    });
  } else if (tool === "hand_out") {
    kind = "tasks";
    parts = unitTasks(u).map((t) => ({ id: t.id, title: t.title, status: liveStatus(t.status === "pending" ? "queued" : t.status), spent: null, carved: null }));
  }
  const done = parts.filter((p) => p.status && FINISHED_OK.has(p.status)).length;
  const status = u.status;
  const what = kind === "units" ? "units" : "tasks";
  const note =
    status === "needs_human" ? "Paused until you answer."
    : status && status !== "running" ? (FINISHED_OK.has(status) ? (parts.length ? `All ${plural(parts.length, what.slice(0, -1))} finished.` : "Finished.") : `Stopped: ${status.replaceAll("_", " ")}.`)
    : !parts.length ? (live ? "One worker does the work itself." : "One worker did the work itself.")
    : `${done} of ${plural(parts.length, what.slice(0, -1))} done.`;
  return { kind, parts, done, spent, budget, note };
}

/** "part 2 of 3" while the root is working on its parts; null when there is nothing to count. */
export function partLabel(plan: Plan): string | null {
  if (plan.parts.length < 2) return null;
  return `part ${Math.min(plan.parts.length, plan.done + 1)} of ${plan.parts.length}`;
}

export const dotTone = (status: string | null) => statusTone(status);

// --- the situation that needs the person ---------------------------------------------------------

export interface RunSituation {
  kind: "alarm" | "decision";
  /** Stable key, so a dismissed card stays dismissed for the same situation. */
  key: string;
  title: string;
  body: string;
  /** Which existing actions fit. */
  actions: ("require" | "cancel" | "rerun")[];
}

const BUDGET = new Set(["over_budget", "budget_short", "out_of_turns", "usage_limited"]);
const FAILED = new Set(["failed", "timed_out", "auth_error", "infra_error", "guard_blocked", "bad_answer"]);

/** One situation at most: an open alarm while the run works, or a finished run that stopped short.
 *  needs_human is the QuestionCard's job, cancelled was the person's own choice: neither shows here. */
export function runSituation(detail: RunDetail, events: VsmEvent[], live: boolean): RunSituation | null {
  const u = detail.unit;
  const status = u?.status ?? null;
  if (status === "needs_human") return null;
  if (live) {
    const open = foldAlarms(events).filter(isOpen).filter((a) => a.raised);
    const a = open.at(-1);
    if (!a) return null;
    const text = String(a.raised!.data?.text ?? a.raised!.data?.why ?? "A unit raised an alarm").replace(/\.$/, "");
    const who = shortUnit(a.raised!.data?.unit_id ?? a.raised!.unit_id, u?.unit_id);
    return {
      kind: "alarm", key: `alarm:${a.id}`, title: `${text}.`,
      body: `${who === "root" ? "The top unit" : `Unit ${who}`} raised it and its manager is handling it now. You can steer the run or stop it.`,
      actions: ["require", "cancel"],
    };
  }
  if (!status) return null;
  if (BUDGET.has(status)) {
    const spent = u?.report?.spend?.spent_usd ?? u?.spent_usd;
    return {
      kind: "decision", key: `status:${status}`,
      title: status === "out_of_turns" ? "The run ran out of turns." : status === "usage_limited" ? "The engine's usage limit stopped it." : "The run ran out of budget.",
      body: `It stopped before every check passed${spent != null ? ` after spending $${spent.toFixed(2)}` : ""}. The work so far is kept.`,
      actions: ["rerun"],
    };
  }
  if (FAILED.has(status)) {
    const open = u?.report?.open_issues ?? [];
    const issues = open.length;
    const first = open.map((x) => (typeof x === "string" ? x : String((x as any)?.text ?? (x as any)?.issue ?? ""))).find(Boolean);
    return {
      kind: "alarm", key: `status:${status}`,
      title: issues ? `The run failed with ${plural(issues, "open issue")}.` : "The run failed before it finished.",
      body: first ? `The first one: ${clip(first.split("\n")[0], 140)}` : "The final report on the Overview says what went wrong.",
      actions: ["rerun"],
    };
  }
  return null;
}
