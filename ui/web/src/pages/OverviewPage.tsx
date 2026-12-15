// Overview (#/), DESIGN.md §4 (v3): one line first ("2 runs need you." / "Nothing needs you."), then the
// needs-you runs as cards with Answer, the working runs, recent runs, and the totals last and quiet.
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, Inbox, MessageCircleQuestion, Plus } from "lucide-react";
import { api, type RunRow } from "../api";
import { runHref } from "../lib/router";
import {
  Button, Callout, Card, Dot, EmptyState, Icon, Id, Loading, Meter, Money, Page, RelTime, Section, Skeleton,
  Stat, StatusBadge, fmtCost,
} from "../ui";
import { isLive, median, needsYou, runName, startedWithin, TestsCell, TreeShape } from "./runInfo";
import "./pages.css";

const MONTH = 30 * 24 * 3600e3;
const RECENT = 6;

/** Live spend for running runs: the run row has no cost until run_finished, so read the unit's ledger. */
function useLiveSpend(running: RunRow[]): Record<string, number | null> {
  const ids = running.slice(0, 3).map((r) => r.run_id).join(",");
  const [spend, setSpend] = useState<Record<string, number | null>>({});
  useEffect(() => {
    if (!ids) return;
    let alive = true;
    const load = () => Promise.all(ids.split(",").map((id) =>
      api.run(id).then((d) => [id, d.unit?.spent_usd ?? null] as const, () => [id, null] as const),
    )).then((pairs) => { if (alive) setSpend(Object.fromEntries(pairs)); });
    load();
    const t = setInterval(load, 10_000);
    return () => { alive = false; clearInterval(t); };
  }, [ids]);
  return spend;
}

/** The one line the page leads with: what needs you, then what is working. */
function headline(waiting: number, live: number): { first: string; then: string } {
  const first = waiting ? `${waiting} ${waiting === 1 ? "run needs" : "runs need"} you.` : "Nothing needs you.";
  const then = live ? `${live} ${live === 1 ? "run is" : "runs are"} working.` : waiting ? "" : "No run is working.";
  return { first, then };
}

export function OverviewPage() {
  const [rows, setRows] = useState<RunRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    const load = () => api.runs().then((r) => { if (alive) { setRows(r); setErr(null); } })
      .catch((e) => { if (alive) setErr(e instanceof Error ? e.message : String(e)); });
    load();
    const t = setInterval(load, 5_000); // cheap; run pages stream over SSE
    return () => { alive = false; clearInterval(t); };
  }, [attempt]);

  const kpi = useMemo(() => {
    if (!rows) return null;
    const month = rows.filter((r) => startedWithin(r, MONTH));
    const spend = month.reduce((s, r) => s + (r.cost_usd ?? 0), 0);
    const tested = rows.filter((r) => r.task !== "goal" && r.tests_total);
    const passed = tested.filter((r) => r.tests_passed === r.tests_total).length;
    const costs = rows.filter((r) => r.status != null && r.cost_usd != null).map((r) => r.cost_usd!);
    const live = rows.filter(isLive).length, waiting = rows.filter(needsYou).length;
    return { spend, monthRuns: month.length, tested: tested.length, passed, median: median(costs), live, waiting };
  }, [rows]);

  const waiting = useMemo(() => (rows ?? []).filter(needsYou), [rows]);
  const working = useMemo(() => (rows ?? []).filter(isLive), [rows]);
  const liveSpend = useLiveSpend(working);
  const loading = rows == null && !err;
  const empty = rows != null && rows.length === 0;
  const line = kpi && headline(kpi.waiting, kpi.live);

  return (
    <Page className="pg-overview">
      {empty ? <h1 className="sr-only">Overview</h1> : (
        <header className="pg-lead">
          <h1 className="pg-lead-title">
            {line ? <>{line.first}{line.then && <span className="pg-lead-then"> {line.then}</span>}</> : "Overview"}
          </h1>
        </header>
      )}

      {err && (
        <Callout tone="err" title="Couldn’t load runs" action={<Button size="sm" onClick={() => { setErr(null); setAttempt(attempt + 1); }}>Retry</Button>}>
          {err}
        </Callout>
      )}

      {loading ? (
        <Loading label="Loading overview…">
          <div className="pg-card-grid">
            {Array.from({ length: 3 }, (_, i) => <RunCardSkeleton key={i} />)}
          </div>
          <div className="ui-stat-grid pg-section-gap">
            {Array.from({ length: 4 }, (_, i) => (
              <Card key={i} className="pg-stat-skel"><Skeleton width={80} /><Skeleton width={96} height={24} /><Skeleton width={64} /></Card>
            ))}
          </div>
        </Loading>
      ) : empty ? (
        <EmptyState icon={Inbox} title="No runs yet."
          action={<Button variant="primary" href="#/new" icon={<Icon icon={Plus} size={14} />} kbd="N">New run</Button>} />
      ) : rows && kpi && (
        <>
          {waiting.length > 0 && (
            <Section title="Needs you" className="pg-needs">
              <ul className="pg-needs-grid">
                {/* One blue per screen: the first card's Answer is the primary action, the rest are outlined. */}
                {waiting.map((r, i) => <NeedsYouCard key={r.run_id} row={r} primary={i === 0} />)}
              </ul>
            </Section>
          )}

          {working.length > 0 && (
            <Section title="Working">
              <Card padding={false} className="pg-attn">
                <ul className="pg-attn-list">
                  {working.map((r) => <WorkingRow key={r.run_id} row={r} spent={liveSpend[r.run_id]} />)}
                </ul>
              </Card>
            </Section>
          )}

          <Section title="Recent"
            actions={<Button size="sm" variant="ghost" href="#/runs" iconRight={<Icon icon={ArrowRight} size={14} />}>All runs</Button>}>
            <div className="pg-card-grid">
              {rows.slice(0, RECENT).map((r) => <RunCard key={r.run_id} row={r} />)}
            </div>
          </Section>

          <Section title="Totals" className="pg-kpis">
            <div className="ui-stat-grid" aria-label="Totals">
              <Stat className="pg-kpi" label="Spend (30d)" value={<Money value={kpi.spend} />} sub={`${kpi.monthRuns} ${kpi.monthRuns === 1 ? "run" : "runs"} in 30 days`} />
              <Stat className="pg-kpi" label="Runs" value={rows.length} href="#/runs"
                sub={kpi.live || kpi.waiting
                  ? [kpi.live && `${kpi.live} running`, kpi.waiting && `${kpi.waiting} need${kpi.waiting === 1 ? "s" : ""} you`].filter(Boolean).join(" · ")
                  : "none running"} />
              <Stat className="pg-kpi" label="Hidden-test pass" value={kpi.tested ? `${Math.round((kpi.passed / kpi.tested) * 100)}%` : "–"}
                sub={kpi.tested ? `${kpi.passed}/${kpi.tested} demo runs all green` : "no tested runs yet"} />
              <Stat className="pg-kpi" label="Median cost" value={kpi.median == null ? "–" : fmtCost(kpi.median)} sub="per finished run" />
            </div>
          </Section>
        </>
      )}
    </Page>
  );
}

/** A run that waits on you: what it is, how long it has waited, and Answer. */
function NeedsYouCard({ row, primary }: { row: RunRow; primary: boolean }) {
  return (
    <li className="pg-attn-row pg-needcard" data-status="needs_human">
      <div className="pg-needcard-state"><Dot tone="warn" attention /> Waiting for your answer</div>
      <a className="pg-needcard-name" href={runHref(row.run_id)} title={runName(row)}>{runName(row)}</a>
      <div className="pg-needcard-meta">
        <span>Started <RelTime value={row.started_at} /></span>
        {row.cost_usd != null && <Money value={row.cost_usd} />}
      </div>
      <div className="pg-needcard-action">
        <Button size="sm" variant={primary ? "primary" : "secondary"} href={runHref(row.run_id)}
          icon={<Icon icon={MessageCircleQuestion} size={14} />}>Answer</Button>
      </div>
    </li>
  );
}

/** A running run: name, tree shape, live spend against its budget, age, Open. */
function WorkingRow({ row, spent }: { row: RunRow; spent: number | null | undefined }) {
  return (
    <li className="pg-attn-row" data-status={row.status ?? "running"}>
      <Dot tone="live" label="Running" />
      <a className="pg-attn-name" href={runHref(row.run_id)} title={runName(row)}>{runName(row)}</a>
      <span className="pg-attn-meta ui-hide-mobile"><TreeShape row={row} /></span>
      <span className="pg-attn-spend">
        <Meter value={spent ?? row.cost_usd ?? 0} max={row.budget_usd} width={72} label="Live spend against budget" />
      </span>
      <RelTime value={row.started_at} className="pg-attn-time ui-hide-mobile" />
      <span className="pg-attn-action">
        <Button size="sm" variant="ghost" href={runHref(row.run_id)} iconRight={<Icon icon={ArrowRight} size={14} />}>Open</Button>
      </span>
    </li>
  );
}

/** One recent run: name + status, id and model, tree shape, then tests · cost · when. */
export function RunCard({ row }: { row: RunRow }) {
  return (
    <Card href={runHref(row.run_id)} className="pg-runcard" aria-label={`${runName(row)}, ${row.status ?? "running"}`}>
      <div className="pg-runcard-head">
        <span className="pg-runcard-name" title={runName(row)}>{runName(row)}</span>
        <StatusBadge status={row.status} />
      </div>
      <div className="pg-runcard-sub">
        <Id value={row.run_id} copy={false} />
        {row.model && <span className="ui-faint pg-ellipsis">{row.model}</span>}
      </div>
      <div className="pg-runcard-shape"><TreeShape row={row} /></div>
      <div className="pg-runcard-foot">
        <span className="pg-runcard-stat"><span className="ui-faint">Tests</span> <TestsCell row={row} /></span>
        <span className="pg-runcard-stat"><Money value={row.cost_usd} /></span>
        <RelTime value={row.started_at} className="pg-runcard-time" />
      </div>
    </Card>
  );
}

function RunCardSkeleton() {
  return (
    <Card className="pg-runcard">
      <div className="pg-runcard-head"><Skeleton width="55%" height={14} /><Skeleton width={64} height={20} /></div>
      <Skeleton width="40%" />
      <Skeleton width="60%" />
      <div className="pg-runcard-foot"><Skeleton width={56} /><Skeleton width={40} /><Skeleton width={48} /></div>
    </Card>
  );
}
