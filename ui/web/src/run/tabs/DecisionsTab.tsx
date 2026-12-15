// Run · Decisions (DESIGN.md §4.6, part C): one card per decision, oldest first, each with who
// decided, the numbers, the rule and the outcome. Filter chips in ?kind=. Restructuring chains
// (signal → diagnosis → proposed → checked → applied/refused → rolled back, keyed by plan_id)
// reuse src/lib/restructure.ts, restyled from v1 components/Restructuring.tsx.
import { useMemo, type ReactNode } from "react";
import { Scale } from "lucide-react";
import type { RunDetail, VsmEvent } from "../../api";
import { decisionStep, diffEntries, label as nice, type OrgDiff } from "../../lib/restructure";
import { decisionText, triggerText } from "../../lib/unfold";
import { useQuery, runHref } from "../../lib/router";
import { Badge, EmptyState, Id, KeyValue, Money, RelTime } from "../../ui";
import { buildDecisions, chainTone, decisionCounts, DECISION_FILTERS, type DecisionCard, type DecisionCat } from "../rc/decisions";
import { indexUnits, shortUnit, type UnitIndex } from "../rc/model";
import { Disclosure, Items, Label, PassIcon } from "../rc/parts";
import type { RunTabProps } from "../types";
import "../rc/rc.css";

type Ctx = { id: string; idx: UnitIndex; root: string | undefined; detail: RunDetail };

export function DecisionsTab({ id, detail, events }: RunTabProps) {
  const [query, setQuery] = useQuery();
  const cards = useMemo(() => buildDecisions(events), [events]);
  const idx = useMemo(() => indexUnits(detail.unit), [detail.unit]);
  const counts = decisionCounts(cards);
  const raw = query.get("kind");
  const filter = (DECISION_FILTERS.some((f) => f.id === raw) ? raw : "all") as DecisionCat | "all";
  const shown = filter === "all" ? cards : cards.filter((c) => c.cats.includes(filter));
  const ctx: Ctx = { id, idx, root: idx.root?.unit_id, detail };

  return (
    <div className="rc-dec">
      <div className="rc-chips" role="toolbar" aria-label="Filter decisions">
        {DECISION_FILTERS.map((f) => (
          <button key={f.id} type="button" className={"rc-chip" + (filter === f.id ? " is-active" : "")} aria-pressed={filter === f.id}
            disabled={f.id !== "all" && !counts[f.id]} onClick={() => setQuery({ kind: f.id === "all" ? null : f.id })}>
            {f.label}<span className="rc-chip-count ui-mono">{counts[f.id] ?? 0}</span>
          </button>
        ))}
      </div>
      {!cards.length ? (
        <EmptyState icon={Scale} title="No decisions recorded yet." description="Work-mode choices, S2, S4/S5 and restructures appear here as they happen." />
      ) : !shown.length ? (
        <EmptyState compact icon={Scale} title="No decisions of this kind." />
      ) : (
        <ol className="rc-dec-list">
          {shown.map((c) => <li key={c.key}><DecisionView card={c} ctx={ctx} /></li>)}
        </ol>
      )}
    </div>
  );
}

function Shell({ kind, title, unit, by, outcome, time, children, ctx, testid }: {
  kind: string; title: ReactNode; unit: string | null; by?: ReactNode; outcome?: ReactNode; time?: string; children?: ReactNode; ctx: Ctx; testid?: string;
}) {
  return (
    <article className="rc-dcard" data-testid={testid}>
      <header className="rc-dcard-head">
        <div className="rc-dcard-title">
          <span className="rc-dcard-kind">{kind}</span>
          <span className="rc-dcard-name">{title}</span>
          {unit && <a className="rc-unit-link ui-mono" href={runHref(ctx.id, "organisation", { unit })}>{shortUnit(unit, ctx.root)}</a>}
        </div>
        <div className="rc-dcard-right">
          {by && <span className="rc-by">decided by {by}</span>}
          {outcome}
          {time && <span className="rc-faint rc-small"><RelTime value={time} /></span>}
        </div>
      </header>
      {children && <div className="rc-dcard-body">{children}</div>}
    </article>
  );
}

const who = (by: unknown, ctx: Ctx) =>
  by === "human" ? <b>you</b> : typeof by === "string" && by ? <span className="ui-mono">{shortUnit(by, ctx.root)}</span> : <b>code</b>;
const yes = (ok: boolean | null | undefined, words: [string, string] = ["Accepted", "Refused"]) =>
  <Badge tone={ok == null ? "warn" : ok ? "ok" : "err"} dot>{ok == null ? "Pending" : ok ? words[0] : words[1]}</Badge>;
const signed = (n: number | null | undefined) => (n == null ? "—" : (n >= 0 ? "+" : "−") + Math.abs(n).toFixed(2));

function DecisionView({ card: c, ctx }: { card: DecisionCard; ctx: Ctx }) {
  switch (c.kind) {
    case "mode": return <ModeCard card={c} ctx={ctx} />;
    case "child": {
      const d = c.event.data;
      return (
        <Shell kind="Unfold" title="Child failed" unit={c.unit} by={who(c.event.unit_id, ctx)} ctx={ctx} time={c.time}
          outcome={<Badge tone={d.action === "retry" ? "warn" : "err"} dot>{d.action === "retry" ? "Retry" : d.action === "absorb" ? "Absorbed" : "Failed"}</Badge>}>
          <p className="rc-p">{decisionText(d)}</p>
          {d.reason && <p className="rc-small rc-muted">Rule · {d.reason}</p>}
        </Shell>
      );
    }
    case "renegotiation": {
      const d = c.event.data;
      return (
        <Shell kind="Unfold" title={`Renegotiation · ${nice(d.action)}`} unit={c.unit} by={who(d.source === "parent" ? c.event.unit_id : d.unit_id, ctx)} ctx={ctx} time={c.time}
          outcome={d.usd != null ? <Money value={d.usd} /> : undefined}>
          <p className="rc-p">{[d.reason, triggerText(d)].filter(Boolean).join(" · ")}</p>
          {d.trigger && typeof d.trigger === "object" && (
            <p className="rc-small rc-muted ui-mono">progress {(100 * d.trigger.progress).toFixed(0)}% · spent {(100 * d.trigger.spend).toFixed(0)}% of carve · drift {(100 * d.trigger.drift).toFixed(0)}%</p>
          )}
        </Shell>
      );
    }
    case "interface": {
      const p = c.proposed?.data, d = c.decided?.data;
      const prop = p?.proposal ?? {};
      return (
        <Shell kind="S2" title={<>Interface <span className="ui-mono">{p?.interface ?? d?.interface}</span></>} unit={c.unit}
          by={who(c.decided?.unit_id, ctx)} ctx={ctx} time={c.time} outcome={yes(d ? !!d.accept : null)}>
          {prop.change && <code className="rc-code-inline">{prop.change}</code>}
          {prop.why && <p className="rc-small rc-muted">Why · {prop.why}</p>}
          {d?.reason && <p className="rc-small">Decision · {d.reason}</p>}
          <div className="rc-row-meta rc-small rc-muted">
            {d?.interfaces_version != null && <span>registry → v{d.interfaces_version}</span>}
            {!!d?.requeued?.length && <span>requeued {d.requeued.join(", ")}</span>}
            {d?.interface_now?.signature && <span className="ui-mono">{d.interface_now.signature}</span>}
          </div>
        </Shell>
      );
    }
    case "s4": {
      const p = c.proposal!.data, r = c.ruling?.data, t = c.trigger?.data;
      return (
        <Shell kind="S4 → S5" title={`Proposal · ${nice(p.action)}`} unit={c.unit} by={r ? who(r.by, ctx) : undefined} ctx={ctx} time={c.time}
          outcome={r ? yes(r.decision === "accept", ["Accepted", r.decision === "human" ? "Asked you" : "Refused"]) : yes(null)}>
          {t && <p className="rc-small rc-muted">Triggered by {nice(t.trigger)}{t.events?.length ? ` (${t.events.length} events)` : ""}</p>}
          <p className="rc-p">{p.why}</p>
          {r && <p className="rc-small">S5 rule <span className="ui-mono">{r.rule}</span> · {r.detail}</p>}
          {p.details && Object.values(p.details).some((v) => v != null && v !== "" && !(Array.isArray(v) && !v.length)) && (
            <Disclosure summary="Proposal details">
              <KeyValue className="rc-kv" items={Object.entries(p.details).filter(([, v]) => v != null && v !== "" && !(Array.isArray(v) && !v.length))
                .map(([k, v]) => [nice(k), Array.isArray(v) ? v.join(", ") : String(v)])} />
            </Disclosure>
          )}
        </Shell>
      );
    }
    case "s5": {
      const d = c.event.data;
      return (
        <Shell kind="S5" title={`Ruling · ${nice(d.subject)}`} unit={c.unit} by={who(d.by, ctx)} ctx={ctx} time={c.time}
          outcome={yes(d.decision === "accept", ["Accepted", d.decision === "human" ? "Asked you" : "Refused"])}>
          <p className="rc-small">Rule <span className="ui-mono">{d.rule}</span> · {d.detail}</p>
        </Shell>
      );
    }
    case "human": return <HumanCard card={c} ctx={ctx} />;
    case "restructure": return <RestructureCard card={c} ctx={ctx} />;
  }
}

function ModeCard({ card: c, ctx }: { card: Extract<DecisionCard, { kind: "mode" }>; ctx: Ctx }) {
  const wm = c.chosen?.data ?? {};
  const uf = c.unfold?.data;
  const plan = c.plan?.data;
  const unit = c.unit ? ctx.idx.byId.get(c.unit) : undefined;
  const candidates = (uf?.candidates ?? []) as {
    kind?: string; name: string; passed: boolean; chosen: boolean; net: number; terms: Record<string, number>;
    children: { cid: string; title: string; activities: string[]; owns?: string[]; done_checks?: string[]; budget_usd?: number }[];
    rules: { rule: string; passed: boolean; hard?: boolean; detail: string }[];
  }[];
  const inputs = Object.entries((wm.inputs ?? {}) as Record<string, unknown>);
  const mode = wm.mode ?? uf?.chosen ?? (plan ? "delegate" : "—");
  const org = unit?.org;
  return (
    <Shell kind="Work mode" title={<b className="ui-mono">{mode}</b>} unit={c.unit} by={<b>code</b>} ctx={ctx} time={c.time}
      outcome={wm.requested && wm.requested !== "auto" && wm.requested !== mode ? <Badge tone="warn">asked for {wm.requested}</Badge> : <Badge>requested {wm.requested ?? "auto"}</Badge>}
      testid="decision-mode">
      {wm.reason && <p className="rc-p">{wm.reason}</p>}
      {inputs.length > 0 && (
        <Disclosure summary="Inputs" meta={inputs.length}>
          <KeyValue className="rc-kv" items={inputs.map(([k, v]) => ({ label: nice(k), value: Array.isArray(v) ? v.join(", ") || "–" : typeof v === "object" ? JSON.stringify(v) : String(v), mono: true }))} />
        </Disclosure>
      )}
      {plan && (
        <div className="rc-row-meta rc-small">
          <Badge tone="ok" dot>Plan accepted</Badge>
          <span className="rc-muted">{c.plan!.summary}</span>
        </div>
      )}
      {candidates.length > 0 && (
        <div className="rc-cands" data-testid="unfold-candidates">
          <Label right={<span className="rc-muted rc-small">net = sum of terms; hard rules must pass</span>}>Candidates</Label>
          {candidates.map((k, i) => {
            const hardFail = k.rules.filter((r) => r.hard && !r.passed);
            const passed = k.rules.filter((r) => r.passed).length;
            return (
              <div key={i} className={"rc-cand" + (k.chosen ? " is-chosen" : "")} data-testid="candidate">
                <div className="rc-cand-head">
                  <PassIcon passed={k.passed} />
                  <b>{k.name}</b>
                  {k.chosen && <Badge tone="ok">chosen</Badge>}
                  {!!hardFail.length && <Badge tone="err">hard rule failed</Badge>}
                  <span className="rc-spacer" />
                  <span className="ui-mono rc-net" data-sign={k.net >= 0 ? "pos" : "neg"}>net {signed(k.net)}</span>
                </div>
                <div className="rc-terms">
                  {Object.entries(k.terms).map(([t, v]) => <span key={t} className="rc-term"><span className="rc-muted">{nice(t)}</span> <span className="ui-mono">{signed(v)}</span></span>)}
                </div>
                <Disclosure summary="Rules" meta={`${passed}/${k.rules.length} passed`} defaultOpen={!!hardFail.length}>
                  <ul className="rc-rules">
                    {k.rules.map((r, j) => (
                      <li key={j}>
                        <PassIcon passed={r.passed} />
                        <span>{r.rule}</span>
                        {r.hard && <Badge tone={r.passed ? "neutral" : "err"}>hard</Badge>}
                        <span className="rc-muted rc-small">{r.detail}</span>
                      </li>
                    ))}
                  </ul>
                </Disclosure>
                {!!k.children.length && (
                  <Disclosure summary="Children" meta={k.children.length}>
                    <ul className="rc-items">
                      {k.children.map((ch) => (
                        <li key={ch.cid}>
                          <b className="ui-mono">{ch.cid}</b> {ch.title}
                          <div className="rc-small rc-muted">
                            activities {ch.activities.join(", ") || "–"}{ch.done_checks?.length ? ` · ${ch.done_checks.length} done checks` : ""}{ch.budget_usd != null ? ` · $${ch.budget_usd}` : ""}
                          </div>
                        </li>
                      ))}
                    </ul>
                  </Disclosure>
                )}
              </div>
            );
          })}
          {org?.activities && (
            <Disclosure summary="Activities and drivers" meta={org.activities.length}>
              <table className="rc-table" aria-label="Activities">
                <thead><tr><th>Activity</th><th>Outputs</th><th>Checks</th><th>Depends</th><th>Drivers</th></tr></thead>
                <tbody>
                  {org.activities.map((a) => {
                    const d = org.drivers?.drivers.find((x) => x.id === a.id);
                    return (
                      <tr key={a.id}>
                        <td><b className="ui-mono">{a.id}</b> {a.name}<div className="rc-small rc-muted">uncertainty {a.uncertainty}</div></td>
                        <td className="ui-mono rc-small">{a.outputs.join(", ")}</td>
                        <td className="ui-mono rc-small">{a.done_checks.length}</td>
                        <td className="ui-mono rc-small">{a.depends_on.join(", ") || "–"}</td>
                        <td className="rc-small">{d ? Object.entries(d.labels).map(([k, v]) => `${nice(k)} ${v}`).join(" · ") : "–"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {org.drivers && <p className="rc-small rc-muted">Coupling · {org.drivers.coupling.total} links{org.drivers.coupling.links.length ? `: ${org.drivers.coupling.links.slice(0, 8).map((l) => `${l.a}–${l.b} ${nice(l.kind)}`).join(", ")}` : ""}</p>}
            </Disclosure>
          )}
        </div>
      )}
    </Shell>
  );
}

const STEP_LABEL: Record<string, string> = {
  health_signal: "Signal", diagnosis: "Diagnosis", restructure_proposed: "Proposed", restructure_checked: "Checked",
  restructure_applied: "Applied", restructure_rolled_back: "Rolled back", needs_human: "Asked you", human_answer: "Your answer",
};

function stepTone(e: VsmEvent): "ok" | "warn" | "err" | "neutral" {
  const d = e.data ?? {};
  if (e.type === "restructure_checked") return d.decision === "human" ? "warn" : d.ok === false || d.passed === false || d.decision === "refuse" ? "err" : "ok";
  if (e.type === "restructure_applied") return "ok";
  if (e.type === "restructure_rolled_back") return "warn";
  if (e.type === "health_signal") return "warn";
  return "neutral";
}

function RestructureCard({ card: c, ctx }: { card: Extract<DecisionCard, { kind: "restructure" }>; ctx: Ctx }) {
  const steps = [...c.chain.steps, ...c.questions].sort((a, b) => a.seq - b.seq);
  const proposed = steps.find((s) => s.type === "restructure_proposed" || s.type === "diagnosis");
  const op = nice(proposed?.data.op ?? proposed?.data.plan?.op ?? proposed?.data.operation?.op ?? (proposed?.data.kind === "non_structural" ? "local fix" : "restructure"));
  const checked = steps.filter((s) => s.type === "restructure_checked");
  const by = checked.find((s) => s.data.by)?.data.by ?? proposed?.data.by;
  const tone = chainTone(c.chain.outcome);
  return (
    <Shell kind="Restructure" title={op} unit={c.unit} by={by ? who(by, ctx) : undefined} ctx={ctx} time={c.time} testid="restructure-chain"
      outcome={<>{c.planId && <span className="rc-small rc-muted">plan <Id value={c.planId} /></span>}<Badge tone={tone} dot>{c.chain.outcome}</Badge></>}>
      <ol className="rc-chain">
        {steps.map((s) => {
          const d = s.data ?? {};
          const stage = s.type === "restructure_checked" ? d.stage ?? d.rule : null;
          return (
            <li key={s.seq} data-tone={stepTone(s)}>
              <span className="rc-chain-dot" aria-hidden />
              <div className="rc-chain-main">
                <div className="rc-row-meta">
                  <b>{STEP_LABEL[s.type] ?? nice(s.type)}</b>
                  {stage && <span className="rc-muted ui-mono rc-small">{stage}</span>}
                  {s.type === "restructure_applied" && d.version != null && <Badge>v{d.version}</Badge>}
                  {s.type === "restructure_rolled_back" && d.previous != null && <span className="ui-mono rc-small">score {d.previous} → {d.score}</span>}
                  <span className="rc-spacer" />
                  <span className="rc-faint rc-small ui-mono">#{s.seq}</span>
                </div>
                <div className="rc-small rc-muted">{stepText(s, ctx)}</div>
              </div>
            </li>
          );
        })}
      </ol>
      {(c.applied || c.rollback) && (
        <div className="rc-diffs">
          {c.applied && <VersionDiff event={c.applied} ctx={ctx} />}
          {c.rollback && <VersionDiff event={c.rollback} ctx={ctx} />}
        </div>
      )}
    </Shell>
  );
}

function stepText(e: VsmEvent, ctx: Ctx): string {
  const d = e.data ?? {};
  if (e.type === "needs_human") return ((d.questions ?? []) as { question: string }[]).map((q) => q.question).join(" · ");
  if (e.type === "human_answer") return String(d.answer ?? "");
  if (e.type === "diagnosis") {
    const fix = d.fix ? `${nice(d.fix.kind)}${d.fix.note ? `: ${d.fix.note}` : ""}` : null;
    const opText = d.operation ? `${nice(d.operation.op)} ${d.operation.args ? Object.values(d.operation.args).join(" → ") : ""}` : null;
    return [nice(d.kind), d.reason, fix, opText, d.applied === false && "fix not applied", d.withheld].filter(Boolean).join(" · ");
  }
  const text = decisionStep(e) ?? e.summary;
  return ctx.root ? text.replaceAll(ctx.root + ".", "").replace(new RegExp(`\\b${ctx.root}\\b`, "g"), "root") : text;
}

function VersionDiff({ event: e, ctx }: { event: VsmEvent; ctx: Ctx }) {
  const d = e.data;
  const rows = diffEntries(d.diff as OrgDiff);
  return (
    <div className="rc-vdiff" data-testid="version-diff">
      <div className="rc-row-meta rc-small">
        <b>Org graph v{d.parent_version ?? "?"} → v{d.version}</b>
        <span className="rc-muted">{nice(d.op)}{d.approved_by ? ` · approved by ${shortUnit(d.approved_by, ctx.root)}` : ""}</span>
      </div>
      {rows.length ? (
        <ul className="rc-diff">
          {rows.map((r, i) => r.kind === "field" ? (
            <li key={i}><span className="ui-mono">{shortUnit(r.unit, ctx.root)}</span> · {r.field}: <del className="rc-del ui-mono">{r.before}</del> → <ins className="rc-ins ui-mono">{r.after}</ins></li>
          ) : (
            <li key={i} data-tone={r.tone}><span className={r.tone === "add" ? "rc-ins" : "rc-del"}>{r.tone === "add" ? "+" : "−"} {r.kind}</span> <span className="ui-mono">{r.text}</span></li>
          ))}
        </ul>
      ) : <p className="rc-small rc-muted">No unit or channel changes.</p>}
      {d.reason && <p className="rc-small rc-muted">{d.reason}</p>}
    </div>
  );
}

function HumanCard({ card: c, ctx }: { card: Extract<DecisionCard, { kind: "human" }>; ctx: Ctx }) {
  const qs = ((c.ask?.data.questions ?? c.answer?.data.questions ?? []) as { question: string; source?: string; plan?: { op?: string; unit?: string } }[]);
  const answer = c.answer?.data.answer as string | undefined;
  return (
    <Shell kind="Human" title={c.restructure ? "Restructure question" : `${qs.length || ""} ${qs.length === 1 ? "question" : "questions"}`.trim()} unit={c.unit}
      by={answer ? <b>you</b> : undefined} ctx={ctx} time={c.time}
      outcome={answer ? <Badge tone="ok" dot>Answered</Badge> : <Badge tone="warn" dot>Waiting for you</Badge>}>
      <ol className="rc-qa">
        {qs.map((q, i) => (
          <li key={i}>
            <div>{q.question}</div>
            {q.plan ? <div className="rc-small rc-muted">About {nice(q.plan.op)} on {shortUnit(q.plan.unit, ctx.root)}</div>
              : q.source ? <div className="rc-small rc-muted">Source · {q.source}</div> : null}
          </li>
        ))}
      </ol>
      {answer && (<><Label>Your answer</Label><p className="rc-p">{answer}</p></>)}
      {!answer && <Items items={[]} empty="Answer it from the live bar above the tabs." />}
    </Shell>
  );
}
