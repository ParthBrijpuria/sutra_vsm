// Decisions tab model (DESIGN.md §4.6): groups decision events into cards, oldest first.
// Each card says who decided, the numbers, the rule and the outcome. Pure, no React.
import type { VsmEvent } from "../../api";
import { toolOf, type ChoiceTool } from "../../lib/choice";
import { traceChanges } from "../../lib/restructure";

export type DecisionCat = "choice" | "units" | "s2" | "s45" | "restructure" | "human";
export const DECISION_FILTERS: { id: DecisionCat | "all"; label: string }[] = [
  { id: "all", label: "All" },
  { id: "choice", label: "Choices" },
  { id: "units", label: "Child units" },
  { id: "s2", label: "S2" },
  { id: "s45", label: "S4/S5" },
  { id: "restructure", label: "Restructure" },
  { id: "human", label: "Human" },
];

export type Tone = "ok" | "warn" | "err" | "neutral";
type Chain = ReturnType<typeof traceChanges>["chains"][number];

interface Base { key: string; seq: number; time: string; unit: string | null; cats: DecisionCat[] }

/** One try of a unit's choice: the unit's call (unit_choice, S3) and the kernel's check of it
 *  (unit_choice_checked, S5). Either may be missing while live. */
export interface ChoiceAttempt { choice: VsmEvent | null; check: VsmEvent | null }

/** A unit's choice, folded: every attempt (re-choices after a refusal, the kernel's fallback), the
 *  old structure events of the same decision (unfold_decision / work_mode_chosen: the only source in
 *  runs before one mode, extra evidence in new ones) and the accepted plan of a unit that handed out. */
export interface ChoiceCardData {
  kind: "choice";
  when: "start" | "mid_work";
  /** Who chose: the unit, or the task that found its job bigger than planned (mid-work). */
  by: string | null;
  attempts: ChoiceAttempt[];
  chosen: VsmEvent | null;
  unfold: VsmEvent | null;
  plan: VsmEvent | null;
}

export type ChoiceOutcome =
  | { state: "accepted"; tool: ChoiceTool | null; attempts: number }
  | { state: "fallback"; tool: "work_myself"; attempts: number }
  | { state: "refused"; tool: ChoiceTool | null; attempts: number } // refused, re-choice not logged yet
  | { state: "pending"; tool: ChoiceTool | null; attempts: number } // chosen, not checked yet
  | { state: "legacy"; tool: ChoiceTool | null; attempts: 0 }; // decided in code (runs before one mode)

export type DecisionCard = Base & (
  | (ChoiceCardData)
  | { kind: "child"; event: VsmEvent }
  | { kind: "interface"; proposed: VsmEvent | null; decided: VsmEvent | null }
  | { kind: "s4"; trigger: VsmEvent | null; proposal: VsmEvent | null; ruling: VsmEvent | null }
  | { kind: "s5"; event: VsmEvent }
  | { kind: "renegotiation"; event: VsmEvent }
  | { kind: "restructure"; chain: Chain; planId: string | null; applied: VsmEvent | null; rollback: VsmEvent | null; questions: VsmEvent[] }
  | { kind: "human"; ask: VsmEvent | null; answer: VsmEvent | null; restructure: boolean }
);

const unitOf = (e: VsmEvent) => (e.data?.unit_id as string) ?? e.unit_id;

export function buildDecisions(events: VsmEvent[]): DecisionCard[] {
  const cards: DecisionCard[] = [];
  const base = (e: VsmEvent, cats: DecisionCat[], unit: string | null = unitOf(e)): Base => ({ key: `${e.type}-${e.seq}`, seq: e.seq, time: e.time, unit, cats });

  // Choices: one card per unit choice (start, and each mid-work choice), with its attempts and checks.
  type Choice = Extract<DecisionCard, { kind: "choice" }>;
  const starts = new Map<string, Choice>(); // unit → its start choice
  const open = new Map<string, Choice>(); // unit → the choice whose next attempt or check is due
  const newChoice = (e: VsmEvent, when: Choice["when"], by: string | null): Choice => {
    const c: Choice = {
      ...base(e, ["choice"], unitOf(e)), key: `choice-${unitOf(e)}-${when}-${by ?? ""}-${e.seq}`, kind: "choice",
      when, by, attempts: [], chosen: null, unfold: null, plan: null,
    };
    cards.push(c);
    return c;
  };
  const startCard = (e: VsmEvent) => {
    const id = unitOf(e) ?? "?";
    let c = starts.get(id);
    if (!c) {
      c = newChoice(e, "start", id);
      starts.set(id, c);
    }
    return c;
  };
  const awaitsMore = (c: Choice | undefined) => {
    const last = c?.attempts.at(-1);
    if (!last) return false;
    if (!last.check) return false;
    const next = last.check.data?.next;
    return next === "re_choose" || next === "fallback";
  };

  // Pairing state.
  const interfaces: Extract<DecisionCard, { kind: "interface" }>[] = [];
  const s4: Extract<DecisionCard, { kind: "s4" }>[] = [];
  const triggers = new Map<string, VsmEvent>();
  const humans: Extract<DecisionCard, { kind: "human" }>[] = [];

  for (const e of events) {
    const d = e.data ?? {};
    switch (e.type) {
      case "unit_choice": {
        const id = unitOf(e) ?? "?";
        const when = d.when === "mid_work" ? "mid_work" : "start";
        const prev = open.get(id);
        // A re-choice (or the kernel's fallback) continues the refused choice's card.
        const c = awaitsMore(prev) ? prev!
          : when === "start" && !starts.get(id)?.attempts.length ? startCard(e)
          : newChoice(e, when, (d.by as string) ?? id);
        if (!c.attempts.length && when === "mid_work") c.by = (d.by as string) ?? id;
        c.attempts.push({ choice: e, check: null });
        open.set(id, c);
        break;
      }
      case "unit_choice_checked": {
        const id = unitOf(e) ?? "?";
        const c = open.get(id) ?? startCard(e);
        const att = [...c.attempts].reverse().find((a) => !a.check && (d.attempt == null || a.choice?.data?.attempt == null || a.choice.data.attempt === d.attempt));
        if (att) att.check = e;
        else c.attempts.push({ choice: null, check: e });
        open.set(id, c);
        break;
      }
      case "work_mode_chosen": startCard(e).chosen = e; break;
      case "unfold_decision": startCard(e).unfold = e; break;
      case "plan_accepted": startCard(e).plan = e; break;
      case "child_decision": cards.push({ ...base(e, ["units"]), kind: "child", event: e }); break;
      case "renegotiation": cards.push({ ...base(e, ["units"]), kind: "renegotiation", event: e }); break;
      case "interface_proposed": {
        const c: Extract<DecisionCard, { kind: "interface" }> = { ...base(e, ["s2"], (d.from_unit as string) ?? e.unit_id), kind: "interface", proposed: e, decided: null };
        interfaces.push(c);
        cards.push(c);
        break;
      }
      case "interface_decided": {
        const open = interfaces.find((c) => !c.decided && c.proposed?.data.interface === d.interface &&
          (!d.from_unit || !c.proposed?.data.from_unit || c.proposed.data.from_unit === d.from_unit));
        if (open) open.decided = e;
        else cards.push({ ...base(e, ["s2"], (d.from_unit as string) ?? e.unit_id), kind: "interface", proposed: null, decided: e });
        break;
      }
      case "s4_triggered": triggers.set(unitOf(e) ?? "", e); break;
      case "s4_proposal": {
        const id = unitOf(e) ?? "";
        const c: Extract<DecisionCard, { kind: "s4" }> = { ...base(e, ["s45"]), kind: "s4", trigger: triggers.get(id) ?? null, proposal: e, ruling: null };
        triggers.delete(id);
        s4.push(c);
        cards.push(c);
        break;
      }
      case "s5_decision": {
        const open = d.subject === "proposal" ? s4.find((c) => !c.ruling && unitOf(c.proposal!) === unitOf(e)) : undefined;
        if (open) open.ruling = e;
        else cards.push({ ...base(e, ["s45"]), kind: "s5", event: e });
        break;
      }
      case "needs_human": {
        const restructure = ((d.questions as { source?: string }[]) ?? []).some((q) => q.source === "restructure");
        const c: Extract<DecisionCard, { kind: "human" }> = { ...base(e, restructure ? ["human", "restructure"] : ["human"], e.unit_id), kind: "human", ask: e, answer: null, restructure };
        humans.push(c);
        cards.push(c);
        break;
      }
      case "human_answer": {
        const open = [...humans].reverse().find((c) => !c.answer);
        if (open) open.answer = e;
        else cards.push({ ...base(e, ["human"], e.unit_id), kind: "human", ask: null, answer: e, restructure: false });
        break;
      }
    }
  }

  // Restructuring chains (signal → diagnosis → proposed → checked → applied/refused → rolled back).
  const { chains, versions } = traceChanges(events);
  for (const chain of chains) {
    const first = chain.steps[0];
    const planStep = chain.steps.find((s) => s.data?.plan_id || s.data?.plan?.id);
    const planId = (planStep?.data.plan_id ?? planStep?.data.plan?.id ?? null) as string | null;
    const applied = chain.appliedVersion != null ? versions.find((v) => v.data.version === chain.appliedVersion) ?? null : null;
    const rollback = chain.appliedVersion != null
      ? versions.find((v) => v.data.op === "rollback" && v.data.parent_version === chain.appliedVersion) ?? null : null;
    const target = chain.steps.find((s) => s.type !== "health_signal") ?? first;
    const questions = humans.filter((h) => ((h.ask?.data.questions as { plan?: { id?: string } }[]) ?? []).some((q) => q.plan?.id && q.plan.id === planId))
      .flatMap((h) => [h.ask, h.answer].filter(Boolean) as VsmEvent[]);
    cards.push({
      key: `restructure-${planId ?? first.seq}`, seq: first.seq, time: first.time, unit: unitOf(target), cats: ["restructure"],
      kind: "restructure", chain, planId, applied, rollback, questions,
    });
  }

  return cards.sort((a, b) => a.seq - b.seq);
}

/** Where a choice ended: accepted (by which tool), the kernel's fallback, refused, pending, or an old
 *  run's choice made in code. */
export function choiceOutcome(c: ChoiceCardData): ChoiceOutcome {
  const n = c.attempts.length;
  if (!n) return { state: "legacy", tool: toolOf(c.chosen?.data?.mode ?? c.unfold?.data?.chosen) ?? (c.plan ? "hand_out" : null), attempts: 0 };
  const last = c.attempts[n - 1];
  const tool = toolOf(last.check?.data?.tool ?? last.choice?.data?.tool);
  if (!last.check) return { state: "pending", tool, attempts: n };
  if (last.check.data?.accepted) return { state: "accepted", tool, attempts: n };
  if (last.check.data?.next === "fallback") return { state: "fallback", tool: "work_myself", attempts: n };
  return { state: "refused", tool, attempts: n };
}

/** How many parts or tasks a choice names: divide → parts, hand_out → tasks (from the accepted plan
 *  when there is one, else the choice; old runs: the chosen candidate's children). */
export function choiceCount(c: ChoiceCardData, tool: ChoiceTool | null, attempt?: ChoiceAttempt): number | null {
  const d = (attempt ?? c.attempts.at(-1))?.choice?.data;
  if (tool === "divide") {
    const parts = d?.parts;
    if (Array.isArray(parts) && parts.length) return parts.length;
    if (typeof parts === "number") return parts;
    if (attempt) return null;
    const cand = (c.unfold?.data?.candidates as { chosen?: boolean; children?: unknown[] }[] | undefined)?.find((k) => k.chosen);
    return cand?.children?.length || null;
  }
  if (tool === "hand_out") {
    if (!attempt) {
      const nodes = c.plan?.data?.taskgraph?.graph?.nodes;
      if (Array.isArray(nodes) && nodes.length) return nodes.length;
    }
    const tasks = d?.tasks;
    if (typeof tasks === "number") return tasks;
    if (Array.isArray(tasks)) return tasks.length;
  }
  return null;
}

export function chainTone(outcome: string): Tone {
  if (outcome === "Applied" || outcome === "Local fix") return "ok";
  if (outcome === "Rolled back" || outcome === "Human review" || outcome === "Withheld") return "warn";
  if (outcome === "Refused" || outcome === "Fix not applied") return "err";
  return "neutral";
}

export const decisionCounts = (cards: DecisionCard[]) => {
  const n: Record<string, number> = { all: cards.length };
  for (const c of cards) for (const cat of c.cats) n[cat] = (n[cat] ?? 0) + 1;
  return n;
};
