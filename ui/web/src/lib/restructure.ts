import type { VsmEvent } from "../api";

export const describe = (value: unknown) => typeof value === "string" ? value : JSON.stringify(value);
export const label = (name: unknown) => typeof name === "string" ? name.replaceAll("_", " ") : "";
const join = (...parts: unknown[]) => parts.filter(Boolean).join(" · ");
const version = (n?: number) => n == null ? "" : "v" + n;
const signals = (data: VsmEvent["data"]) => Array.isArray(data.signals) ? data.signals : [];
const signalName = (s: string | { signal?: string }) => typeof s === "string" ? s : s?.signal;

export function decisionStep({ type, data: d = {} }: VsmEvent) {
  const op = label(d.op ?? d.plan?.op ?? d.operation?.op);
  switch (type) {
    case "health_signal": return join(d.unit_id, label(d.signal), describe(d.value),
      d.threshold != null && "threshold " + describe(d.threshold));
    case "diagnosis": return join(d.unit_id, signals(d).map(signalName).map(label).filter(Boolean).join(", "),
      label(d.kind), op, d.reason, label(d.fix?.kind), d.fix?.note, d.withheld);
    case "restructure_proposed": return join(d.unit_id, op, d.reason);
    case "restructure_checked": {
      const passed = d.passed ?? d.ok;
      return join(d.unit_id, op, d.decision ?? (passed == null ? "" : passed ? "passed" : "failed"),
        d.by, d.rule, describe(d.detail));
    }
    case "restructure_applied": return join(d.unit_id, op, version(d.version), d.approved_by, d.reason);
    case "restructure_rolled_back": return join(d.unit_id, op, version(d.version),
      d.reason ?? (d.previous != null && d.score != null && `Score ${d.previous} to ${d.score}`),
      d.discarded?.length && "Discarded " + describe(d.discarded));
  }
}

type Chain = { steps: VsmEvent[]; outcome: string; appliedVersion?: number };

export function traceChanges(events: VsmEvent[]) {
  const health = new Map<string, VsmEvent[]>();
  const triggers = new Map<number, number>();
  const versions: VsmEvent[] = [];
  const reverted = new Set<number>();
  const chains: Chain[] = [];
  const plans = new Map<string, Chain>();
  for (const e of events) {
    const { type, data: d = {} } = e;
    const unit = d.unit_id ?? e.unit_id ?? "Unknown unit";
    if (type === "orggraph_version" && d.op) {
      versions.push(e);
      if (d.op === "rollback" && d.parent_version != null) reverted.add(d.parent_version);
      continue;
    }
    if (type === "health_signal") {
      if (!health.has(unit)) health.set(unit, []);
      health.get(unit)!.push(e);
      continue;
    }
    if (type !== "diagnosis" && !type.startsWith("restructure_")) continue;
    const id = d.plan_id ?? d.plan?.id;
    let chain = id ? plans.get(id) : undefined;
    if (!chain) {
      chain = { steps: [], outcome: "Pending" };
      chains.push(chain);
      if (id) plans.set(id, chain);
    }
    if (type === "diagnosis") {
      // Health events precede plan creation. Match the cited sample, including its evidence.
      const samples = health.get(unit) ?? [];
      for (const signal of signals(d)) {
        const name = signalName(signal);
        if (!name) continue;
        const sample = [...samples].reverse().find(s => !triggers.has(s.seq) && s.data.signal === name &&
          (!signal.evidence || describe(signal.evidence) === describe(s.data.evidence)));
        if (sample) {
          triggers.set(sample.seq, e.seq);
          chain.steps.push(sample);
        }
      }
      if (d.withheld) chain.outcome = "Withheld";
      else if (d.kind === "unavailable") chain.outcome = "Unavailable";
      else if (d.kind === "non_structural") chain.outcome = d.applied === false ? "Fix not applied" : "Local fix";
    }
    chain.steps.push(e);
    if (type === "restructure_checked") {
      if (d.decision === "human") chain.outcome = "Human review";
      else if (d.decision === "refuse" || d.passed === false || d.ok === false) chain.outcome = "Refused";
    }
    if (type === "restructure_applied") {
      chain.outcome = "Applied";
      chain.appliedVersion = d.version;
    }
    if (type === "restructure_rolled_back") {
      if (chain.appliedVersion != null) reverted.add(chain.appliedVersion);
      chain.outcome = "Rolled back";
    }
  }
  return { health, triggers, versions, reverted, chains };
}

/** An org-graph version diff (orggraph_version.data.diff) as plain rows, for v1 Restructuring
 *  and the v2 Decisions tab. `tone` is add / del / change. */
export type OrgDiff = {
  added?: string[];
  removed?: string[];
  changed?: Record<string, Record<string, [unknown, unknown]>>;
  channels_added?: string[][];
  channels_removed?: string[][];
};
export type DiffEntry =
  | { tone: "add" | "del"; kind: "unit" | "channel"; text: string }
  | { tone: "change"; kind: "field"; unit: string; field: string; before: string; after: string };

export function diffEntries(diff: OrgDiff | null | undefined): DiffEntry[] {
  const { added = [], removed = [], changed = {}, channels_added = [], channels_removed = [] } = diff ?? {};
  return [
    ...added.map((u): DiffEntry => ({ tone: "add", kind: "unit", text: u })),
    ...removed.map((u): DiffEntry => ({ tone: "del", kind: "unit", text: u })),
    ...Object.entries(changed).flatMap(([unit, fields]) =>
      Object.entries(fields).map(([field, [before, after]]): DiffEntry =>
        ({ tone: "change", kind: "field", unit, field: label(field), before: describe(before), after: describe(after) }))),
    ...channels_added.map(([from, to, kind]): DiffEntry => ({ tone: "add", kind: "channel", text: `${from} → ${to} · ${kind}` })),
    ...channels_removed.map(([from, to, kind]): DiffEntry => ({ tone: "del", kind: "channel", text: `${from} → ${to} · ${kind}` })),
  ];
}
