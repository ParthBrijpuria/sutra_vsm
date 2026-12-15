// Pure helpers for the Overview, Organisation and Decisions tabs (part C, prefix rc-). No React.
// Everything is derived from RunDetail.unit (the folded unit tree) and the raw events.
import type { Organization, TaskState, Unit, VsmEvent } from "../../api";

type OrgUnit = NonNullable<Organization["orggraph"]>["units"][number] & {
  depth?: number; mode?: string | null; budget?: { carved_usd: number | null; spent_usd: number; returned_usd: number | null };
};
type OrgChild = Organization["children"][string];

export interface UnitIndex {
  root: Unit | null;
  /** Depth-first order: root, then each child subtree. `[`/`]` step through this. */
  list: Unit[];
  byId: Map<string, Unit>;
  parent: Map<string, Unit | null>;
  depth: Map<string, number>;
  /** The latest org-graph entry for each unit (title, trust, attempts, owns, done checks). */
  graph: Map<string, OrgUnit>;
  /** The parent's view of each child (carved / spent / returned, trust, attempts). */
  child: Map<string, OrgChild>;
  /** The largest org-graph version seen in the tree. */
  version: number | null;
}

export function indexUnits(root: Unit | null | undefined): UnitIndex {
  const idx: UnitIndex = {
    root: root ?? null, list: [], byId: new Map(), parent: new Map(), depth: new Map(), graph: new Map(), child: new Map(), version: null,
  };
  const graphVersion = new Map<string, number>();
  const walk = (u: Unit, parent: Unit | null, depth: number) => {
    idx.list.push(u);
    idx.byId.set(u.unit_id, u);
    idx.parent.set(u.unit_id, parent);
    idx.depth.set(u.unit_id, depth);
    const g = u.org?.orggraph;
    if (g) {
      idx.version = Math.max(idx.version ?? 0, g.version);
      for (const entry of g.units) {
        if ((graphVersion.get(entry.unit_id) ?? -1) <= g.version) {
          graphVersion.set(entry.unit_id, g.version);
          idx.graph.set(entry.unit_id, entry as OrgUnit);
        }
      }
    }
    for (const [cid, c] of Object.entries(u.org?.children ?? {})) idx.child.set(cid, c);
    for (const c of u.children ?? []) walk(c, u, depth + 1);
  };
  if (root) walk(root, null, 0);
  return idx;
}

/** "root", "c1", "c1.c2": the unit's path below the root. */
export function shortUnit(id: string | null | undefined, rootId?: string | null): string {
  if (!id) return "–";
  if (rootId && id === rootId) return "root";
  if (rootId && id.startsWith(rootId + ".")) return id.slice(rootId.length + 1);
  const dot = id.indexOf(".");
  return dot < 0 ? "root" : id.slice(dot + 1);
}

/** A short human title: the org-graph title up to the first ":" or " + ", else the goal's first line. */
export function unitTitle(idx: UnitIndex, id: string): string {
  const raw = idx.graph.get(id)?.title || idx.child.get(id)?.title || idx.byId.get(id)?.goal?.split("\n")[0] || "";
  if (!raw || raw === "root") return id === idx.root?.unit_id ? rootTitle(idx) : raw;
  return clip(raw.split(/:\s| \+ /)[0].trim(), 48);
}

function rootTitle(idx: UnitIndex): string {
  const g = idx.root?.charter?.goal || idx.root?.goal || "";
  return clip(g.split(/\n|(?<=\.)\s/)[0].trim(), 56);
}

export const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);

/** execute / delegate / unfold, falling back to the shape when work_mode is missing (Stage 1 runs). */
export function unitMode(u: Unit | null | undefined): string {
  if (!u) return "plain";
  return u.work_mode?.mode ?? (u.children?.length ? "unfold" : u.taskgraph ? "delegate" : "execute");
}

export interface UnitBudget {
  carved: number | null;
  spent: number | null;
  returned: number | null;
  turns: { spent: number | null; budget: number | null };
  seconds: { spent: number | null; budget: number | null };
}

export function unitBudget(idx: UnitIndex, u: Unit): UnitBudget {
  const c = idx.child.get(u.unit_id);
  const spend = u.report?.spend;
  return {
    carved: c?.carved_usd ?? u.budget?.budget_usd ?? null,
    spent: spend?.spent_usd ?? c?.spent_usd ?? u.spent_usd ?? null,
    returned: c?.returned_usd ?? null,
    turns: { spent: spend?.spent_turns ?? u.spent_turns ?? null, budget: u.budget?.budget_turns ?? null },
    seconds: { spent: spend?.elapsed_s ?? u.ledger?.at(-1)?.elapsed_s ?? null, budget: u.budget?.budget_s ?? null },
  };
}

export function unitTrust(idx: UnitIndex, id: string): string {
  return idx.child.get(id)?.trust ?? idx.graph.get(id)?.trust ?? "normal";
}

export function unitAttempts(idx: UnitIndex, id: string): number {
  return idx.child.get(id)?.attempts || idx.graph.get(id)?.attempts || 0;
}

/** Units paused at a checkpoint right now, plus how often each unit was paused. */
export function pauseState(events: VsmEvent[]): { paused: Set<string>; count: Map<string, number> } {
  const paused = new Set<string>();
  const count = new Map<string, number>();
  for (const e of events) {
    const id = (e.data?.unit_id as string) ?? e.unit_id;
    if (!id) continue;
    if (e.type === "unit_paused") { paused.add(id); count.set(id, (count.get(id) ?? 0) + 1); }
    if (e.type === "unit_resumed") paused.delete(id);
  }
  return { paused, count };
}

export const RIGHTS = [
  "budget_allocation", "interface_changes", "quality_bar", "creating_children", "accepting_s4", "alarm_handling", "goal_change",
] as const;
export type RightsRow = Partial<Record<(typeof RIGHTS)[number], string>> & {
  unit_id: string; parent?: string | null; depth?: number; unmapped?: { right: string; text: string }[];
};

/** The latest functions table (rights per unit), from functions_table events. */
export function functionsTable(events: VsmEvent[]): { version: number | null; rows: Map<string, RightsRow> } {
  let last: VsmEvent | undefined;
  for (const e of events) if (e.type === "functions_table") last = e;
  const rows = new Map<string, RightsRow>();
  for (const r of (last?.data.rows ?? []) as RightsRow[]) rows.set(r.unit_id, r);
  return { version: (last?.data.version as number) ?? null, rows };
}

export interface TaskRow {
  id: string;
  title: string;
  status: string;
  worker: string | null;
  owns: string[];
  doneChecks: string[];
  deps: string[];
  state: TaskState | null;
}

/** A delegate unit's tasks in plan order, with live status from `tasks` (the graph keeps "pending"). */
export function unitTasks(u: Unit): TaskRow[] {
  const g = u.taskgraph?.graph;
  if (!g) return Object.entries(u.tasks ?? {}).map(([id, s]) => ({ id, title: id, status: s.status, worker: s.worker, owns: [], doneChecks: [], deps: [], state: s }));
  return g.nodes.map((n) => {
    const node = n as typeof n & { owns?: string[]; done_checks?: string[] };
    const s = u.tasks?.[n.id] ?? null;
    return {
      id: n.id, title: n.title, status: s?.status ?? n.status, worker: s?.worker ?? n.worker ?? null,
      owns: node.owns ?? [], doneChecks: node.done_checks ?? [],
      deps: g.edges.filter((e) => e.target === n.id).map((e) => e.source), state: s,
    };
  });
}

/** Audit rounds of a unit: checks, review findings and verdict per round. */
export function auditRounds(u: Unit) {
  const rounds = [...new Set([...u.checks, ...u.findings, ...u.verdicts].map((c) => c.round ?? 0))].sort((a, b) => a - b);
  return rounds.map((n) => ({
    round: n,
    checks: u.checks.filter((c) => (c.round ?? 0) === n),
    review: u.findings.find((f) => f.round === n) ?? null,
    verdict: u.verdicts.find((v) => v.round === n) ?? null,
    reviewer: u.calls.find((c) => c.round === n && c.purpose === "review") ?? null,
  }));
}

/** Hidden acceptance tests (tests.json / tests_checked). */
export interface HiddenTests {
  total: number;
  passed: number;
  failed: number;
  errors?: number;
  skipped?: number;
  duration_s?: number;
  cases?: { name: string; outcome: string; message?: string }[];
}

export function testsFromEvents(events: VsmEvent[]): HiddenTests | null {
  for (let i = events.length - 1; i >= 0; i--) if (events[i].type === "tests_checked") return events[i].data as HiddenTests;
  return null;
}
