// Overview (#/), DESIGN.md §4.1: KPIs, what needs you, recent runs as cards, quick New run.
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, Inbox, MessageCircleQuestion, Plus } from "lucide-react";
import { api, type RunRow } from "../api";
import { runHref } from "../lib/router";
import {
  Button, Callout, Card, EmptyState, Icon, Id, Loading, Meter, Money, Page, PageHeader, RelTime, Section, Skeleton,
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

  const attention = useMemo(() => (rows ?? []).filter((r) => needsYou(r) || isLive(r))
    .sort((a, b) => Number(isLive(a)) - Number(isLive(b))), [rows]); // needs_human first
  const liveSpend = useLiveSpend(attention.filter(isLive));
  const loading = rows == null && !err;

  return (
    <Page className="pg-overview">
      <PageHeader title="Overview" description="Local workbench · Stages 0–5"
        actions={<Button variant="primary" href="#/new" icon={<Icon icon={Plus} size={14} />} kbd="N">New run</Button>} />

      {err && (
        <Callout tone="err" title="Couldn’t load runs" action={<Button size="sm" onClick={() => { setErr(null); setAttempt(attempt + 1); }}>Retry</Button>}>
          {err}
        </Callout>
      )}

      {loading ? (
        <Loading label="Loading overview…">
          <div className="ui-stat-grid">
            {Array.from({ length: 4 }, (_, i) => (
              <Card key={i} className="pg-stat-skel"><Skeleton width={80} /><Skeleton width={96} height={32} /><Skeleton width={64} /></Card>
            ))}
          </div>
          <div className="pg-card-grid pg-section-gap">
            {Array.from({ length: 3 }, (_, i) => <RunCardSkeleton key={i} />)}
          </div>
        </Loading>
      ) : rows && rows.length === 0 ? (
        <EmptyState icon={Inbox} title="No runs yet" description="Start one from a goal or a demo task."
          action={<Button variant="primary" href="#/new" icon={<Icon icon={Plus} size={14} />}>New run</Button>} />
      ) : rows && kpi && (
        <>
          <div className="ui-stat-grid" aria-label="Totals">
            <Stat label="Spend (30d)" value={<Money value={kpi.spend} />} sub={`${kpi.monthRuns} ${kpi.monthRuns === 1 ? "run" : "runs"} in 30 days`} />
            <Stat label="Runs" value={rows.length} href="#/runs"
              sub={kpi.live || kpi.waiting
                ? [kpi.live && `${kpi.live} running`, kpi.waiting && `${kpi.waiting} need${kpi.waiting === 1 ? "s" : ""} you`].filter(Boolean).join(" · ")
                : "none running"} />
            <Stat label="Hidden-test pass" value={kpi.tested ? `${Math.round((kpi.passed / kpi.tested) * 100)}%` : "–"}
              sub={kpi.tested ? `${kpi.passed}/${kpi.tested} demo runs all green` : "no tested runs yet"} />
            <Stat label="Median cost" value={kpi.median == null ? "–" : fmtCost(kpi.median)} sub="per finished run" />
          </div>

          {attention.length > 0 && (
            <Section title="Needs attention" description="Runs waiting on you, then runs still going.">
              <Card padding={false} className="pg-attn">
                <ul className="pg-attn-list">
                  {attention.map((r) => <AttentionRow key={r.run_id} row={r} spent={liveSpend[r.run_id]} />)}
                </ul>
              </Card>
            </Section>
          )}

          <Section title="Recent runs"
            actions={<Button size="sm" variant="ghost" href="#/runs" iconRight={<Icon icon={ArrowRight} size={14} />}>View all</Button>}>
            <div className="pg-card-grid">
              {rows.slice(0, RECENT).map((r) => <RunCard key={r.run_id} row={r} />)}
            </div>
          </Section>
        </>
      )}
    </Page>
  );
}

function AttentionRow({ row, spent }: { row: RunRow; spent: number | null | undefined }) {
  const waiting = needsYou(row);
  return (
    <li className="pg-attn-row" data-status={row.status ?? "running"}>
      <StatusBadge status={row.status} />
      <a className="pg-attn-name" href={runHref(row.run_id)} title={runName(row)}>{runName(row)}</a>
      <span className="pg-attn-meta ui-hide-mobile"><TreeShape row={row} /></span>
      <span className="pg-attn-spend">
        {waiting
          ? <span className="ui-faint">paused</span>
          : <Meter value={spent ?? row.cost_usd ?? 0} max={row.budget_usd} width={72} label="Live spend against budget" />}
      </span>
      <RelTime value={row.started_at} className="pg-attn-time ui-hide-mobile" />
      <span className="pg-attn-action">
        {waiting
          ? <Button size="sm" variant="primary" href={runHref(row.run_id)} icon={<Icon icon={MessageCircleQuestion} size={14} />}>Answer</Button>
          : <Button size="sm" variant="ghost" href={runHref(row.run_id)} iconRight={<Icon icon={ArrowRight} size={14} />}>Open</Button>}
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
