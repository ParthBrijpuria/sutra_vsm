// Shared pieces for the Overview, Organisation and Decisions tabs (part C, prefix rc-).
// Restyled from the v1 UnitView cards (charter, checks, findings, audit, report, questions).
import { useId, useState, type ReactNode } from "react";
import { Check as CheckIcon, ChevronRight, Minus, X } from "lucide-react";
import { api, type Charter, type Check, type Finding, type SourceItem, type Unit } from "../../api";
import { sourceParts } from "../../lib/sources";
import { Badge, Button, Callout, Icon, KeyValue, Money, Duration, Textarea } from "../../ui";
import { auditRounds } from "./model";

/** Expand/collapse row. Not a <details>: v1 styles `details summary` globally. */
export function Disclosure({ summary, meta, children, defaultOpen = false, className }: {
  summary: ReactNode; meta?: ReactNode; children: ReactNode; defaultOpen?: boolean; className?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div className={"rc-disc" + (open ? " is-open" : "") + (className ? ` ${className}` : "")}>
      <button type="button" className="rc-disc-head" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <Icon icon={ChevronRight} size={14} className="rc-disc-chev" />
        <span className="rc-disc-summary">{summary}</span>
        {meta != null && <span className="rc-disc-meta">{meta}</span>}
      </button>
      {open && <div className="rc-disc-body" id={id}>{children}</div>}
    </div>
  );
}

/** Small uppercase label above a group. */
export function Label({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return <div className="rc-label"><span>{children}</span>{right}</div>;
}

/** The user's words with the parts each done check quotes highlighted. */
export function SourceText({ text, checks }: { text: string; checks: SourceItem[] }) {
  return (
    <div className="rc-source">
      {sourceParts(text, checks).map((p, i) =>
        p.ids.length ? <mark key={i} className="rc-mark" title={p.ids.join(", ")}>{p.text}</mark> : p.text)}
    </div>
  );
}

export function Verdict({ passed, label }: { passed?: boolean | null; label?: [string, string] }) {
  if (passed == null) return <Badge>Pending</Badge>;
  return <Badge tone={passed ? "ok" : "err"} dot>{passed ? label?.[0] ?? "Passed" : label?.[1] ?? "Failed"}</Badge>;
}

export function PassIcon({ passed }: { passed: boolean | null | undefined }) {
  const tone = passed == null ? "neutral" : passed ? "ok" : "err";
  return (
    <span className={`rc-pass ui-tone-${tone}`} role="img" aria-label={passed == null ? "pending" : passed ? "passed" : "failed"}>
      <Icon icon={passed == null ? Minus : passed ? CheckIcon : X} size={12} />
    </span>
  );
}

export function ChecksList({ checks, empty = "No checks recorded." }: { checks: Check[]; empty?: string }) {
  if (!checks.length) return <p className="rc-muted">{empty}</p>;
  return (
    <ul className="rc-checks">
      {checks.map((c, i) => (
        <li key={c.name + i}>
          <PassIcon passed={c.passed} />
          <code className="rc-check-name">{c.name}</code>
          <span className="rc-check-detail">{c.detail}</span>
        </li>
      ))}
    </ul>
  );
}

export function FindingsList({ items }: { items: Finding[] }) {
  if (!items.length) return <p className="rc-muted">No findings.</p>;
  return (
    <ul className="rc-findings">
      {items.map((f, i) => (
        <li key={i}>
          <Badge tone={f.severity === "high" ? "err" : f.severity === "low" ? "neutral" : "warn"}>{f.severity}</Badge>
          <div>
            <div>{f.what}</div>
            {f.evidence && <div className="rc-muted rc-small">Evidence · {f.evidence}</div>}
          </div>
        </li>
      ))}
    </ul>
  );
}

export function Items({ items, empty = "None" }: { items: unknown[] | null | undefined; empty?: string }) {
  if (!items?.length) return <span className="rc-muted">{empty}</span>;
  return (
    <ul className="rc-items">
      {items.map((x, i) => <li key={i}>{typeof x === "string" ? x : JSON.stringify(x)}</li>)}
    </ul>
  );
}

/** Charter: goal (with sources), deliverable, done checks with sources, constraints, out of scope, budget. */
export function CharterView({ charter: c, removed = [], showGoal = true }: { charter: Charter; removed?: SourceItem[]; showGoal?: boolean }) {
  const checks = c.done_checks ?? [];
  const deliverable = c.deliverable ?? (c as Charter & { transformation?: string }).transformation;
  return (
    <div className="rc-charter">
      {deliverable && (
        <div>
          <Label>Deliverable</Label>
          <p className="rc-p">{deliverable}</p>
        </div>
      )}
      {showGoal && (
        <Disclosure summary="Goal, with the parts each done check quotes" meta={`${c.goal.length.toLocaleString()} chars`}>
          <SourceText text={c.goal} checks={checks} />
          {c.clarifications?.map((t, i) => (
            <div key={i} className="rc-clar">
              <Label>Clarification {i + 1}</Label>
              <SourceText text={t} checks={checks} />
            </div>
          ))}
        </Disclosure>
      )}
      <Disclosure summary="Done checks" meta={checks.length} defaultOpen={checks.length <= 6}>
        <ol className="rc-dc">
          {checks.map((d, i) => (
            <li key={d.id ?? i}>
              <code className="rc-dc-id">{d.id ?? i + 1}</code>
              <div>
                <div>{d.test_idea ?? d.text}</div>
                {d.source && <div className="rc-quote">“{d.source}”</div>}
              </div>
            </li>
          ))}
        </ol>
      </Disclosure>
      <Disclosure summary="Constraints" meta={c.constraints?.length ?? 0}>
        <ul className="rc-items">
          {(c.constraints ?? []).map((x, i) => (
            <li key={i}>{typeof x === "string" ? x : x.text}{typeof x !== "string" && x.source && x.source !== x.text && <div className="rc-quote">“{x.source}”</div>}</li>
          ))}
        </ul>
      </Disclosure>
      <Disclosure summary="Out of scope" meta={c.out_of_scope?.length ?? 0}>
        <Items items={c.out_of_scope} />
      </Disclosure>
      {c.budget && (
        <KeyValue
          className="rc-kv"
          items={[
            ["Budget", <span className="ui-inline"><Money value={c.budget.usd} /><span className="rc-muted">·</span><span className="ui-mono">{c.budget.turns ?? "–"} turns</span><span className="rc-muted">·</span><Duration seconds={c.budget.time_s} /><span className="rc-muted">·</span><span className="ui-mono">{c.budget.max_rework} reworks</span></span>],
          ]}
        />
      )}
      {!!removed.length && <RemovedScope items={removed} />}
    </div>
  );
}

export function RemovedScope({ items }: { items: SourceItem[] }) {
  return (
    <Callout tone="warn" title={`Invented scope removed · ${items.length}`}>
      <ul className="rc-items">
        {items.map((d, i) => (
          <li key={i}>
            <s>{d.text}</s>
            <div className="rc-small">
              {d.reason ? `${d.reason}${d.source ? `: “${d.source}”` : ""}` : d.source ? `No matching source in the request: “${d.source}”` : "No matching source in the request"}
            </div>
          </li>
        ))}
      </ul>
    </Callout>
  );
}

/** Audit rounds: checks, review findings, verdict. */
export function AuditView({ unit: u }: { unit: Unit }) {
  const rounds = auditRounds(u);
  if (!rounds.length && !u.gap_planted) return <p className="rc-muted">No audit recorded yet.</p>;
  return (
    <div className="rc-stack-sm">
      {u.gap_planted && (
        <Callout tone="warn" title="Demo gap planted">{u.gap_planted.done_check} · {u.gap_planted.files.join(", ")}</Callout>
      )}
      {rounds.map((r, i) => (
        <Disclosure
          key={r.round}
          defaultOpen={i === rounds.length - 1}
          summary={<span className="ui-inline">Round {r.round} <Verdict passed={r.verdict?.passed} /></span>}
          meta={`${r.checks.filter((c) => c.passed).length}/${r.checks.length} checks · ${r.verdict?.review_skipped ? "review skipped" : r.review ? `${r.review.findings.length} findings` : "no review yet"}`}
        >
          <ChecksList checks={r.checks} />
          {r.reviewer && <p className="rc-small rc-muted">Review by {r.reviewer.engine} · {r.reviewer.model}</p>}
          {r.review && (
            <>
              {r.review.summary && <p className="rc-p">{r.review.summary}</p>}
              <FindingsList items={r.review.findings} />
            </>
          )}
          {r.verdict?.review_skipped && <p className="rc-small rc-muted">Review skipped · {r.verdict.review_skipped}</p>}
          {!!r.verdict?.reasons.length && (
            <div><Label>Verdict reasons</Label><Items items={r.verdict.reasons} /></div>
          )}
        </Disclosure>
      ))}
    </div>
  );
}

/** The upward report: worker's summary, checks, audit, open issues, evidence. */
export function ReportView({ report: r }: { report: NonNullable<Unit["report"]> }) {
  const evidence = Object.entries(r.evidence ?? {});
  return (
    <div className="rc-stack-sm">
      <p className="rc-p">{r.summary || <span className="rc-muted">No summary from the worker.</span>}</p>
      <ChecksList checks={r.checks ?? []} />
      {r.audit && (
        <div className="rc-row-meta">
          Audit <Verdict passed={r.audit.passed} /> <span className="rc-muted">· {r.audit.rework_rounds} rework rounds · {r.audit.findings?.length ?? 0} findings</span>
        </div>
      )}
      <Disclosure summary="Open issues" meta={r.open_issues?.length ?? 0} defaultOpen={(r.open_issues?.length ?? 0) > 0 && (r.open_issues?.length ?? 0) <= 4}>
        <Items items={r.open_issues} />
      </Disclosure>
      {!!r.open_questions?.length && (
        <Disclosure summary="Open questions" meta={r.open_questions.length}>
          <Items items={r.open_questions} />
        </Disclosure>
      )}
      {!!evidence.length && (
        <Disclosure summary="Evidence" meta={evidence.length}>
          <KeyValue className="rc-kv" items={evidence.map(([k, v]) => [k.replaceAll("_", " "), <Items items={Array.isArray(v) ? v : [v]} />])} />
        </Disclosure>
      )}
    </div>
  );
}

/** Questions & answers. While the unit waits, a form answers and resumes the same run. */
export function Questions({ unit: u, id, resume }: { unit: Unit; id: string; resume: () => void }) {
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const waiting = u.status === "needs_human";
  if (!waiting && !u.answers.length && !u.questions.length) return null;
  const title = waiting ? "Your answer is needed" : u.answers.length ? "Answered questions" : "Resuming…";
  return (
    <section className={"rc-card rc-questions" + (waiting ? " is-waiting" : "")} aria-label="Questions and answers">
      <header className="rc-card-head">
        <h3 className="rc-card-title">{title}</h3>
        {waiting && <Badge tone="warn" dot>Needs your answer</Badge>}
      </header>
      <ol className="rc-qa">
        {u.questions.map((q, i) => (
          <li key={i}>
            <div>{q.question}</div>
            <div className="rc-small rc-muted">
              {q.from === "worker" ? `Asked by the worker (S1) · round ${q.round ?? 0} · its work is kept and resumes after your answer` : `Source · ${q.source}`}
            </div>
          </li>
        ))}
      </ol>
      {u.answers.map((a, i) => (
        <div key={i} className="rc-answer">
          <Label>Your answer</Label>
          <SourceText text={a} checks={u.charter?.done_checks ?? []} />
        </div>
      ))}
      {waiting && (
        <form
          className="rc-answer-form"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!answer.trim() || busy) return;
            setBusy(true);
            setError("");
            try {
              await api.answer(id, answer.trim());
              resume();
            } catch (err) {
              setBusy(false);
              setError(String(err));
            }
          }}
        >
          <Textarea aria-label="Your answer" rows={3} placeholder="Clarify the requirements…" value={answer} onChange={(e) => setAnswer(e.target.value)} />
          {error && <Callout tone="err">{error}</Callout>}
          <div><Button variant="primary" type="submit" disabled={!answer.trim() || busy} loading={busy}>{busy ? "Resuming…" : "Answer and resume"}</Button></div>
        </form>
      )}
    </section>
  );
}

/** Plain card shell used across part C (Card with a title row and optional right side). */
export function RcCard({ title, right, children, className, id, label }: {
  title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; id?: string; label?: string;
}) {
  return (
    <section className={"rc-card" + (className ? ` ${className}` : "")} id={id} aria-label={label ?? (typeof title === "string" ? title : undefined)}>
      {(title != null || right != null) && (
        <header className="rc-card-head">
          {title != null && <h3 className="rc-card-title">{title}</h3>}
          {right != null && <div className="rc-card-right">{right}</div>}
        </header>
      )}
      {children}
    </section>
  );
}
