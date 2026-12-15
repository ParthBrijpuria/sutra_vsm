// Shared bits for the run lists (Overview, Runs, Tasks): labels, tree shape, tests, filters.
import type { RunRow } from "../api";
import { AUDIT_ONLY, runLabel } from "../components/common";
import { choicePast, rowSystems, rowTool, toolOf, TOOL_LABEL, TOOL_TAG } from "../lib/choice";
import { Tooltip, VsmGlyph } from "../ui";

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

/** The root's choice for filters: work_myself / hand_out / divide, or "plain" for Stage 0 runs. */
export function modeOf(r: Pick<RunRow, "mode" | "work_mode">): string {
  return rowTool(r) ?? "plain";
}

/** Filter values (the hash query `shape`), in the order the filter lists them. */
export const MODES = ["work_myself", "hand_out", "divide", "plain"] as const;
export const SHAPE_LABEL: Record<(typeof MODES)[number], string> = { ...TOOL_LABEL, plain: "Plain (one call)" } as Record<(typeof MODES)[number], string>;

/** A legacy `mode=unfold` link still filters: the old word maps to the tool. */
export function shapeFilter(q: URLSearchParams): string {
  const s = q.get("shape");
  if (s) return s;
  const old = q.get("mode");
  return old ? (old === "plain" ? "plain" : toolOf(old) ?? old) : "";
}

/** Tree shape at a glance: the VSM glyph, then units · depth · tasks ("4 units · depth 1 · – tasks").
 *  Tasks are the root's handed-out tasks (the row has no count for deeper units: "–").
 *  `compact` (tables) shortens to "4u · d1 · –t". "–" alone when the row has no tree fields. */
export function TreeShape({ row, compact }: { row: RunRow; compact?: boolean }) {
  const sys = rowSystems(row);
  if (row.mode === "plain") {
    return (
      <span className="pg-shape" title="Stage 0 run: one agent call, no unit">
        <VsmGlyph active={sys.active} exact={sys.exact} size={compact ? 16 : 18} />
        <span className="ui-faint">plain</span>
      </span>
    );
  }
  const tool = toolOf(row.work_mode);
  if (!tool) return <span className="ui-faint">–</span>;
  const units = row.units, depth = row.depth;
  const tasks = row.tasks ?? (tool === "hand_out" ? null : undefined);
  const parts = compact
    ? [units != null ? `${units}u` : "–u", `d${depth ?? "–"}`, `${tasks ?? "–"}t`]
    : [
      units != null ? `${units} ${units === 1 ? "unit" : "units"}` : "– units",
      `depth ${depth ?? "–"}`,
      tasks != null ? `${tasks} ${tasks === 1 ? "task" : "tasks"}` : "– tasks",
    ];
  const title = `The root ${choicePast(tool)} · ${units ?? "?"} ${units === 1 ? "unit" : "units"} · depth ${depth ?? "?"} · ` +
    (tasks != null ? `${tasks} tasks handed out by the root` : "tasks not in the run row");
  return (
    <span className="pg-shape" title={title} data-choice={tool}>
      <VsmGlyph active={sys.active} exact={sys.exact} size={compact ? 16 : 18} />
      {!compact && <span className="pg-shape-mode">{TOOL_TAG[tool]}</span>}
      {parts.map((p, i) => (
        <span key={i} className="pg-shape-part">{(i > 0 || !compact) && <span className="pg-shape-sep">·</span>}{p}</span>
      ))}
    </span>
  );
}

/** Hidden tests "17/17" (green when all pass, red when any fail), "audit" for goal runs (no hidden
 *  tests), else "–". A count of things, so Inter with tabular figures, not mono. */
export function TestsCell({ row }: { row: Pick<RunRow, "task" | "tests_passed" | "tests_total" | "audit_passed"> }) {
  if (row.task === "goal") {
    return (
      <Tooltip content={AUDIT_ONLY}>
        <span className={"pg-tests" + (row.audit_passed === false ? " is-fail" : "")} tabIndex={0}>audit</span>
      </Tooltip>
    );
  }
  if (row.tests_total == null) return <span className="ui-faint">–</span>;
  const ok = row.tests_passed === row.tests_total && row.tests_total > 0;
  return <span className={"pg-tests" + (ok ? " is-ok" : " is-fail")}>{row.tests_passed ?? 0}/{row.tests_total}</span>;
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
