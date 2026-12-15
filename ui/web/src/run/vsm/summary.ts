// Hover summaries for the diagram's boxes and channels: a title, a few counts and the last event.
// Pure (model + events in, text out).
import { STAG_NAME } from "../../lib/stag";
import { money } from "./caption";
import { alarmsAt } from "./model";
import type { BoxRef, VsmEvent, VsmModel } from "./types";

export interface BoxSummary {
  title: string;
  lines: string[];
  last: string | null;
}

const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

export function lastSummary(events: VsmEvent[], seq: number | null): string | null {
  if (seq == null) return null;
  // Events are in seq order; seq usually equals the index.
  const e = events[seq]?.seq === seq ? events[seq] : events.find((x) => x.seq === seq);
  if (!e) return null;
  const s = (e.summary || e.type.replace(/_/g, " ")).split("\n")[0];
  return `${e.type.replace(/_/g, " ")}: ${s.length > 100 ? s.slice(0, 99) + "…" : s}`;
}

export function boxSummary(model: VsmModel, events: VsmEvent[], ref: BoxRef): BoxSummary {
  const u = model.units.get(ref.unit);
  if (!u) return { title: ref.box, lines: [], last: null };
  const s = u.systems;
  switch (ref.box) {
    case "S5": {
      const c = s.s5.charter;
      const lines = [
        c?.goal ? "Goal: " + c.goal.split("\n")[0].slice(0, 120) : "No charter yet",
        ...(c?.transformation ? ["T · " + c.transformation.slice(0, 120)] : []),
        ...(c?.actors.length ? ["A · " + c.actors.slice(0, 3).join(", ")] : []),
        ...(c?.suppliers.length ? ["S · " + plural(c.suppliers.length, "supplier")] : []),
        ...(c?.customer ? ["C · " + c.customer.slice(0, 100)] : []),
        ...(c?.owner.length ? ["O · " + c.owner.slice(0, 2).join(", ")] : []),
        ...(c?.interveners.length ? ["I · " + c.interveners.slice(0, 2).map((x) => x.slice(0, 50)).join(", ")] : []),
        [s.s5.functionsVersion != null && `functions table v${s.s5.functionsVersion}`, s.s5.rulings && plural(s.s5.rulings, "ruling"),
          s.s5.checks && plural(s.s5.checks, "check")].filter(Boolean).join(" · "),
      ].filter(Boolean);
      return { title: "S5 Identity · policy", lines, last: lastSummary(events, s.s5.last) };
    }
    case "S4":
      return {
        title: "S4 Intelligence · outside & future",
        lines: [
          [plural(s.s4.proposals, "proposal"), plural(s.s4.diagnoses, "diagnosis", "diagnoses"), plural(s.s4.requirements, "requirement change")].join(" · "),
          s.s4.models ? plural(s.s4.models, "activity-model event") : "",
          s.s4.scanned ? "Looked at the outside environment" : "Not monitoring the outside yet",
        ].filter(Boolean),
        last: lastSummary(events, s.s4.last),
      };
    case "S3": {
      const left = s.s3.budget != null ? s.s3.budget - s.s3.spent : null;
      const h = s.s3.health;
      return {
        title: "S3 Control · inside & now",
        lines: [
          `Spent ${money(s.s3.spent)}${s.s3.budget != null ? ` of ${money(s.s3.budget)} · ${money(left)} left` : ""}`,
          [s.s3.carves && plural(s.s3.carves, "carve"), s.s3.commitments && plural(s.s3.commitments, "commitment sample"),
            s.s3.restructures && plural(s.s3.restructures, "restructure")].filter(Boolean).join(" · "),
          h.length ? `Health: ${plural(h.length, "signal")}, last ${h[h.length - 1].signal} on ${h[h.length - 1].unit.split(".").pop()}` : "Health: no signals",
        ].filter(Boolean),
        last: lastSummary(events, s.s3.last),
      };
    }
    case "S3*":
      return {
        title: "S3* Audit",
        lines: [
          `${plural(s.s3x.audits, "verdict")} (${s.s3x.passed} pass, ${s.s3x.failed} fail)`,
          [plural(s.s3x.spotChecks, "spot check"), plural(s.s3x.mismatches, "mismatch", "mismatches"), plural(s.s3x.findings, "finding")].join(" · "),
        ],
        last: lastSummary(events, s.s3x.last),
      };
    case "S2":
      return {
        title: "S2 Coordination",
        lines: [
          [s.s2.registryVersion != null && `registry v${s.s2.registryVersion}`, plural(s.s2.interfaces, "interface"),
            plural(s.s2.merges, "merge"), s.s2.plan && "plan accepted"].filter(Boolean).join(" · "),
        ],
        last: lastSummary(events, s.s2.last),
      };
    case "alarm": {
      const a = alarmsAt(model, ref.unit);
      const open = a.filter((x) => x.open);
      return {
        title: "Algedonic channel",
        lines: [
          `${plural(open.length, "open alarm")} · ${plural(a.length - open.length, "resolved")}`,
          ...open.slice(0, 3).map((x) => `● ${x.type}: ${x.text.slice(0, 90)}`),
        ],
        last: a.length ? lastSummary(events, a[a.length - 1].resolvedSeq ?? a[a.length - 1].raisedSeq) : null,
      };
    }
    default: {
      const item = u.s1.find((i) => i.key === ref.item);
      if (!item) return { title: STAG_NAME.S1, lines: [], last: null };
      const kind = item.kind === "unit" ? "viable unit" : item.kind === "task" ? "task" : item.kind === "worker" ? "worker" : "";
      return {
        title: `S1 · ${item.title}`,
        lines: [
          [kind, item.status.replace(/_/g, " "), item.spent != null && money(item.spent)].filter(Boolean).join(" · "),
          item.owns.length ? "Owns " + item.owns.slice(0, 4).join(", ") + (item.owns.length > 4 ? ` +${item.owns.length - 4}` : "") : "",
          item.kind === "unit" ? "Double-click to zoom in" : "",
        ].filter(Boolean),
        last: null,
      };
    }
  }
}
