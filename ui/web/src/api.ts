// Types mirror log/events.py (Event) and log/store.py (runs table).

export type Json = any; // event data is open-ended by design: later stages add fields

export interface VsmEvent {
  seq: number;
  run_id: string;
  engine: string;
  src: "agent" | "ours";
  type: string;
  time: string;
  unit_id: string | null;
  parent_unit_id: string | null;
  call_id?: string | null;
  task_id?: string | null;
  worker?: string | null;
  turn: number;
  summary: string;
  data: Record<string, Json>;
  meaningful: boolean; // computed server-side by viewer.show.is_meaningful
}

export interface RunRow {
  title?: string | null;
  mode?: "unit" | "plain";
  calls?: number;
  budget_usd?: number;
  rework_rounds?: number;
  audit_passed?: boolean;
  /** Tree shape (log/store.py): the root's structure word (old vocabulary; see lib/choice.ts), distinct units started, deepest unit (root = 0).
   *  Optional: older indexes and plain runs leave them out or null. */
  work_mode?: string | null;
  units?: number | null;
  depth?: number | null;
  /** Tasks and workers of a root that handed out tasks (log/store.py, Stage 2 load meter). */
  tasks?: number | null;
  workers?: number | null;
  /** One mode: the VSM systems active in the run (S1..S5, "S3*", "alarm"), folded from its events.
   *  Not in log/store.py yet; when present the run card glyph is exact, otherwise estimated. */
  systems?: string[] | null;
  run_id: string;
  task: string | null;
  role: string | null;
  engine: string | null;
  model: string | null;
  status: string | null; // null = still running (no run_finished yet)
  started_at: string | null;
  finished_at: string | null;
  duration_s: number | null;
  cost_usd: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  turns: number | null;
  files_changed: number | null;
  lines_added: number | null;
  lines_deleted: number | null;
  tests_passed: number | null;
  tests_failed: number | null;
  tests_total: number | null;
  cli_version: string | null;
  attempt: number | null;
}

export interface RunDetail {
  run_id: string;
  header: Record<string, Json>;
  events: VsmEvent[];
  unit?: Unit | null;
  closed: boolean;
  has_diff: boolean;
  has_tests: boolean;
}

export interface Deliverable {
  available: boolean;
  kind: "web" | "files" | null;
  entry: string | null;
  url: string | null;
  zip_url: string;
  files: { path: string; size: number; url: string; test: boolean }[];
}

export interface TaskInfo {
  id: string;
  size: string;
  language: string;
  role: string;
  prompt: string;
  notes: string;
  change: string | null;
  has_acceptance: boolean;
  limits: Record<string, Json>;
  latest_runs: Pick<
    RunRow,
    "run_id" | "status" | "started_at" | "tests_passed" | "tests_total" | "engine" | "model" | "cost_usd"
  >[];
}

export type Engine = "claude" | "codex";
/** Old runs only: the structure word the kernel logged before one mode (work_mode_chosen, the runs row).
 *  New runs are started without it: each unit chooses for itself. */
export type WorkMode = "auto" | "execute" | "delegate" | "unfold";

export interface Meta {
  unit_roles: Record<string, { engine: string; model: string }>;
  engines: { name: Engine; available: boolean; note: string | null }[];
  roles: string[];
  tasks: string[];
  active: { run_id: string; task: string | null; title?: string | null; engine: string | null }[];
}

export interface SourceEntry {
  path: string;
  kind: "file" | "dir";
  text?: string | null;
  note?: string;
  entries?: { name: string; dir: boolean }[];
}

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

export const api = {
  runs: (p: { task?: string; status?: string; q?: string } = {}) => {
    const qs = new URLSearchParams(Object.entries(p).filter(([, v]) => v) as [string, string][]);
    return get<RunRow[]>(`/api/runs?${qs}`);
  },
  run: (id: string) => get<RunDetail>(`/api/runs/${id}`),
  deliverable: (id: string) => get<Deliverable>(`/api/runs/${id}/deliverable`),
  tasks: () => get<TaskInfo[]>(`/api/tasks`),
  meta: () => get<Meta>(`/api/meta`),
  architecture: () => get<{ path: string; markdown: string }>(`/api/architecture`),
  source: (path: string) => get<SourceEntry>(`/api/source?path=${encodeURIComponent(path)}`),
  answer: async (id: string, answer: string) => {
    const r = await fetch("/api/runs/" + id + "/answer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answer }),
    });
    if (!r.ok) throw new Error((await r.json()).detail ?? r.statusText);
  },
  /** Queue a requirement for the running kernel (the `vsm require` path). */
  require: async (id: string, text: string) => {
    const r = await fetch(`/api/runs/${id}/requirements`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? r.statusText);
  },
  /** Stop a run this server is running (every unit, every process). 409 when it isn't running here. */
  cancel: async (id: string, reason?: string) => {
    const r = await fetch(`/api/runs/${id}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: reason ?? "" }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? r.statusText);
  },
  /** Continue a stopped run (budget_short, cancelled, ...) from where it left off; `add_usd` adds money. */
  continueRun: async (id: string, add_usd = 0) => {
    const r = await fetch(`/api/runs/${id}/continue`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ add_usd }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? r.statusText);
  },
  /** Start a run. No mode: each unit chooses to work itself, hand out tasks or divide.
   *  `budget_usd` is the whole run's money budget (omitted = the task's default). */
  startRun: async (body: { engine: Engine; model?: string; budget_usd?: number } & (
    | { goal: string; task?: never; plant_gap?: never }
    | { task: string; goal?: never; plant_gap?: boolean }
  )) => {
    const r = await fetch(`/api/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail ?? r.statusText);
    return j as { run_id: string };
  },
  streamUrl: (id: string, after: number) => `/api/runs/${id}/stream?after=${after}`,
};

export interface SourceItem {
  text: string;
  source: string;
  id?: string;
  kind?: string;
  reason?: string;
  test_idea?: string; // done checks (the brief's name); older charters used `text`
}
export interface Check {
  name: string;
  passed: boolean;
  detail: string;
  round?: number;
}
export interface Finding {
  what: string;
  evidence: string;
  severity: string;
}
export interface Call {
  task_id?: string | null;
  worker?: string | null;
  call_id: string;
  purpose: string;
  vsm: string;
  round: number;
  engine: string;
  model: string;
  status: string;
  cost_usd?: number;
  turns?: number;
  duration_s?: number;
}
export interface Charter {
  goal: string;
  clarifications: string[];
  deliverable: string;
  done_checks: SourceItem[];
  constraints: SourceItem[];
  out_of_scope: string[];
  decision_rights: Record<string, string[]>;
  budget: { usd: number; turns: number; time_s: number; max_rework: number };
}
export interface Attempt {
  worker: string;
  attempt: number;
  kind: "task" | "requeue" | "fix";
  start: string;
  end: string | null;
  status: string;
  cost_usd: number;
}
export interface TaskState {
  status: string;
  worker: string | null;
  runs: (Attempt & { packet: string | null; summary?: string; cause?: string; check_passed?: boolean })[];
  reads_outside: string[];
  checks: { round: number; passed: boolean; checks: Check[] }[];
}
interface Merge { task_id: string; files: string[] }
export interface Coordination {
  interfaces_version: number;
  interfaces: { name: string; kind: string; signature: string; owner: string; notes: string }[];
  proposals: { task_id: string; interface: string; proposal: { change: string; why: string };
    accept: boolean | null; reason: string | null; requeued: string[]; stale?: string[] }[];
  ownership_blocks: { task_id: string; worker: string; problems: string[] }[];
  merges: Merge[];
  conflicts: Merge[];
}
interface Usage { calls: number; tokens: number; cost_usd: number }
export interface Load {
  manager: Usage & { context_tokens: number };
  workers: Usage & { time_s: number };
  decisions: { tasks_planned: number; proposals_decided: number; replans: number; reworks: number;
    fix_tasks: number; total: number; per_min: number | null };
  interface: { accepted: number; proposals: number; bad_interface_failures: number };
  packet: { reads_outside: number; missing_context_failures: number; extra_reads_reported: number };
  wall_s: number;
  run_s: number;
  parallel_gain: number | null;
  manager_ratio: number | null;
  series: { t_s: number; decisions: number; manager_tokens: number; trigger: string }[];
}
export interface Unit {
  org?: Organization | null;
  children?: Unit[];
  taskgraph?: { graph: {
    nodes: { id: string; title: string; status: string; worker?: string }[];
    edges: { source: string; target: string }[];
  } } | null;
  tasks?: Record<string, TaskState>;
  lanes?: (Attempt & { task_id: string })[];
  s2?: Coordination;
  load?: Load | null;
  unit_id: string;
  status: string;
  goal: string;
  charter: Charter | null;
  calls: Call[];
  questions: { question: string; source: string; from?: string; round?: number }[];
  answers: string[];
  invented_scope: SourceItem[];
  budget: { budget_usd: number; budget_turns: number; budget_s: number };
  ledger: { purpose: string; call_id: string; spent_usd: number; elapsed_s: number }[];
  spent_usd: number;
  spent_turns: number;
  gap_planted?: { done_check: string; files: string[] } | null;
  work_mode?: { mode: string; reason: string; requested: string; inputs: Record<string, unknown> } | null;
  checks: Check[];
  findings: { round: number; summary: string; findings: Finding[] }[];
  verdicts: { round: number; passed: boolean; review_skipped?: string | null; reasons: string[] }[];
  guard_blocks: { seq: number; kind: string; reason: string }[];
  mismatches: { kind: string; claimed: string; actual: string }[];
  report: null | {
    structure?: { load?: OrganizationLoad; absorbed?: string[]; trimmed?: Record<string, string[]> };
    status: string;
    summary: string;
    checks: Check[];
    audit: { passed: boolean; rework_rounds: number; findings: Finding[] };
    spend: { spent_usd: number; spent_turns: number; elapsed_s: number; unknown_cost_calls: number };
    open_issues: unknown[];
    open_questions: unknown[];
    evidence: Record<string, string | string[]>;
  };
}

export interface OrganizationLoad {
  management_to_work: number | null;
  root_max_context_tokens: number;
  projected_delegate_context: number;
  units: Record<string, { management_tokens: number; work_tokens: number; ratio: number | null; max_context_tokens: number }>;
}

export interface Commitment {
  t_s: number;
  progress: number;
  spend: number;
  drift: number;
  done: number;
  total: number;
}

export interface Organization {
  orggraph: null | {
    version: number;
    units: { unit_id: string; parent: string | null; title: string; owns: string[]; done_checks?: string[]; status: string; trust: string; attempts: number }[];
    channels: { from: string; to: string; kind: string }[];
  };
  children: Record<string, {
    unit_id: string; title: string | null; owns: string[]; attempts: number; status: string; trust: string;
    carved_usd: number; spent_usd: number; returned_usd: number;
  }>;
  decision: null | {
    requested: string; reason: string;
    inputs: { projected_delegate_context: number; breaking_context: number; est_tasks: number; calibration_runs: string[] };
    candidates: {
      name: string; passed: boolean; chosen: boolean; terms: Record<string, number>; net: number;
      children: { cid: string; title: string; activities: string[] }[];
      rules: { rule: string; passed: boolean; hard?: boolean; detail: string }[];
    }[];
  };
  activities: null | {
    id: string; name: string; outputs: string[]; done_checks: string[]; depends_on: string[];
    uncertainty: string; source_trace: string;
  }[];
  drivers: null | {
    drivers: { id: string; labels: Record<string, string>; label_source: Record<string, string>;
      coupling: { links: number; linked_to: string[] } }[];
    coupling: { total: number; links: { a: string; b: string; kind: string; paths?: string[]; services?: string[] }[] };
  };
  registry: {
    version: number;
    interfaces: { name: string; kind: string; signature: string; owner: string; users: string[]; notes: string }[];
    history: { version: number; time: string; reason: string }[];
    proposals: { unit_id: string; interface: string; proposal: string | { interface: string; change: string; why: string }; accept: boolean | null; reason: string }[];
    notified: { interface: string; version: number; units: string[] }[];
  };
  commitments: Record<string, Commitment[]>;
  renegotiations: { unit_id: string; action: string; usd: number | null; source: string | null; reason: string | null }[];
  spot_checks: { unit_id: string; passed: boolean; claimed: string; detail: string; tests: string[] | null }[];
  integration: { round: number; fix_units: { unit_id: string; problems: string[]; paths?: string[] }[] }[];
}
