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
import { choicePast, choicePhrase, toolOf, TOOL_TAG, type ChoiceTool } from "../../lib/choice";
import { stagOf, type STag as Tag } from "../../lib/stag";
import { Badge, EmptyState, Id, KeyValue, Money, RelTime, STag } from "../../ui";
import {
  buildDecisions, chainTone, choiceCount, choiceOutcome, decisionCounts, DECISION_FILTERS,
  type ChoiceAttempt, type DecisionCard, type DecisionCat,
} from "../rc/decisions";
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
            {f.label}<span className="rc-chip-count">{counts[f.id] ?? 0}</span>
          </button>
        ))}
      </div>
      {!cards.length ? (
        <EmptyState icon={Scale} title="No decisions recorded yet." description="Each unit's choices, agreements, rulings and changes of structure appear here as they happen." />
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

function Shell({ kind, tag, title, unit, by, outcome, time, children, ctx, testid }: {
  kind: string; tag: Tag; title: ReactNode; unit: string | null; by?: ReactNode; outcome?: ReactNode; time?: string; children?: ReactNode; ctx: Ctx; testid?: string;
}) {
  return (
    <article className="rc-dcard" data-testid={testid} data-stag={tag}>
      <header className="rc-dcard-head">
        <div className="rc-dcard-title">
          <span className="rc-dcard-name">{title}</span>
        </div>
        <div className="rc-dcard-right">{outcome}</div>
      </header>
      <div className="rc-dcard-meta">
        <STag tag={tag} />
        <span className="rc-dcard-kind">{kind}</span>
        {unit && <a className="rc-unit-link ui-mono" href={runHref(ctx.id, "organisation", { unit })}>{shortUnit(unit, ctx.root)}</a>}
        {by && <span className="rc-by">decided by {by}</span>}
        {time && <span className="rc-faint"><RelTime value={time} /></span>}
      </div>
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
    case "choice": return <ChoiceCard card={c} ctx={ctx} />;
    case "child": {
      const d = c.event.data;
      return (
        <Shell kind="Child unit" tag={stagOf(c.event)} title="A child unit failed" unit={c.unit} by={who(c.event.unit_id, ctx)} ctx={ctx} time={c.time}
          outcome={<Badge tone={d.action === "retry" ? "warn" : "err"} dot>{d.action === "retry" ? "Retry" : d.action === "absorb" ? "Absorbed" : "Failed"}</Badge>}>
          <p className="rc-p">{decisionText(d)}</p>
          {d.reason && <p className="rc-small rc-muted">Rule · {d.reason}</p>}
        </Shell>
      );
    }
    case "renegotiation": {
      const d = c.event.data;
      return (
        <Shell kind="Child unit" tag={stagOf(c.event)} title={`Renegotiation · ${nice(d.action)}`} unit={c.unit} by={who(d.source === "parent" ? c.event.unit_id : d.unit_id, ctx)} ctx={ctx} time={c.time}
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
        <Shell kind="Interface" tag="S2" title={<>Interface <span className="ui-mono">{p?.interface ?? d?.interface}</span></>} unit={c.unit}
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
        <Shell kind="Proposal → ruling" tag="S4" title={`Proposal · ${nice(p.action)}`} unit={c.unit} by={r ? who(r.by, ctx) : undefined} ctx={ctx} time={c.time}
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
        <Shell kind="Ruling" tag="S5" title={`Ruling · ${nice(d.subject)}`} unit={c.unit} by={who(d.by, ctx)} ctx={ctx} time={c.time}
          outcome={yes(d.decision === "accept", ["Accepted", d.decision === "human" ? "Asked you" : "Refused"])}>
          <p className="rc-small">Rule <span className="ui-mono">{d.rule}</span> · {d.detail}</p>
        </Shell>
      );
    }
    case "human": return <HumanCard card={c} ctx={ctx} />;
    case "restructure": return <RestructureCard card={c} ctx={ctx} />;
  }
}

type Cand = {
  kind?: string; name: string; passed: boolean; chosen: boolean; net: number; terms?: Record<string, number>;
  children?: { cid: string; title: string; activities: string[]; owns?: string[]; done_checks?: string[]; budget_usd?: number }[];
  rules?: { rule: string; passed: boolean; hard?: boolean; detail: string }[];
  coupling_ratio?: number;
};
type Rule = { rule: string; passed: boolean; hard?: boolean; detail?: string };

/** A candidate's name in the tools' words: "unfold 3 (by area)" → "divide 3 (by area)". */
function candName(k: Cand): string {
  const tool = toolOf(k.kind) ?? toolOf(k.name);
  if (!tool) return k.name;
  const rest = k.name.replace(/^(unfold|delegate|execute|work_myself|hand_out|divide)\b\s*/, "");
  return [TOOL_TAG[tool] === "itself" ? "work itself" : tool.replace("_", " "), rest].filter(Boolean).join(" ");
}

const unitName = (id: string | null | undefined, ctx: Ctx) => (id ? shortUnit(id, ctx.root) : "the unit");
const because = (reason: unknown) => (typeof reason === "string" && reason.trim() ? ` because ${reason.trim().replace(/\.$/, "")}` : "");
const hardFailures = (check: ChoiceAttempt["check"]) => ((check?.data?.rules ?? []) as Rule[]).filter((r) => r.hard && !r.passed);

/** The kernel's answer in a few words: "accepted", "refused: disjoint ownership", … */
function checkText(a: ChoiceAttempt): string {
  const d = a.check?.data;
  if (!d) return "not checked yet";
  if (d.accepted) return "accepted";
  const why = d.refused || hardFailures(a.check).map((r) => r.rule).join(", ") || "a hard limit failed";
  const next = d.next === "re_choose" ? "; asked to choose again" : d.next === "fallback" ? "; the kernel fell back to working itself" : "";
  return `refused: ${why}${next}`;
}

function ChoiceCard({ card: c, ctx }: { card: Extract<DecisionCard, { kind: "choice" }>; ctx: Ctx }) {
  const out = choiceOutcome(c);
  const last = c.attempts.at(-1);
  const first = c.attempts[0];
  const unit = c.unit ? ctx.idx.byId.get(c.unit) : undefined;
  const who = unitName(c.unit, ctx);
  const mid = c.when === "mid_work";
  const byTask = mid && c.by && c.by !== c.unit ? c.by : null;
  const actor = byTask ? `${byTask} (in ${who})` : who;
  // The tool the unit itself picked last (the fallback replaces it, the sentence keeps the unit's words).
  const asked = toolOf(last?.choice?.data?.tool) ?? out.tool;
  const shown: ChoiceTool | null = out.state === "fallback" ? "work_myself" : out.tool ?? asked;
  const n = choiceCount(c, shown);
  const reason = (out.state === "legacy" ? c.chosen?.data?.reason ?? c.unfold?.data?.reason : last?.choice?.data?.reason) as string | undefined;
  const forced = c.attempts.some((a) => a.choice?.data?.forced);
  const requested = c.chosen?.data?.requested ?? c.unfold?.data?.requested;

  let sentence: string;
  if (mid) {
    const pick = choicePhrase(toolOf(first?.choice?.data?.tool) ?? asked, choiceCount(c, toolOf(first?.choice?.data?.tool), first));
    const firstRefusal = c.attempts.find((x) => x.check && !x.check.data?.accepted);
    const verdict = out.state === "accepted" ? (firstRefusal && c.attempts.length > 1
        ? `The kernel refused (${checkText(firstRefusal).replace(/^refused: /, "").replace(/; asked to choose again$/, "")}), so it chose again to ${choicePhrase(out.tool, n)}, which the kernel accepted`
        : "The kernel accepted")
      : out.state === "fallback" ? "The kernel refused every try and fell back to working itself"
      : out.state === "refused" ? `The kernel refused (${checkText(last!).replace(/^refused: /, "")})`
      : "The kernel's check is pending";
    sentence = `${actor} found its job bigger than planned and chose to ${pick}${because(first?.choice?.data?.reason)}. ${verdict}.`;
  } else if (shown === "work_myself" && out.state !== "fallback") {
    sentence = `${actor} worked itself${because(reason)}.`;
  } else if (out.state === "fallback") {
    sentence = `${actor} chose to ${choicePhrase(asked, choiceCount(c, asked, last))}${because(reason)}; the kernel refused every try and fell back to working itself.`;
  } else {
    sentence = `${actor} chose to ${choicePhrase(shown, n)}${because(reason)}.`;
  }
  const refusedTries = c.attempts.filter((a) => a.check && !a.check.data?.accepted).length;
  if (!mid && out.state === "accepted" && refusedTries)
    sentence += ` The kernel refused ${refusedTries === 1 ? "the first try" : `${refusedTries} tries`} and accepted try ${c.attempts.length}.`;

  const outcome = out.state === "legacy" ? <Badge title="Logged before units chose for themselves: the kernel's code picked the structure">older run</Badge>
    : out.state === "accepted" ? <Badge tone="ok" dot>{c.attempts.length > 1 ? `Accepted on try ${c.attempts.length}` : "Kernel accepted"}</Badge>
    : out.state === "fallback" ? <Badge tone="warn" dot>Kernel fell back</Badge>
    : out.state === "refused" ? <Badge tone="err" dot>Kernel refused</Badge>
    : <Badge tone="warn" dot>Check pending</Badge>;

  // Evidence: the choice's own (new runs), else the old structure events.
  const ev = (last?.choice?.data?.evidence ?? first?.choice?.data?.evidence ?? {}) as { inputs?: Record<string, unknown>; candidates?: Cand[] };
  const inputs = Object.entries((ev.inputs ?? c.chosen?.data?.inputs ?? c.unfold?.data?.inputs ?? {}) as Record<string, unknown>);
  const candidates = (ev.candidates?.length ? ev.candidates : c.unfold?.data?.candidates ?? []) as Cand[];
  const inputsMap = Object.fromEntries(inputs);
  const chosenCand = candidates.find((k) => k.chosen);
  const highlights = [
    chosenCand && `net ${signed(chosenCand.net)}`,
    inputsMap.projected_delegate_decisions != null && inputsMap.breaking_decisions != null &&
      `decisions ${inputsMap.projected_delegate_decisions} vs breaking point ${inputsMap.breaking_decisions}`,
    chosenCand?.coupling_ratio != null ? `coupling ${chosenCand.coupling_ratio.toFixed(2)}` : inputsMap.links != null && `${inputsMap.links} coupling links`,
  ].filter(Boolean) as string[];
  const org = unit?.org;
  const title = mid ? `Mid-work · ${byTask ?? who}` : (shown ? choicePast(shown, n) : "Choice");

  return (
    <Shell kind={mid ? "Mid-work choice" : "Choice"} tag="S3" title={title} unit={c.unit}
      by={out.state === "legacy" ? <b>code</b> : <span className="ui-mono">{byTask ?? who}</span>} ctx={ctx} time={c.time}
      outcome={<>{forced && <Badge tone="warn" title="Replaced by the hidden debug flag; hard limits still checked">forced</Badge>}{outcome}</>}
      testid="decision-choice">
      <p className="rc-p" data-testid="choice-sentence">{sentence}</p>
      {out.state === "legacy" && requested && requested !== "auto" && toolOf(requested) !== shown && (
        <p className="rc-small rc-muted">The run asked for {choicePhrase(toolOf(requested))}.</p>
      )}

      {c.attempts.length > 0 && (
        <ol className="rc-tries" data-testid="choice-attempts">
          {c.attempts.map((a, i) => {
            const t = toolOf(a.choice?.data?.tool ?? a.check?.data?.tool);
            const ok = a.check ? !!a.check.data?.accepted : null;
            const fails = hardFailures(a.check);
            return (
              <li key={i} className="rc-try" data-state={ok == null ? "pending" : ok ? "ok" : "err"}>
                <div className="rc-try-row">
                  <STag tag="S3" />
                  <span className="rc-try-n ui-mono">#{a.choice?.data?.attempt ?? a.check?.data?.attempt ?? i + 1}</span>
                  <span className="rc-try-what">
                    {a.choice?.data?.by === "kernel" ? "kernel: " : ""}{choicePhrase(t, choiceCount(c, t, a))}
                  </span>
                  {a.choice?.data?.reason && i > 0 && <span className="rc-small rc-muted rc-try-why">{a.choice.data.reason}</span>}
                </div>
                <div className="rc-try-row">
                  <STag tag={a.check ? stagOf(a.check) : "S5"} />
                  <span className="rc-try-n" />
                  <span className={"rc-try-check" + (ok === false ? " is-refused" : "")}>Kernel {checkText(a)}</span>
                </div>
                {(fails.length > 0 || (a.check && ((a.check.data?.rules ?? []) as Rule[]).length > 0)) && (
                  <Disclosure summary="Hard limits and advice" meta={`${((a.check?.data?.rules ?? []) as Rule[]).filter((r) => r.passed).length}/${((a.check?.data?.rules ?? []) as Rule[]).length} passed`}
                    defaultOpen={fails.length > 0}>
                    <Rules rules={(a.check?.data?.rules ?? []) as Rule[]} />
                  </Disclosure>
                )}
              </li>
            );
          })}
          {out.state === "fallback" && (
            <li className="rc-try" data-state="warn">
              <div className="rc-try-row">
                <STag tag="S5" />
                <span className="rc-try-n" />
                <span className="rc-try-check">Fallback · the unit works itself (always passes the limits)</span>
              </div>
            </li>
          )}
        </ol>
      )}

      {c.plan && (
        <div className="rc-row-meta rc-small">
          <Badge tone="ok" dot>Plan accepted</Badge>
          <span className="rc-muted">{c.plan.summary}</span>
        </div>
      )}

      {(inputs.length > 0 || candidates.length > 0) && (
        <Disclosure summary="Evidence" meta={highlights.join(" · ") || `${inputs.length} inputs`}>
          <div className="rc-cands" data-testid="choice-evidence">
            {inputs.length > 0 && (
              <KeyValue className="rc-kv" items={inputs.map(([k, v]) => ({ label: nice(k), value: Array.isArray(v) ? v.join(", ") || "–" : typeof v === "object" && v ? JSON.stringify(v) : String(v), mono: true }))} />
            )}
            {candidates.length > 0 && <Label right={<span className="rc-muted rc-small">net = sum of terms; the hard limits bind, the rest is advice</span>}>Candidates</Label>}
            {candidates.map((k, i) => <Candidate key={i} k={k} />)}
            {org?.activities && <Activities org={org} />}
          </div>
        </Disclosure>
      )}
    </Shell>
  );
}

function Rules({ rules }: { rules: Rule[] }) {
  return (
    <ul className="rc-rules">
      {rules.map((r, j) => (
        <li key={j}>
          <PassIcon passed={r.passed} />
          <span>{r.rule}</span>
          {r.hard ? <Badge tone={r.passed ? "neutral" : "err"}>hard</Badge> : <Badge>advice</Badge>}
          <span className="rc-muted rc-small">{r.detail}</span>
        </li>
      ))}
    </ul>
  );
}

function Candidate({ k }: { k: Cand }) {
  const rules = k.rules ?? [];
  const hardFail = rules.filter((r) => r.hard && !r.passed);
  const passed = rules.filter((r) => r.passed).length;
  const children = k.children ?? [];
  return (
    <div className={"rc-cand" + (k.chosen ? " is-chosen" : "")} data-testid="candidate">
      <div className="rc-cand-head">
        <PassIcon passed={k.passed} />
        <b>{candName(k)}</b>
        {k.chosen && <Badge tone="ok">chosen</Badge>}
        {!!hardFail.length && <Badge tone="err">hard limit failed</Badge>}
        <span className="rc-spacer" />
        <span className="ui-mono rc-net" data-sign={k.net >= 0 ? "pos" : "neg"}>net {signed(k.net)}</span>
      </div>
      <div className="rc-terms">
        {Object.entries(k.terms ?? {}).map(([t, v]) => <span key={t} className="rc-term"><span className="rc-muted">{nice(t)}</span> <span className="ui-mono">{signed(v)}</span></span>)}
        {k.coupling_ratio != null && <span className="rc-term"><span className="rc-muted">coupling</span> <span className="ui-mono">{k.coupling_ratio.toFixed(2)}</span></span>}
      </div>
      {rules.length > 0 && (
        <Disclosure summary="Rules" meta={`${passed}/${rules.length} passed`} defaultOpen={!!hardFail.length}>
          <Rules rules={rules} />
        </Disclosure>
      )}
      {!!children.length && (
        <Disclosure summary="Parts" meta={children.length}>
          <ul className="rc-items">
            {children.map((ch) => (
              <li key={ch.cid}>
                <b className="ui-mono">{ch.cid}</b> {ch.title}
                <div className="rc-small rc-muted">
                  activities {ch.activities?.join(", ") || "–"}{ch.done_checks?.length ? ` · ${ch.done_checks.length} done checks` : ""}{ch.budget_usd != null ? ` · $${ch.budget_usd}` : ""}
                </div>
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
    </div>
  );
}

function Activities({ org }: { org: NonNullable<NonNullable<ReturnType<UnitIndex["byId"]["get"]>>["org"]> }) {
  if (!org.activities) return null;
  return (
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
    <Shell kind="Restructure" tag={proposed ? stagOf(proposed) : "S4"} title={op} unit={c.unit} by={by ? who(by, ctx) : undefined} ctx={ctx} time={c.time} testid="restructure-chain"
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
    <Shell kind="Human" tag={c.ask ? stagOf(c.ask) : "S5"} title={c.restructure ? "Restructure question" : `${qs.length || ""} ${qs.length === 1 ? "question" : "questions"}`.trim()} unit={c.unit}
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
