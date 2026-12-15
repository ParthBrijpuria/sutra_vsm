// Runs (#/runs), DESIGN.md §4 (v3: outlined status pills with a bare dot, no blue on the page). Replaces v1's history sidebar: every filter lives in the hash
// query (#/runs?status=done&shape=divide&q=csv), sorting is client-side, rows link to the run.
import { useEffect, useMemo, useState } from "react";
import { Plus, SearchX } from "lucide-react";
import { api, type RunRow } from "../api";
import { runHref, useQuery } from "../lib/router";
import {
  ALL_STATUSES, Button, Callout, Dot, EmptyState, Icon, Id, Money, Duration, Page, PageHeader, RelTime, SearchInput, Select,
  StatusBadge, Table, statusLabel, type Column, type SortState,
} from "../ui";
import { isLive, MODES, modeOf, needsYou, runName, shapeFilter, SHAPE_LABEL, SINCE, startedWithin, TestsCell, TreeShape } from "./runInfo";
import "./pages.css";

const FILTER_KEYS = ["q", "status", "shape", "task", "since"] as const;

const COLUMNS: Column<RunRow>[] = [
  {
    key: "status", header: "Status", width: 168,
    cell: (r) => <StatusBadge status={r.status} />,
    // Running and needs-you sort to the top of an ascending status sort.
    sortValue: (r) => (isLive(r) ? "0" : needsYou(r) ? "1" : "2" + statusLabel(r.status)),
  },
  {
    key: "run", header: "Run",
    cell: (r) => (
      <span className="pg-runcell">
        <span className="pg-runcell-name" title={runName(r)}>{runName(r)}</span>
        <Id value={r.run_id} />
      </span>
    ),
    sortValue: (r) => runName(r).toLowerCase(),
  },
  { key: "shape", header: "Shape", cell: (r) => <TreeShape row={r} compact />, sortValue: (r) => modeOf(r), hideOnMobile: true, width: 170 },
  {
    key: "tests", header: "Tests", numeric: true, width: 80, cell: (r) => <TestsCell row={r} />,
    sortValue: (r) => (r.tests_total ? (r.tests_passed ?? 0) / r.tests_total : null),
  },
  { key: "cost", header: "Cost", numeric: true, width: 88, cell: (r) => <Money value={r.cost_usd} />, sortValue: (r) => r.cost_usd },
  {
    key: "time", header: "Time", numeric: true, width: 88, hideOnMobile: true,
    cell: (r) => <Duration seconds={r.duration_s} />, sortValue: (r) => r.duration_s,
  },
  {
    key: "started", header: "Started", numeric: true, width: 104,
    cell: (r) => <RelTime value={r.started_at} />, sortValue: (r) => r.started_at,
  },
];

function matches(r: RunRow, f: Record<(typeof FILTER_KEYS)[number], string>, now: number) {
  if (f.status === "attention" ? !(isLive(r) || needsYou(r)) : f.status === "running" ? !isLive(r) : f.status && r.status !== f.status) return false;
  if (f.shape && modeOf(r) !== f.shape) return false;
  if (f.task && r.task !== f.task) return false;
  if (f.since && SINCE[f.since] && !startedWithin(r, SINCE[f.since].ms, now)) return false;
  if (f.q) {
    const hay = [r.run_id, r.task, r.title, r.model, r.engine, r.role, modeOf(r)].filter(Boolean).join(" ").toLowerCase();
    if (!f.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w))) return false;
  }
  return true;
}

export function RunsPage() {
  const [query, setQuery] = useQuery();
  const f = Object.fromEntries(FILTER_KEYS.map((k) => [k, k === "shape" ? shapeFilter(query) : query.get(k) ?? ""])) as Record<(typeof FILTER_KEYS)[number], string>;
  const sortParam = query.get("sort");
  const sort: SortState = sortParam
    ? { key: sortParam.replace(/^-/, ""), dir: sortParam.startsWith("-") ? "desc" : "asc" }
    : { key: "started", dir: "desc" };

  const [rows, setRows] = useState<RunRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  // One list for every filter: they are applied here, so shape and date need no new endpoint.
  useEffect(() => {
    let alive = true;
    const load = () => api.runs().then((r) => { if (alive) { setRows(r); setErr(null); } })
      .catch((e) => { if (alive) setErr(e instanceof Error ? e.message : String(e)); });
    load();
    const t = setInterval(load, 3_000); // the list is cheap; run pages use SSE
    return () => { alive = false; clearInterval(t); };
  }, [attempt]);

  // Search is typed locally and written to the hash (replace, no history spam).
  const [q, setQ] = useState(f.q);
  useEffect(() => { setQ(f.q); }, [f.q]);

  const now = Date.now();
  const shown = useMemo(() => rows?.filter((r) => matches(r, f, now)) ?? null,
    [rows, f.q, f.status, f.shape, f.task, f.since]); // eslint-disable-line react-hooks/exhaustive-deps
  const tasks = useMemo(() => [...new Set((rows ?? []).map((r) => r.task).filter((t): t is string => !!t && t !== "goal"))].sort(), [rows]);
  const statuses = useMemo(() => {
    const seen = new Set((rows ?? []).map((r) => r.status).filter(Boolean) as string[]);
    const known: readonly string[] = ALL_STATUSES;
    return [...known.filter((s) => s !== "running" && (seen.has(s) || s === "needs_human")), ...[...seen].filter((s) => !known.includes(s))];
  }, [rows]);
  const live = rows?.filter(isLive).length ?? 0;
  const waiting = rows?.filter(needsYou).length ?? 0;
  const filtered = FILTER_KEYS.some((k) => f[k]);
  const clear = () => setQuery({ ...Object.fromEntries(FILTER_KEYS.map((k) => [k, null])), mode: null });

  return (
    <Page className="pg-runs">
      {/* No blue on this page: New run lives in the sidebar (outlined) and on N. */}
      <PageHeader title="Runs" description="Every run in var/logs, newest first." />

      {(live > 0 || waiting > 0) && (
        <div className="pg-attn-chips" role="group" aria-label="Runs that need attention">
          {waiting > 0 && (
            <button type="button" className={"pg-chip" + (f.status === "needs_human" ? " is-on" : "")} aria-pressed={f.status === "needs_human"}
              onClick={() => setQuery({ status: f.status === "needs_human" ? null : "needs_human" })}>
              <Dot tone="warn" attention /> {waiting} {waiting === 1 ? "needs" : "need"} your answer
            </button>
          )}
          {live > 0 && (
            <button type="button" className={"pg-chip" + (f.status === "running" ? " is-on" : "")} aria-pressed={f.status === "running"}
              onClick={() => setQuery({ status: f.status === "running" ? null : "running" })}>
              <Dot tone="live" /> {live} running
            </button>
          )}
        </div>
      )}

      <div className="pg-filters">
        <SearchInput wrapperClassName="pg-filter-search" placeholder="Search goal, task, id, model…" aria-label="Search runs" value={q}
          onChange={(e) => { setQ(e.target.value); setQuery({ q: e.target.value.trim() || null }); }} />
        <Select aria-label="Status" value={f.status} onChange={(e) => setQuery({ status: e.target.value || null })} className="pg-filter">
          <option value="">Any status</option>
          <option value="attention">Needs attention</option>
          <option value="running">Running</option>
          {statuses.map((s) => <option key={s} value={s}>{statusLabel(s)}</option>)}
        </Select>
        <Select aria-label="Shape" value={f.shape} onChange={(e) => setQuery({ shape: e.target.value || null, mode: null })} className="pg-filter">
          <option value="">Any shape</option>
          {MODES.map((m) => <option key={m} value={m}>{SHAPE_LABEL[m]}</option>)}
        </Select>
        <Select aria-label="Task" value={f.task} onChange={(e) => setQuery({ task: e.target.value || null })} className="pg-filter">
          <option value="">Any task</option>
          <option value="goal">Custom goals</option>
          {tasks.map((t) => <option key={t} value={t}>{t}</option>)}
        </Select>
        <Select aria-label="Date" value={f.since} onChange={(e) => setQuery({ since: e.target.value || null })} className="pg-filter">
          <option value="">Any time</option>
          {Object.entries(SINCE).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </Select>
        <span className="pg-filter-count" aria-live="polite">
          {shown ? (filtered ? `${shown.length} of ${rows!.length}` : `${shown.length}`) : "–"} runs
        </span>
        {filtered && <Button size="sm" variant="ghost" onClick={clear}>Clear</Button>}
      </div>

      {err && (
        <Callout tone="err" title="Couldn’t load runs" action={<Button size="sm" onClick={() => { setErr(null); setAttempt(attempt + 1); }}>Retry</Button>}>
          {err}
        </Callout>
      )}

      <Table
        columns={COLUMNS}
        rows={err && !rows ? [] : shown}
        rowKey={(r) => r.run_id}
        rowHref={(r) => runHref(r.run_id)}
        sort={sort}
        onSortChange={(s) => setQuery({ sort: s.key === "started" && s.dir === "desc" ? null : (s.dir === "desc" ? "-" : "") + s.key })}
        caption="Runs"
        skeletonRows={8}
        className="pg-runs-table"
        empty={filtered
          ? <EmptyState compact icon={SearchX} title="No runs match." action={<Button size="sm" onClick={clear}>Clear filters</Button>} />
          : <EmptyState compact title="No runs yet." action={<Button size="sm" href="#/new" icon={<Icon icon={Plus} size={14} />}>New run</Button>} />}
      />
    </Page>
  );
}
