// Shared bits for the run lists (Overview, Runs, Tasks): labels, tree shape, tests, filters.
import { GitFork, Network, Square, Workflow } from "lucide-react";
import type { RunRow } from "../api";
import { AUDIT_ONLY, runLabel } from "../components/common";
import { Icon, Tooltip } from "../ui";

/** What to call a run in a list: a goal's title, else the demo task id. */
export function runName(r: Pick<RunRow, "task" | "title">): string {
  return runLabel(r.task, r.title) ?? "Untitled run";
}

/** Running (no outcome yet) or waiting on a human: the runs that need attention. */
export function isLive(r: Pick<RunRow, "status">) {
  return r.status == null;
}
export function needsYou(r: Pick<RunRow, "status">) {
  return r.status === "needs_human";
}

/** The run's work mode for filters: unit runs carry work_mode, Stage 0 runs are "plain". */
export function modeOf(r: Pick<RunRow, "mode" | "work_mode">): string {
  if (r.mode === "plain") return "plain";
  return r.work_mode ?? (r.mode === "unit" ? "execute" : "plain");
}

export const MODES = ["execute", "delegate", "unfold", "plain"] as const;

const MODE_ICON = { execute: Square, delegate: Workflow, unfold: Network, plain: GitFork } as const;

/** Tree shape at a glance: "unfold · 4 units · depth 1". Falls back to "–" when the run row
 *  has no tree fields (older index, plain runs). `compact` drops the words ("unfold · 4u · d1"). */
export function TreeShape({ row, compact }: { row: RunRow; compact?: boolean }) {
  if (row.mode === "plain") {
    return <span className="pg-shape ui-faint" title="Stage 0 run: one agent call, no unit">plain</span>;
  }
  const mode = row.work_mode;
  if (!mode) return <span className="ui-faint">–</span>;
  const icon = MODE_ICON[mode as keyof typeof MODE_ICON] ?? Square;
  const units = row.units, depth = row.depth;
  const parts: string[] = [];
  if (units != null) parts.push(compact ? `${units}u` : `${units} ${units === 1 ? "unit" : "units"}`);
  if (depth != null && depth > 0) parts.push(compact ? `d${depth}` : `depth ${depth}`);
  return (
    <span className="pg-shape">
      <Icon icon={icon} size={13} className="pg-shape-icon" />
      <span className="pg-shape-mode">{mode}</span>
      {parts.length > 0
        ? parts.map((p) => <span key={p} className="pg-shape-part"><span className="pg-shape-sep">·</span>{p}</span>)
        : <span className="pg-shape-part ui-faint"><span className="pg-shape-sep">·</span>–</span>}
    </span>
  );
}

/** Hidden tests "17/17" (green when all pass), "audit" for goal runs (no hidden tests), else "–". */
export function TestsCell({ row }: { row: Pick<RunRow, "task" | "tests_passed" | "tests_total" | "audit_passed"> }) {
  if (row.task === "goal") {
    return (
      <Tooltip content={AUDIT_ONLY}>
        <span className={"pg-tests" + (row.audit_passed === false ? " is-fail" : "")} tabIndex={0}>audit</span>
      </Tooltip>
    );
  }
  if (row.tests_total == null) return <span className="ui-faint ui-mono">–</span>;
  const ok = row.tests_passed === row.tests_total && row.tests_total > 0;
  return <span className={"pg-tests ui-mono" + (ok ? " is-ok" : " is-fail")}>{row.tests_passed ?? 0}/{row.tests_total}</span>;
}

/** Date-range presets for the Runs filter (hash query `since`). */
export const SINCE: Record<string, { label: string; ms: number }> = {
  "24h": { label: "Last 24 hours", ms: 24 * 3600e3 },
  "7d": { label: "Last 7 days", ms: 7 * 24 * 3600e3 },
  "30d": { label: "Last 30 days", ms: 30 * 24 * 3600e3 },
};

export function startedWithin(r: Pick<RunRow, "started_at">, ms: number, now = Date.now()) {
  const t = r.started_at ? Date.parse(r.started_at) : NaN;
  return !Number.isNaN(t) && now - t <= ms;
}

export function median(xs: number[]): number | null {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
