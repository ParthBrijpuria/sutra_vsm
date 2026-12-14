// Types mirror log/events.py (Event) and log/store.py (runs table). The UI reads nothing else,
// except the Raw tab, which shows the engine's lines verbatim.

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

export interface TestCase {
  name: string;
  outcome: string;
  message: string;
}
export interface TestResult {
  total: number;
  passed: number;
  failed: number;
  errors: number;
  skipped: number;
  exit_code: number | null;
  duration_s: number;
  cases: TestCase[];
  output_tail: string;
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

async function get<T>(url: string, text = false): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return (text ? r.text() : r.json()) as Promise<T>;
}

export const api = {
  runs: (p: { task?: string; status?: string; q?: string } = {}) => {
    const qs = new URLSearchParams(Object.entries(p).filter(([, v]) => v) as [string, string][]);
    return get<RunRow[]>(`/api/runs?${qs}`);
  },
  run: (id: string) => get<RunDetail>(`/api/runs/${id}`),
  diff: (id: string) => get<string>(`/api/runs/${id}/diff`, true),
  tests: (id: string) => get<TestResult | null>(`/api/runs/${id}/tests`),
  raw: (id: string) => get<string>(`/api/runs/${id}/raw`, true),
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
  startRun: async (body: { engine: Engine; model?: string } & (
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
export interface Unit {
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
  checks: Check[];
  findings: { round: number; summary: string; findings: Finding[] }[];
  verdicts: { round: number; passed: boolean; review_skipped?: string | null; reasons: string[] }[];
  guard_blocks: { seq: number; kind: string; reason: string }[];
  mismatches: { kind: string; claimed: string; actual: string }[];
  report: null | {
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
