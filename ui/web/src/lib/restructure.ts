import type { VsmEvent } from "../api";

export const describe = (value: unknown) => typeof value === "string" ? value : JSON.stringify(value);
export const label = (name: string) => name.replaceAll("_", " ");
const names = (signals: (string | { signal: string })[]) =>
  signals.map(s => typeof s === "string" ? s : s.signal);

export function decisionStep({ type, data: d }: VsmEvent) {
  switch (type) {
    case "health_signal": return [d.unit_id, label(d.signal), describe(d.value), "threshold " + describe(d.threshold)].join(" · ");
    case "diagnosis": return [d.unit_id, names(d.signals).map(label).join(", "), label(d.verdict),
      d.plan?.op, d.fix?.kind, d.fix?.note].filter(Boolean).join(" · ");
    case "restructure_proposed": return [d.plan.unit, label(d.plan.op), d.by, d.plan.reason].join(" · ");
    case "restructure_checked": return [d.unit, label(d.plan_op), d.stage, d.decision, d.by, d.rule, describe(d.detail)].join(" · ");
    case "restructure_applied": return [d.plan.unit, label(d.plan.op), "v" + d.version, d.approved_by].join(" · ");
    case "restructure_rolled_back": return [d.plan.unit, label(d.plan.op), "v" + d.from_version + " to v" + d.to_version,
      d.rule, describe(d.detail)].join(" · ");
  }
}

type Chain = { steps: VsmEvent[]; outcome: string };

export function traceChanges(events: VsmEvent[]) {
  const health = new Map<string, VsmEvent[]>();
  const triggers = new Map<number, number>();
  const versions: VsmEvent[] = [];
  const reverted = new Set<number>();
  const chains: Chain[] = [];
  const pending = new Map<string, Chain>();
  const applied = new Map<number, Chain>();
  // No correlation IDs. Match the latest sample per signal since this unit's last diagnosis.
  const samples = new Map<string, Map<string, VsmEvent>>();
  for (const e of events) {
    const { type, data: d } = e;
    if (type === "orggraph_version" && d.op) {
      versions.push(e);
      if (d.op === "rollback") reverted.add(d.parent_version);
      continue;
    }
    if (type === "health_signal") {
      if (!health.has(d.unit_id)) health.set(d.unit_id, []);
      health.get(d.unit_id)!.push(e);
      if (!samples.has(d.unit_id)) samples.set(d.unit_id, new Map());
      samples.get(d.unit_id)!.set(d.signal, e);
      continue;
    }
    if (type !== "diagnosis" && !type.startsWith("restructure_")) continue;
    const key = JSON.stringify([d.plan?.unit ?? d.unit ?? d.unit_id, d.plan?.op ?? d.plan_op]);
    const rollback = type === "restructure_rolled_back";
    let chain = rollback ? applied.get(d.from_version) : pending.get(key);
    if (!chain || type === "diagnosis" ||
        (type === "restructure_proposed" && chain.steps.some(s => s.type === type))) {
      chain = { steps: [], outcome: "Pending" };
      chains.push(chain);
    }
    if (type === "diagnosis") {
      const cited = new Set(names(d.signals));
      for (const sample of samples.get(d.unit_id)?.values() ?? []) {
        if (cited.has(sample.data.signal)) {
          triggers.set(sample.seq, e.seq);
          chain.steps.push(sample);
        }
      }
      samples.delete(d.unit_id);
      if (d.verdict === "non_structural") chain.outcome = "Local fix";
    }
    chain.steps.push(e);
    if (type === "restructure_checked") {
      if (d.decision === "refuse") chain.outcome = "Refused";
      if (d.decision === "human") chain.outcome = "Human review";
    }
    if (type === "restructure_applied") {
      chain.outcome = "Applied";
      applied.set(d.version, chain);
    }
    if (rollback) {
      reverted.add(d.from_version);
      chain.outcome = "Rolled back";
    } else if (chain.outcome === "Pending" || chain.outcome === "Human review") {
      pending.set(key, chain);
    } else pending.delete(key);
  }
  return { health, triggers, versions, reverted, chains };
}
