// Decisions tab model (DESIGN.md §4.6): groups decision events into cards, oldest first.
// Each card says who decided, the numbers, the rule and the outcome. Pure, no React.
import type { VsmEvent } from "../../api";
import { traceChanges } from "../../lib/restructure";

export type DecisionCat = "mode" | "unfold" | "s2" | "s45" | "restructure" | "human";
export const DECISION_FILTERS: { id: DecisionCat | "all"; label: string }[] = [
  { id: "all", label: "All" },
  { id: "mode", label: "Work mode" },
  { id: "unfold", label: "Unfold" },
  { id: "s2", label: "S2" },
  { id: "s45", label: "S4/S5" },
  { id: "restructure", label: "Restructure" },
  { id: "human", label: "Human" },
];

export type Tone = "ok" | "warn" | "err" | "neutral";
type Chain = ReturnType<typeof traceChanges>["chains"][number];

interface Base { key: string; seq: number; time: string; unit: string | null; cats: DecisionCat[] }
export type DecisionCard = Base & (
  | { kind: "mode"; chosen: VsmEvent | null; unfold: VsmEvent | null; plan: VsmEvent | null }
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

  // Work mode: one card per unit, joined with its unfold candidates and accepted plan.
  const modes = new Map<string, Extract<DecisionCard, { kind: "mode" }>>();
  const modeCard = (e: VsmEvent) => {
    const id = e.unit_id ?? "?";
    let c = modes.get(id);
    if (!c) {
      c = { ...base(e, ["mode"], e.unit_id), key: `mode-${id}`, kind: "mode", chosen: null, unfold: null, plan: null };
      modes.set(id, c);
      cards.push(c);
    }
    return c;
  };

  // Pairing state.
  const interfaces: Extract<DecisionCard, { kind: "interface" }>[] = [];
  const s4: Extract<DecisionCard, { kind: "s4" }>[] = [];
  const triggers = new Map<string, VsmEvent>();
  const humans: Extract<DecisionCard, { kind: "human" }>[] = [];

  for (const e of events) {
    const d = e.data ?? {};
    switch (e.type) {
      case "work_mode_chosen": modeCard(e).chosen = e; break;
      case "unfold_decision": {
        const c = modeCard(e);
        c.unfold = e;
        if ((d.candidates as { kind?: string; name?: string }[] | undefined)?.some((x) => x.kind === "unfold" || x.name?.startsWith("unfold")))
          if (!c.cats.includes("unfold")) c.cats.push("unfold");
        break;
      }
      case "plan_accepted": modeCard(e).plan = e; break;
      case "child_decision": cards.push({ ...base(e, ["unfold"]), kind: "child", event: e }); break;
      case "renegotiation": cards.push({ ...base(e, ["unfold"]), kind: "renegotiation", event: e }); break;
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
