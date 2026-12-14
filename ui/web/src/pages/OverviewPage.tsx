// PLACEHOLDER (part A). Part B replaces this with the v2 Overview (DESIGN.md §4.1).
import { useEffect, useState } from "react";
import { Inbox, Plus } from "lucide-react";
import { api, type RunRow } from "../api";
import { runLabel } from "../components/common";
import {
  Button, Callout, EmptyState, Icon, Id, Money, Page, PageHeader, RelTime, Section, Stat, StatusBadge, Table, type Column,
} from "../ui";

const COLUMNS: Column<RunRow>[] = [
  { key: "status", header: "Status", cell: (r) => <StatusBadge status={r.status} />, width: 180 },
  { key: "run", header: "Run", cell: (r) => <span className="ui-inline">{runLabel(r.task, r.title) ?? "–"} <Id value={r.run_id} /></span> },
  { key: "cost", header: "Cost", cell: (r) => <Money value={r.cost_usd} />, numeric: true, sortValue: (r) => r.cost_usd },
  { key: "started", header: "Started", cell: (r) => <RelTime value={r.started_at} />, numeric: true, sortValue: (r) => r.started_at },
];

export function OverviewPage() {
  const [rows, setRows] = useState<RunRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    api.runs().then((r) => { if (alive) { setRows(r); setErr(null); } }).catch((e) => { if (alive) setErr(String(e)); });
    return () => { alive = false; };
  }, [attempt]);

  const spend = rows?.reduce((s, r) => s + (r.cost_usd ?? 0), 0);
  const tested = rows?.filter((r) => r.tests_total) ?? [];
  const passed = tested.filter((r) => r.tests_passed === r.tests_total).length;
  return (
    <Page>
      <PageHeader title="Overview" description="Local workbench · Stages 0–5"
        actions={<Button variant="primary" href="#/new" icon={<Icon icon={Plus} size={14} />}>New run</Button>} />
      {err && <Callout tone="err" title="Couldn’t load runs" action={<Button size="sm" onClick={() => setAttempt(attempt + 1)}>Retry</Button>}>{err}</Callout>}
      <div className="ui-stat-grid">
        <Stat label="Spend (all runs)" value={rows ? <Money value={spend ?? 0} /> : "–"} />
        <Stat label="Runs" value={rows ? rows.length : "–"} href="#/runs" />
        <Stat label="Hidden-test pass" value={tested.length ? `${Math.round((passed / tested.length) * 100)}%` : "–"} sub={tested.length ? `${passed}/${tested.length} runs` : "no tested runs"} />
      </div>
      <Section title="Recent runs" actions={<Button size="sm" variant="ghost" href="#/runs">View all</Button>}>
        <Table
          columns={COLUMNS}
          rows={rows?.slice(0, 8) ?? (err ? [] : null)}
          rowKey={(r) => r.run_id}
          rowHref={(r) => `#/runs/${r.run_id}`}
          caption="Recent runs"
          empty={<EmptyState icon={Inbox} title="No runs yet" action={<Button size="sm" variant="primary" href="#/new">New run</Button>} />}
        />
      </Section>
    </Page>
  );
}
