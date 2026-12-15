// Pure run-page helpers (no React): header summary and tab visibility (DESIGN.md §3, §4.3).
import type { RunDetail, VsmEvent } from "../api";
import { buildDecisions } from "./rc/decisions";
import { runLabel } from "../components/common";
import { RUN_TABS, RUN_TAB_LABELS, type RunTab } from "../lib/router";
import { runOutcome } from "../lib/timeline";
import { choicePast, toolOf } from "../lib/choice";

/** The root's choice: its last accepted unit_choice (one mode), else the old structure word. */
function rootChoice(events: VsmEvent[], u: RunDetail["unit"]): string | null {
  if (!u) return null;
  const checked = [...events].reverse().find((e) => e.type === "unit_choice_checked" && (e.data?.unit_id ?? e.unit_id) === u.unit_id &&
    (e.data?.accepted || e.data?.next === "fallback"));
  const tool = checked ? (checked.data.accepted ? toolOf(checked.data.tool) : "work_myself") : toolOf(u.work_mode?.mode);
  return tool ? choicePast(tool) : null;
}

/** Event types that count as a "decision" (Decisions tab + its count). */
export const DECISION_TYPES = new Set([
  "unit_choice", "unit_choice_checked", "work_mode_chosen", "unfold_decision", "child_decision", "interface_decided", "plan_accepted",
  "s4_proposal", "s5_decision", "restructure_proposed", "restructure_applied", "restructure_rolled_back",
  "renegotiation", "human_answer",
]);

/** Event types that count toward the Regulation tab badge (open alarms). */
export const ALARM_TYPES = new Set(["alarm_raised"]);

export interface RunSummary {
  title: string;
  goal: string;
  status: string | null;
  mode: string | null;
  depth: number | null;
  units: number;
  spent: number | null;
  budget: number | null;
  duration: number | null;
  startedAt: string | null;
  model: string | null;
  task: string | null;
}

/** Everything the run header shows, derived from detail + events (works while live). */
export function runSummary(detail: RunDetail, events: VsmEvent[]): RunSummary {
  const h = detail.header ?? {};
  const u = detail.unit;
  const o = runOutcome(events);
  const started = events.filter((e) => e.type === "unit_started");
  const ids = new Set(started.map((e) => e.unit_id).filter(Boolean));
  const depths = started.map((e) => (typeof e.data?.depth === "number" ? (e.data.depth as number) : e.parent_unit_id ? 1 : 0));
  const first = events[0]?.time ?? null;
  const last = events.at(-1)?.time ?? null;
  const elapsed = first && last ? Math.max(0, (Date.parse(last) - Date.parse(first)) / 1000) : null;
  const title = runLabel(h.task, h.title) ?? u?.goal?.split("\n")[0] ?? detail.run_id.slice(0, 8);
  return {
    title,
    goal: (u?.charter?.goal || u?.goal || h.title || title || "").trim(),
    status: u?.status ?? o.status,
    // The root's own choice, in words ("divided into viable units"); plain runs (Stage 0) say so.
    mode: rootChoice(events, u) ?? (h.mode === "plain" ? "plain" : null),
    depth: depths.length ? Math.max(...depths) : null,
    units: ids.size,
    // Same source as the v1 Budget card: the report's whole-tree spend once finished.
    spent: u?.report?.spend?.spent_usd ?? u?.spent_usd ?? o.cost ?? null,
    budget: u?.budget?.budget_usd ?? (typeof h.budget_usd === "number" ? h.budget_usd : null),
    // Wall-clock time (agent time alone is in the Raw tab's run details).
    duration: u?.report?.spend?.elapsed_s ?? elapsed ?? o.duration ?? null,
    startedAt: first,
    model: o.model ?? h.model_requested ?? null,
    task: h.task ?? null,
  };
}

export interface RunTabInfo {
  id: RunTab;
  label: string;
  count?: number;
}

/** Tabs to show for this run, in order (§3): VSM (first, the default), Overview, Organisation, Timeline, Deliverable and Raw
 *  always; Decisions when there is any decision (always for unit runs); Regulation for unit runs.
 *  `seen` keeps a tab once shown, so tabs never disappear mid-session. */
export function visibleRunTabs(detail: RunDetail, events: VsmEvent[], seen?: Set<RunTab>): RunTabInfo[] {
  const isUnit = !!detail.unit;
  // The count matches the cards the Decisions tab shows, not the raw decision events.
  const decisions = buildDecisions(events).length;
  const alarms = events.filter((e) => ALARM_TYPES.has(e.type)).length;
  const show: Record<RunTab, boolean> = {
    vsm: true,
    overview: true,
    organisation: true,
    timeline: true,
    decisions: isUnit || decisions > 0,
    regulation: isUnit,
    deliverable: true,
    raw: true,
  };
  return RUN_TABS.filter((t) => show[t] || seen?.has(t)).map((t) => {
    seen?.add(t);
    const count = t === "decisions" ? decisions : t === "regulation" ? alarms : undefined;
    return { id: t, label: RUN_TAB_LABELS[t], count };
  });
}

/** Full-bleed tabs (no 1200px max width). */
export const WIDE_TABS = new Set<RunTab>(["vsm", "organisation", "timeline"]);
