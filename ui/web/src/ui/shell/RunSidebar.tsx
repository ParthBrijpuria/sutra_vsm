// The left sidebar (DESIGN.md §2, Shell): the product name, an outlined New run, the runs grouped by
// state (Needs you · Working · Done · Failed) and the page icons at the foot. Under 1024px the same
// content sits in the menu sheet (`inSheet`: no brand, page links with their names).
import { useNow } from "../Atoms";
import { BookOpen, Boxes, LayoutDashboard, ListChecks, Plus, type LucideIcon } from "lucide-react";
import type { RunRow } from "../../api";
import { runLabel } from "../../components/common";
import { Dot } from "../Badge";
import { Button } from "../Button";
import { Icon } from "../Icon";
import { Tooltip } from "../Tooltip";
import { relTime, statusLabel, statusTone } from "../format";

export interface NavItem { id: string; label: string; href: string }

/** The project's mark (two woven threads, "sutra"). Not a third-party logo. */
export function Mark({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
      <path d="M2 7q2-2 4 0t4 0t4 0t4 0M2 12q2-2 4 0t4 0t4 0t4 0" />
    </svg>
  );
}

export type RunGroupId = "needs" | "working" | "done" | "failed";

/** Which sidebar group a run belongs to: needs_human → Needs you; running/null → Working; the ok
 *  tones (and neutral endings) → Done; every other ending (err and warn tones) → Failed. */
export function runGroup(status: string | null | undefined): RunGroupId {
  if (status === "needs_human") return "needs";
  if (status == null || status === "running") return "working";
  const tone = statusTone(status);
  return tone === "ok" || tone === "neutral" ? "done" : "failed";
}

const GROUPS: { id: RunGroupId; label: string; limit: number }[] = [
  { id: "needs", label: "Needs you", limit: 8 },
  { id: "working", label: "Working", limit: 8 },
  { id: "done", label: "Done", limit: 4 },
  { id: "failed", label: "Failed", limit: 3 },
];

export function groupRuns(rows: RunRow[]): Record<RunGroupId, RunRow[]> {
  const out: Record<RunGroupId, RunRow[]> = { needs: [], working: [], done: [], failed: [] };
  for (const r of rows) out[runGroup(r.status)].push(r);
  return out;
}

const PAGE_ICON: Record<string, LucideIcon> = {
  overview: LayoutDashboard, runs: ListChecks, tasks: Boxes, architecture: BookOpen,
};

/** "4m", "2d", "now": the run's age, short. */
function age(t: string | null | undefined, now: number) {
  const s = relTime(t, now);
  return s === "just now" ? "now" : s.replace(/ ago$/, "");
}

function RunLink({ row, active, now }: { row: RunRow; active: boolean; now: number }) {
  const name = runLabel(row.task, row.title) ?? row.run_id.slice(0, 8);
  const tone = statusTone(row.status);
  return (
    <li>
      <a href={`#/runs/${row.run_id}`} className={"sh-side-run" + (active ? " is-active" : "")} aria-current={active ? "page" : undefined}
        title={name} data-status={row.status ?? "running"}>
        <Dot tone={tone} attention={row.status === "needs_human"} label={statusLabel(row.status)} />
        <span className="sh-side-title">{name}</span>
        <span className="sh-side-age ui-mono">{age(row.started_at, now)}</span>
      </a>
    </li>
  );
}

export function RunSidebar({ rows, nav, activePage, activeRunId, inSheet }: {
  /** The shell's run list (newest first); null while loading. */
  rows: RunRow[] | null;
  nav: NavItem[];
  /** The open page's nav id (a run page counts as "runs"). */
  activePage: string | null;
  /** The open run, highlighted in its group. */
  activeRunId?: string | null;
  inSheet?: boolean;
}) {
  const now = useNow(30_000, true);
  const groups = groupRuns(rows ?? []);
  return (
    <div className={"sh-side" + (inSheet ? " is-sheet" : "")}>
      {!inSheet && (
        <a href="#/" className="sh-brand sh-side-brand" aria-label="Sutra, overview">
          <Mark />
          <span>Sutra</span>
        </a>
      )}
      <Button variant="secondary" href="#/new" icon={<Icon icon={Plus} size={14} />} className="sh-side-new">New run</Button>

      <nav className="sh-side-runs" aria-label="Runs">
        {rows != null && rows.length === 0 && <p className="sh-side-empty">No runs yet.</p>}
        {GROUPS.map((g) => {
          const all = groups[g.id];
          if (!all.length) return null;
          let shown = all.slice(0, g.limit);
          // Keep the open run visible even when it is older than the group's first few.
          const open = activeRunId ? all.find((r) => r.run_id === activeRunId) : undefined;
          if (open && !shown.includes(open)) shown = [...shown, open];
          const id = `sh-side-${g.id}${inSheet ? "-sheet" : ""}`;
          return (
            <section key={g.id} className="sh-side-group" aria-labelledby={id} data-group={g.id}>
              <h2 className="sh-side-label" id={id}>
                <span>{g.label}</span>
                <span className="sh-side-count" aria-label={`${all.length} ${all.length === 1 ? "run" : "runs"}`}>{all.length}</span>
              </h2>
              <ul className="sh-side-list">
                {shown.map((r) => <RunLink key={r.run_id} row={r} active={r.run_id === activeRunId} now={now} />)}
              </ul>
            </section>
          );
        })}
        {rows != null && rows.length > 0 && <a href="#/runs" className="sh-side-more">All runs</a>}
      </nav>

      <nav className="sh-side-pages" aria-label="Pages">
        {nav.map((n) => {
          const on = activePage === n.id;
          const current = on ? (activeRunId ? "true" : "page") : undefined;
          const icon = PAGE_ICON[n.id];
          if (inSheet) {
            return (
              <a key={n.id} href={n.href} className={"sh-side-pagelink" + (on ? " is-active" : "")} aria-current={current}>
                {icon && <Icon icon={icon} />}
                <span>{n.label}</span>
              </a>
            );
          }
          return (
            <Tooltip key={n.id} content={n.label}>
              <a href={n.href} className={"sh-side-page" + (on ? " is-active" : "")} aria-label={n.label} aria-current={current}>
                <Icon icon={icon ?? LayoutDashboard} />
              </a>
            </Tooltip>
          );
        })}
      </nav>
    </div>
  );
}
