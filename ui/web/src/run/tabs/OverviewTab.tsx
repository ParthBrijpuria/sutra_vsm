// Run · Overview (DESIGN.md §4.3, part C): what happened (built in code from events + report),
// hidden tests, the audit result, the final report, the charter, questions & answers, invented
// scope and mismatch warnings, plus a mini org tree that links to Organisation.
// src/stage.test.tsx "resume…" renders this tab: the Questions form lives here, and the deliverable
// card fetches api.deliverable again when the run closes (status / closedAt change).
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, Download, ExternalLink, FileText, FlaskConical, ShieldAlert } from "lucide-react";
import { api, type Deliverable, type RunDetail } from "../../api";
import { AUDIT_ONLY } from "../../components/common";
import { go, runHref } from "../../lib/router";
import { runOutcome } from "../../lib/timeline";
import { Badge, Button, Callout, EmptyState, Icon, Skeleton, TreeView, type TreeNode } from "../../ui";
import { choiceTag } from "../../lib/choice";
import { indexUnits, pauseState, shortUnit, testsFromEvents, unitMode, unitTasks, unitTitle, type HiddenTests } from "../rc/model";
import { CharterView, ChecksList, Disclosure, Questions, RcCard, RemovedScope, ReportView, Verdict } from "../rc/parts";
import { whatHappened } from "../rc/summary";
import type { RunTabProps } from "../types";
import "../rc/rc.css";

export function OverviewTab({ id, detail, events, resume }: RunTabProps) {
  const u = detail.unit;
  const lines = useMemo(() => whatHappened(detail, events), [detail, events]);
  const closed = events.at(-1)?.type === "run_closed" ? events.at(-1)?.seq : undefined;
  const status = u?.status ?? runOutcome(events).status;
  const tests = useHiddenTests(id, detail, events);
  const report = u && u.status !== "running" ? u.report : null;
  const auditPassed = report?.audit?.passed ?? u?.verdicts.at(-1)?.passed ?? null;
  const reworks = report?.audit?.rework_rounds ?? Math.max(0, (u?.verdicts.length ?? 1) - 1);

  return (
    <div className="rc-ov">
      <div className="rc-ov-main">
        <RcCard title="What happened" className="rc-what">
          <ul className="rc-lines">
            {lines.map((l, i) => (
              <li key={i} className={`rc-line rc-line-${l.key}`} data-tone={l.tone ?? "neutral"}>{l.text}</li>
            ))}
          </ul>
          <div className="rc-facts">
            <span className="rc-fact">
              <Icon icon={FlaskConical} size={14} />
              {tests === undefined ? <Skeleton width={64} /> : tests ? (
                <span className="ui-inline">Hidden tests <b className="ui-mono">{tests.passed}/{tests.total}</b>
                  <Verdict passed={tests.failed === 0 && !tests.errors} /></span>
              ) : <span className="rc-muted">{AUDIT_ONLY}</span>}
            </span>
            {u && (
              <span className="rc-fact">
                <Icon icon={ShieldAlert} size={14} />
                <span className="ui-inline">Audit <Verdict passed={auditPassed} />
                  {auditPassed != null && <span className="rc-muted">{reworks ? `${reworks} rework ${reworks === 1 ? "round" : "rounds"}` : "first round"}</span>}</span>
              </span>
            )}
          </div>
        </RcCard>

        {u && <Questions unit={u} id={id} resume={resume} />}
        {groupMismatches(u?.mismatches ?? []).map(({ m, n, unit }, i) => (
          <Callout key={i} tone="err" title={`${m.kind === "acceptance" ? "Hidden acceptance mismatch" : "Report mismatch"}${unit ? ` · ${shortUnit(unit, u!.unit_id)}` : ""}${n > 1 ? ` · ${n}×` : ""}`}>
            The worker said {String(m.claimed)}; the checks say {String(m.actual)}. The checks win.
          </Callout>
        ))}
        {u?.guard_blocks.map((g) => (
          <Callout key={g.seq} tone="err" title={`Blocked by S3 · ${g.kind}`}>{g.reason}</Callout>
        ))}

        {u ? (
          <RcCard title="Final report" right={report ? <Badge tone={report.status === "done" ? "ok" : "err"} dot>{report.status.replaceAll("_", " ")}</Badge> : undefined}>
            {report ? <ReportView report={report} /> : <p className="rc-muted">The report appears when the unit finishes.</p>}
          </RcCard>
        ) : (
          <RcCard title="Result">
            <p className="rc-p">{runOutcome(events).status ?? "Running"} · plain run</p>
          </RcCard>
        )}

        {u && (
          <RcCard title="Charter" right={u.charter ? <span className="rc-muted rc-small">S5 identity · written from your words</span> : undefined}>
            {u.charter ? <CharterView charter={u.charter} /> : <p className="rc-p">{u.goal}</p>}
            {!!u.invented_scope.length && <RemovedScope items={u.invented_scope} />}
          </RcCard>
        )}
      </div>

      <aside className="rc-ov-side">
        {u && <MiniOrg id={id} detail={detail} events={events} />}
        <TestsCard tests={tests} />
        <DeliverableCard id={id} status={status} closedAt={closed} />
      </aside>
    </div>
  );
}

type Mismatch = NonNullable<RunDetail["unit"]>["mismatches"][number] & { unit_id?: string };

/** The same mismatch is often reported once per spot check: show it once with a count. */
function groupMismatches(items: Mismatch[]) {
  const out: { m: Mismatch; n: number; unit?: string }[] = [];
  for (const m of items) {
    const hit = out.find((g) => g.m.kind === m.kind && g.m.claimed === m.claimed && g.m.actual === m.actual && g.unit === m.unit_id);
    if (hit) hit.n++;
    else out.push({ m, n: 1, unit: m.unit_id });
  }
  return out;
}

/** Hidden tests: `/api/runs/<id>/tests` when the run has them, else the tests_checked event.
 *  undefined = loading, null = none. */
function useHiddenTests(id: string, detail: RunDetail, events: RunTabProps["events"]): HiddenTests | null | undefined {
  const fromEvents = testsFromEvents(events);
  const [fetched, setFetched] = useState<HiddenTests | null | undefined>(detail.has_tests ? undefined : null);
  useEffect(() => {
    if (!detail.has_tests) { setFetched(null); return; }
    let active = true;
    fetch(`/api/runs/${encodeURIComponent(id)}/tests`)
      .then((r) => (r.ok ? r.json() : null))
      .then((t) => { if (active) setFetched(t && typeof t.total === "number" ? t : null); })
      .catch(() => { if (active) setFetched(null); });
    return () => { active = false; };
  }, [id, detail.has_tests]);
  if (fetched) return fetched;
  if (fromEvents) return fromEvents;
  return fetched;
}

function TestsCard({ tests }: { tests: HiddenTests | null | undefined }) {
  const failing = tests?.cases?.filter((c) => c.outcome !== "passed") ?? [];
  return (
    <RcCard title="Hidden tests" label="Hidden tests">
      {tests === undefined ? <Skeleton height={16} /> : !tests ? (
        <p className="rc-muted rc-small">{AUDIT_ONLY}</p>
      ) : (
        <div className="rc-stack-sm">
          <div className="rc-tests-head">
            <span className="rc-big ui-mono">{tests.passed}<span className="rc-muted">/{tests.total}</span></span>
            <Verdict passed={tests.failed === 0 && !tests.errors} />
          </div>
          <div className="rc-bar" role="meter" aria-label="Hidden tests passed" aria-valuemin={0} aria-valuemax={tests.total} aria-valuenow={tests.passed}>
            <span className="rc-bar-ok" style={{ width: `${(100 * tests.passed) / (tests.total || 1)}%` }} />
            <span className="rc-bar-err" style={{ width: `${(100 * (tests.total - tests.passed)) / (tests.total || 1)}%` }} />
          </div>
          {!!failing.length && (
            <ChecksList checks={failing.map((c) => ({ name: c.name.split("::").at(-1) ?? c.name, passed: false, detail: c.message || c.outcome }))} />
          )}
          {!!tests.cases?.length && (
            <Disclosure summary="All cases" meta={tests.cases.length}>
              <ChecksList checks={tests.cases.map((c) => ({ name: c.name.split("::").at(-1) ?? c.name, passed: c.outcome === "passed", detail: c.outcome === "passed" ? "" : c.message || c.outcome }))} />
            </Disclosure>
          )}
        </div>
      )}
    </RcCard>
  );
}

function MiniOrg({ id, detail, events }: { id: string; detail: RunDetail; events: RunTabProps["events"] }) {
  const idx = useMemo(() => indexUnits(detail.unit), [detail.unit]);
  const { paused } = pauseState(events);
  const root = idx.root!.unit_id;
  const build = (uid: string): TreeNode => {
    const u = idx.byId.get(uid)!;
    const tasks = unitMode(u) === "delegate" ? unitTasks(u).length : 0;
    return {
      id: uid,
      label: <span className="rc-node"><span className="rc-node-id ui-mono">{shortUnit(uid, root)}</span><span className="rc-node-title">{unitTitle(idx, uid)}</span></span>,
      status: u.status === "running" ? null : u.status,
      mode: choiceTag(unitMode(u)),
      meta: paused.has(uid) ? <Badge tone="warn">Paused</Badge> : tasks ? <span className="rc-muted rc-small ui-mono">{tasks} tasks</span> : undefined,
      children: (u.children ?? []).map((c) => build(c.unit_id)),
    };
  };
  const nodes = [build(root)];
  return (
    <RcCard
      title="Organisation"
      label="Organisation"
      right={<span className="rc-muted rc-small ui-mono">{idx.list.length} {idx.list.length === 1 ? "unit" : "units"}{idx.version ? ` · v${idx.version}` : ""}</span>}
    >
      <TreeView nodes={nodes} label="Units" className="rc-mini-tree" onSelect={(uid) => go(`/runs/${encodeURIComponent(id)}/organisation`, { unit: uid })} />
      <div className="rc-card-foot">
        <Button size="sm" variant="ghost" href={runHref(id, "organisation")} iconRight={<Icon icon={ArrowRight} size={14} />}>Open organisation</Button>
      </div>
    </RcCard>
  );
}

function DeliverableCard({ id, status, closedAt }: { id: string; status?: string | null; closedAt?: number }) {
  const [data, setData] = useState<Deliverable>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    setFailed(false);
    api.deliverable(id).then((d) => { if (active) setData(d); }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [id, status, closedAt]);
  const files = data?.files.filter((f) => !f.test) ?? [];
  const tests = data?.files.filter((f) => f.test) ?? [];
  return (
    <RcCard title="Deliverable" label="Deliverable summary">
      {failed ? <p className="rc-muted rc-small">Couldn’t load the files.</p>
        : !data ? <Skeleton height={16} />
        : !data.available ? (
          <EmptyState compact icon={FileText} title="The deliverable appears here when the unit finishes." />
        ) : (
          <div className="rc-stack-sm">
            <div className="rc-small">
              <b className="ui-mono">{files.length}</b> {files.length === 1 ? "file" : "files"}
              {!!tests.length && <span className="rc-muted"> · {tests.length} test {tests.length === 1 ? "file" : "files"}</span>}
              {data.kind === "web" && <span className="rc-muted"> · web app</span>}
            </div>
            <ul className="rc-files">
              {files.slice(0, 6).map((f) => <li key={f.path} className="ui-mono">{f.path}</li>)}
              {files.length > 6 && <li className="rc-muted">+{files.length - 6} more</li>}
            </ul>
            <div className="ui-inline rc-wrap">
              {data.kind === "web" && data.url && (
                <Button size="sm" variant="primary" href={data.url} iconRight={<Icon icon={ExternalLink} size={14} />}>Open app</Button>
              )}
              <Button size="sm" href={data.zip_url} icon={<Icon icon={Download} size={14} />}>Download .zip</Button>
              <Button size="sm" variant="ghost" href={runHref(id, "deliverable")} iconRight={<Icon icon={ArrowRight} size={14} />}>Files</Button>
            </div>
          </div>
        )}
    </RcCard>
  );
}

