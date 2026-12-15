// Run · Overview (DESIGN.md §4 "Run page"). v3: one thing first. When the run waits for the
// person, the QuestionCard leads. Then one sentence of what happened (the outcome line of the
// built-in summary) with the hidden tests and audit verdict, and how it got there one click below.
// The evidence (hidden tests, deliverable, final report, charter) sits in quiet disclosures. The
// mini org tree moved to the run side panel (Structure), which RunPage shows beside this tab.
// src/stage.test.tsx "resume…" renders this tab: the QuestionCard lives here on Overview, and the
// deliverable disclosure fetches api.deliverable again when the run closes (status / closedAt change).
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ArrowRight, Download, ExternalLink } from "lucide-react";
import { api, type Deliverable, type RunDetail } from "../../api";
import { AUDIT_ONLY } from "../../components/common";
import { runHref } from "../../lib/router";
import { runOutcome } from "../../lib/timeline";
import { Button, Callout, Icon, Skeleton, statusLabel } from "../../ui";
import { RunQuestions } from "../cards/RunQuestions";
import { shortUnit, testsFromEvents, type HiddenTests } from "../rc/model";
import { CharterView, ChecksList, Disclosure, Questions, RemovedScope, ReportView, Verdict } from "../rc/parts";
import { whatHappened } from "../rc/summary";
import type { RunTabProps } from "../types";
import "../rc/rc.css";
import "./overview.css";

export function OverviewTab({ id, detail, events, resume }: RunTabProps) {
  const u = detail.unit;
  const lines = useMemo(() => whatHappened(detail, events), [detail, events]);
  const closed = events.at(-1)?.type === "run_closed" ? events.at(-1)?.seq : undefined;
  const status = u?.status ?? runOutcome(events).status;
  const tests = useHiddenTests(id, detail, events);
  const report = u && u.status !== "running" ? u.report : null;
  const auditPassed = report?.audit?.passed ?? u?.verdicts.at(-1)?.passed ?? null;
  const reworks = report?.audit?.rework_rounds ?? Math.max(0, (u?.verdicts.length ?? 1) - 1);
  const waiting = u?.status === "needs_human";
  const outcome = lines.find((l) => l.key === "outcome");
  const story = lines.filter((l) => l !== outcome);
  const doneChecks = u?.charter?.done_checks?.length ?? 0;

  return (
    <div className="rc-ov ov3">
      {waiting && <RunQuestions id={id} unit={u} resume={resume} />}

      <section className="rc-what ov-what" aria-label="What happened">
        <p className="ov-lead" data-tone={outcome?.tone ?? "neutral"}>
          {outcome ? <OutcomeText text={outcome.text} /> : story[0]?.text}
        </p>
        <div className="ov-facts">
          <span className="ov-fact">
            {tests === undefined ? <Skeleton width={64} /> : tests ? (
              <>Hidden tests <b className="ui-mono">{tests.passed}/{tests.total}</b> <Verdict passed={tests.failed === 0 && !tests.errors} /></>
            ) : <span className="ov-muted">{AUDIT_ONLY}</span>}
          </span>
          {u && (
            <span className="ov-fact">
              Audit <Verdict passed={auditPassed} />
              {auditPassed != null && <span className="ov-muted">{reworks ? `${reworks} rework ${reworks === 1 ? "round" : "rounds"}` : "first round"}</span>}
            </span>
          )}
        </div>
        {!!story.length && (
          <details className="ov-more">
            <summary>How it got there <span className="ov-count">{story.length} {story.length === 1 ? "step" : "steps"}</span></summary>
            <ul className="rc-lines ov-lines">
              {lines.map((l, i) => (
                <li key={i} className={`rc-line rc-line-${l.key}`} data-tone={l.tone ?? "neutral"}>{l.text}</li>
              ))}
            </ul>
          </details>
        )}
      </section>

      {groupMismatches(u?.mismatches ?? []).map(({ m, n, unit }, i) => (
        <Callout key={i} tone="err" title={`${m.kind === "acceptance" ? "Hidden acceptance mismatch" : "Report mismatch"}${unit ? ` · ${shortUnit(unit, u!.unit_id)}` : ""}${n > 1 ? ` · ${n}×` : ""}`}>
          The worker said {String(m.claimed)}; the checks say {String(m.actual)}. The checks win.
        </Callout>
      ))}
      {u?.guard_blocks.map((g) => (
        <Callout key={g.seq} tone="err" title={`Blocked by S3 · ${g.kind}`}>{g.reason}</Callout>
      ))}

      {u && !waiting && <Questions unit={u} id={id} resume={resume} />}

      <div className="ov-evidence">
        <TestsEvidence tests={tests} />
        <DeliverableEvidence id={id} status={status} closedAt={closed} />
        {u ? (
          <Evidence title="Final report" meta={report ? statusLabel(report.status) : "when the unit finishes"}>
            {report ? <ReportView report={report} /> : <p className="ov-muted">The report appears when the unit finishes.</p>}
          </Evidence>
        ) : (
          <Evidence title="Result" meta="plain run" open>
            <p className="rc-p">{runOutcome(events).status ?? "Running"} · plain run</p>
          </Evidence>
        )}
        {u && (
          <Evidence title="Charter" meta={doneChecks ? `${doneChecks} done ${doneChecks === 1 ? "check" : "checks"}` : undefined}>
            {u.charter ? <CharterView charter={u.charter} /> : <p className="rc-p">{u.goal}</p>}
            {!!u.invented_scope.length && <RemovedScope items={u.invented_scope} />}
          </Evidence>
        )}
      </div>
    </div>
  );
}

/** "Outcome: Failed: …": the word "Outcome" stays (it is part of the summary text) but quiet. */
function OutcomeText({ text }: { text: string }) {
  const m = /^Outcome:\s*/.exec(text);
  if (!m) return <>{text}</>;
  return <><span className="ov-lead-k">Outcome: </span>{text.slice(m[0].length)}</>;
}

/** One quiet disclosure row of evidence. A native <details>, so the content stays in the page
 *  (find in page, tests) while it is closed. */
function Evidence({ title, meta, open, label, children }: {
  title: string; meta?: ReactNode; open?: boolean; label?: string; children: ReactNode;
}) {
  return (
    <details className="ov-ev" open={open} aria-label={label ?? title}>
      <summary>
        <span className="ov-ev-title">{title}</span>
        {meta != null && <span className="ov-ev-meta">{meta}</span>}
      </summary>
      <div className="ov-ev-body">{children}</div>
    </details>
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

function TestsEvidence({ tests }: { tests: HiddenTests | null | undefined }) {
  const failing = tests?.cases?.filter((c) => c.outcome !== "passed") ?? [];
  const meta = tests === undefined ? "loading" : tests ? <span className="ui-mono">{tests.passed}/{tests.total}</span> : "none";
  return (
    <Evidence title="Hidden tests" meta={meta}>
      {tests === undefined ? <Skeleton height={16} /> : !tests ? (
        <p className="ov-muted">{AUDIT_ONLY}</p>
      ) : (
        <div className="ov-stack">
          <div className="ov-tests-head">
            <span className="ui-mono">{tests.passed}<span className="ov-muted">/{tests.total}</span></span>
            <Verdict passed={tests.failed === 0 && !tests.errors} />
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
    </Evidence>
  );
}

function DeliverableEvidence({ id, status, closedAt }: { id: string; status?: string | null; closedAt?: number }) {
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
  const meta = failed ? "couldn’t load" : !data ? "loading" : !data.available ? "not yet"
    : `${files.length} ${files.length === 1 ? "file" : "files"}${data.kind === "web" ? " · web app" : ""}`;
  return (
    <Evidence title="Deliverable" label="Deliverable summary" meta={meta}>
      {failed ? <p className="ov-muted">Couldn’t load the files.</p>
        : !data ? <Skeleton height={16} />
        : !data.available ? (
          <p className="ov-muted">The deliverable appears here when the unit finishes.</p>
        ) : (
          <div className="ov-stack">
            <div className="ov-small">
              {files.length} {files.length === 1 ? "file" : "files"}
              {!!tests.length && <span className="ov-muted"> · {tests.length} test {tests.length === 1 ? "file" : "files"}</span>}
              {data.kind === "web" && <span className="ov-muted"> · web app</span>}
            </div>
            <ul className="ov-files">
              {files.slice(0, 6).map((f) => <li key={f.path} className="ui-mono">{f.path}</li>)}
              {files.length > 6 && <li className="ov-muted">{files.length - 6} more</li>}
            </ul>
            <div className="ov-actions">
              {data.kind === "web" && data.url && (
                <Button size="sm" href={data.url} iconRight={<Icon icon={ExternalLink} size={14} />}>Open app</Button>
              )}
              <Button size="sm" href={data.zip_url} icon={<Icon icon={Download} size={14} />}>Download .zip</Button>
              <Button size="sm" variant="ghost" href={runHref(id, "deliverable")} iconRight={<Icon icon={ArrowRight} size={14} />}>Files</Button>
            </div>
          </div>
        )}
    </Evidence>
  );
}
