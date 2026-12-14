import { useState } from "react";
import { Delegation } from "./Delegation";
import { Unfold } from "./Unfold";
import { Regulation } from "./Regulation";
import { api, type Charter, type Check, type Finding, type SourceItem, type Unit, type VsmEvent } from "../api";
import { fmtCost, fmtDur, StatusBadge } from "./common";
import { Timeline } from "./Timeline";

function Source({ text, checks }: { text: string; checks: SourceItem[] }) {
  // Split at every boundary so overlapping quotes retain all check IDs.
  const spans = checks.flatMap(({ source, id }) => {
    if (!source) return [];
    const matches = [];
    for (let i = text.indexOf(source); i >= 0; i = text.indexOf(source, i + source.length))
      matches.push({ start: i, end: i + source.length, id });
    return matches;
  });
  const points = [...new Set([0, text.length, ...spans.flatMap((s) => [s.start, s.end])])].sort(
    (a, b) => a - b,
  );
  return (
    <div className="source-copy">
      {points.slice(0, -1).map((p, i) => {
        const ids = spans.filter((s) => s.start <= p && s.end > p).map((s) => s.id);
        const part = text.slice(p, points[i + 1]);
        return ids.length ? (
          <mark key={p} title={ids.join(", ")}>
            {part}
          </mark>
        ) : (
          part
        );
      })}
    </div>
  );
}

function Items({ items }: { items: unknown[] }) {
  return items?.length ? (
    <ul>
      {items.map((item, i) => (
        <li key={i}>{typeof item === "string" ? item : JSON.stringify(item)}</li>
      ))}
    </ul>
  ) : (
    <span className="muted"> None</span>
  );
}

export function CharterCard({ charter: c, removed = [] }: { charter: Charter; removed?: SourceItem[] }) {
  const checks = c.done_checks ?? [];
  return (
    <article className="unit-card">
      <h2>
        <small>S5</small> Charter
      </h2>
      <p>{c.deliverable}</p>
      <details>
        <summary>Goal and sources</summary>
        <Source text={c.goal} checks={checks} />
        {c.clarifications?.map((t, i) => (
          <div key={i}>
            <b>Clarification</b>
            <Source text={t} checks={checks} />
          </div>
        ))}
      </details>
      <details>
        <summary>Done checks · {checks.length}</summary>
        {checks.map((d) => (
          <p key={d.id}>
            <b>{d.id}</b> {d.test_idea ?? d.text}
            <br />
            <span className="muted">“{d.source}”</span>
          </p>
        ))}
      </details>
      <details>
        <summary>Scope, decision rights and budget</summary>
        <b>Constraints</b>
        <Items items={c.constraints.map((x) => x.text ?? x)} />
        <b>Out of scope</b>
        <Items items={c.out_of_scope} />
        {Object.entries(c.decision_rights).map(([k, v]) => (
          <div key={k}>
            <b>{k.replaceAll("_", " ")}</b>
            <Items items={v} />
          </div>
        ))}
        <b>Budget</b> {fmtCost(c.budget.usd)} · {c.budget.turns} turns · {fmtDur(c.budget.time_s)} ·{" "}
        {c.budget.max_rework} reworks
      </details>
      {!!removed.length && (
        <details>
          <summary className="warn">Removed from the charter · {removed.length}</summary>
          {removed.map((d, i) => (
            <p key={i}>
              <s>{d.text}</s>
              <br />
              <span className="muted">
                {d.reason ?? (d.source ? `No matching source in the request: “${d.source}”` : "No matching source in the request")}
              </span>
            </p>
          ))}
        </details>
      )}
    </article>
  );
}

export function Questions({ unit: u, id, resume }: { unit: Unit; id: string; resume: () => void }) {
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const waiting = u.status === "needs_human";
  if (!waiting && !u.answers.length && !u.questions.length) return null;
  return (
    <article className={"unit-card " + (waiting ? "attention" : "")}>
      <h2>{waiting ? "Your answer is needed" : u.answers.length ? "Answered questions" : "Resuming…"}</h2>
      {u.questions.map((q, i) => (
        <p key={i}>
          {q.question}
          <br />
          <span className="muted">
            {q.from === "worker" ? `Asked by the worker (S1) · round ${q.round ?? 0} · its work is kept and resumes after your answer` : `Source · ${q.source}`}
          </span>
        </p>
      ))}
      {u.answers.map((a, i) => (
        <div key={i}>
          <b>Your answer</b>
          <Source text={a} checks={u.charter?.done_checks ?? []} />
        </div>
      ))}
      {waiting && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (!answer.trim() || busy) return;
            setBusy(true);
            setError("");
            try {
              await api.answer(id, answer.trim());
              resume();
            } catch (e) {
              setBusy(false);
              setError(String(e));
            }
          }}
        >
          <textarea
            aria-label="Your answer"
            rows={3}
            placeholder="Clarify the requirements…"
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
          />
          {error && (
            <p role="alert" className="fail">
              {error}
            </p>
          )}
          <button className="primary" disabled={!answer.trim() || busy}>
            {busy ? "Resuming…" : "Answer and resume"}
          </button>
        </form>
      )}
    </article>
  );
}

function Budget({ unit: u }: { unit: Unit }) {
  const spend = u.report?.spend ?? u;
  const b = u.budget,
    elapsed = (u.status === "running" ? undefined : u.report?.spend.elapsed_s) ?? u.ledger.at(-1)?.elapsed_s;
  const pct = (n: number) => Math.min(100, (100 * n) / (b.budget_usd || 1)) + "%";
  return (
    <article className="unit-card">
      <h2>
        <small>S3</small> Budget <span className="muted">Cost estimate</span>
      </h2>
      <div className="budget-values">
        <span>
          <b>{fmtCost(spend.spent_usd)}</b> / {fmtCost(b.budget_usd)}
        </span>
        <span>
          <b>{spend.spent_turns}</b> / {b.budget_turns} turns
        </span>
        <span>
          <b>{fmtDur(elapsed)}</b> / {fmtDur(b.budget_s)}
        </span>
      </div>
      <div className="ledger">
        <div style={{ width: pct(spend.spent_usd) }} />
        {u.ledger.map((l, i) => (
          <i
            key={l.call_id}
            style={{ left: pct(l.spent_usd) }}
            title={`${i + 1}. ${l.purpose} · ${fmtCost(l.spent_usd)} cumulative`}
          />
        ))}
      </div>
      {!!u.report?.spend.unknown_cost_calls && (
        <p className="warn">Cost unavailable for {u.report.spend.unknown_cost_calls} calls.</p>
      )}
    </article>
  );
}

function Verdict({ passed }: { passed?: boolean | null }) {
  return passed == null ? (
    <span className="muted">Pending</span>
  ) : (
    <b className={passed ? "pass" : "fail"}>{passed ? "PASS" : "FAIL"}</b>
  );
}
export function Checks({ checks }: { checks: Check[] }) {
  return (
    <div>
      {checks.map((c, i) => (
        <div className="check" key={c.name + i}>
          <Verdict passed={c.passed} />
          <code>{c.name}</code>
          <span>{c.detail}</span>
        </div>
      ))}
    </div>
  );
}
export function Findings({ items }: { items: Finding[] }) {
  return (
    <>
      {items.map((f, i) => (
        <p key={i}>
          <b className={f.severity === "high" ? "fail" : "warn"}>{f.severity} · </b>
          {f.what}
          <br />
          <span className="muted">Evidence · {f.evidence}</span>
        </p>
      ))}
    </>
  );
}

function Audit({ unit: u }: { unit: Unit }) {
  const rounds = [...new Set([...u.checks, ...u.findings, ...u.verdicts].map((c) => c.round))];
  return (
    <article className="unit-card">
      <h2>
        <small>S3*</small> Audit
      </h2>
      {u.gap_planted && (
        <p className="warn">
          Demo gap planted · {u.gap_planted.done_check} · {u.gap_planted.files.join(", ")}
        </p>
      )}
      {!rounds.length && <p className="muted">No checks recorded yet.</p>}
      {rounds.map((n) => {
        const checks = u.checks.filter((c) => c.round === n),
          review = u.findings.find((f) => f.round === n);
        const verdict = u.verdicts.find((v) => v.round === n);
        const reviewer = u.calls.find((c) => c.round === n && c.purpose === "review");
        return (
          <details key={n}>
            <summary>
              Round {n}　<Verdict passed={verdict?.passed} />　
              <span className="muted">
                {checks.filter((c) => c.passed).length}/{checks.length} checks ·{" "}
                {verdict?.review_skipped
                  ? "Review skipped"
                  : review
                    ? review.findings.length + " findings"
                    : "Awaiting review"}
              </span>
            </summary>
            <Checks checks={checks} />
            {reviewer && (
              <p>
                <b>Review</b> · {reviewer.engine} {reviewer.model}
              </p>
            )}
            {review && (
              <>
                <p>{review.summary}</p>
                <Findings items={review.findings} />
              </>
            )}
            {verdict?.review_skipped && <p>{verdict.review_skipped}</p>}
            {verdict && (
              <>
                <b>Verdict </b>
                <Verdict passed={verdict.passed} />
                {!!verdict.reasons.length && <Items items={verdict.reasons} />}
              </>
            )}
          </details>
        );
      })}
    </article>
  );
}

export function UnitView({
  unit: u,
  events,
  id,
  resume,
}: {
  unit: Unit;
  events: VsmEvent[];
  id: string;
  resume: () => void;
}) {
  const [active, setActive] = useState<string>();
  const r = u.status === "running" ? null : u.report;
  return (
    <div className="unit-view">
      <Questions unit={u} id={id} resume={resume} />
      {u.guard_blocks.map((g) => (
        <div key={g.seq} className="unit-card danger" role="alert">
          S3 blocked · {g.kind} · {g.reason}
        </div>
      ))}
      {u.mismatches.map((m, i) => (
        <div key={i} className="unit-card danger" role="alert">
          {m.kind === "acceptance" ? "Hidden acceptance mismatch" : "Report mismatch"} · The worker said{" "}
          {String(m.claimed)}, the checks say {String(m.actual)}. The checks win.
        </div>
      ))}
      <Budget unit={u} />
      {u.work_mode && (
        <div className="unit-card" data-testid="work-mode">
          S3 work mode · <strong>{u.work_mode.mode}</strong>
          {u.work_mode.requested !== "auto" ? ` (asked for ${u.work_mode.requested})` : ""} ·{" "}
          <span className="muted">{u.work_mode.reason}</span>
        </div>
      )}
      <Regulation key={id} unit={u} events={events} />
      {u.work_mode?.mode === "delegate" && <Delegation unit={u} time={events.at(-1)?.time} />}
      {u.work_mode?.mode === "unfold" && u.org && (
        <Unfold unit={u} org={u.org} events={events} inspect={(child) => (
          <>
            {child.charter && <CharterCard charter={child.charter} removed={child.invented_scope} />}
            <article className="unit-card">
              <h2>Child audit</h2>
              <Checks checks={child.checks} />
              {child.verdicts.map((v, i) => <p key={i}>
                Round {v.round} · <Verdict passed={v.passed} /> {v.reasons.join(" · ")} {v.review_skipped}
              </p>)}
            </article>
            <article className="unit-card">
              <h2>Child report · {child.status}</h2>
              {child.report ? <>{child.report.summary}{!!child.report.open_issues?.length && <Items items={child.report.open_issues} />}</> : "Report pending"}
            </article>
          </>
        )} />
      )}
      {u.charter ? (
        <CharterCard charter={u.charter} removed={u.invented_scope} />
      ) : (
        <article className="unit-card">
          <h2>Charter pending</h2>
          <p>{u.goal}</p>
        </article>
      )}
      <article className="unit-card">
        <h2>
          Calls <span className="muted">{u.calls.length}</span>
        </h2>
        {u.calls.map((c) => (
          <div key={c.call_id}>
            <button
              className="call-row"
              aria-expanded={active === c.call_id}
              onClick={() => setActive(active === c.call_id ? undefined : c.call_id)}
            >
              <small>{c.vsm}</small>
              <b>
                {c.purpose === "work" && c.round > 0 ? "rework" : c.purpose} · R{c.round}
              </b>
              <span>
                {c.engine} · {c.model}
              </span>
              <StatusBadge status={c.status} />
              <span>{fmtCost(c.cost_usd)}</span>
              <span>{c.turns ?? "–"} turns</span>
              <span>{fmtDur(c.duration_s)}</span>
            </button>
            {active === c.call_id && (
              <div className="call-detail">
                <a
                  href={`/api/runs/${id}/raw?call_id=${encodeURIComponent(c.call_id)}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open call raw log ↗
                </a>
                <Timeline events={events.filter((e) => e.call_id === active)} />
              </div>
            )}
          </div>
        ))}
      </article>
      <Audit unit={u} />
      {r && (
        <article className="unit-card">
          <h2>
            <small>S5</small> Upward report <StatusBadge status={r.status} />
          </h2>
          <p className="muted">Worker’s own words</p>
          <p>{r.summary || "No worker summary."}</p>
          <Checks checks={r.checks} />
          <p>
            Audit <Verdict passed={r.audit.passed} /> · {r.audit.rework_rounds} reworks ·{" "}
            {r.audit.findings.length} findings
          </p>
          <p>
            Spend (est.) · {fmtCost(r.spend.spent_usd)} · {r.spend.spent_turns} turns ·{" "}
            {fmtDur(r.spend.elapsed_s)}
          </p>
          <div>
            Open issues <Items items={r.open_issues} />
          </div>
          <div>
            Open questions <Items items={r.open_questions} />
          </div>
          <details>
            <summary>Evidence</summary>
            {Object.entries(r.evidence).map(([k, v]) => (
              <div key={k}>
                <b>{k.replaceAll("_", " ")}</b>
                <Items items={Array.isArray(v) ? v : [v]} />
              </div>
            ))}
          </details>
        </article>
      )}
    </div>
  );
}
