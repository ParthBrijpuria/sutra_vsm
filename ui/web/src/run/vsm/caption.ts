// One plain caption per level, generated from the model, e.g.
//   "This unit chose to divide into 3 viable units because it scored best of the options (net +2.13);
//    S3 gave each $2.96."
// Never uses the word "mode".
import { choiceCount, choiceSentence, toolVerb } from "./choice";
import { alarmsAt } from "./model";
import type { VsmModel } from "./types";

export function money(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "–";
  if (v === 0) return "$0";
  if (Math.abs(v) < 0.01) return "$" + v.toFixed(4);
  return "$" + v.toFixed(2);
}

function plural(n: number, one: string, many = one + "s") {
  return `${n} ${n === 1 ? one : many}`;
}

/** The level caption for a unit. `who` is "This unit" by default ("The run" reads oddly mid-tree). */
export function buildCaption(model: VsmModel, unitId: string, who = "This unit"): string {
  const u = model.units.get(unitId);
  if (!u) return "Nothing has happened yet.";
  const parts: string[] = [];
  const choices = u.choices;
  const start = choices.find((c) => c.when === "start") ?? choices[0];
  if (!start) {
    parts.push(`${who} is still deciding how to do its work.`);
  } else {
    let s = `${who} ${choiceSentence(start)}`;
    const refused = start.attempts.filter((a) => a.accepted === false);
    if (refused.length && !start.fallback) {
      const r = refused[0];
      const last = start.final ?? start.attempts.at(-1)?.tool;
      s += r.tool === last
        ? `; the kernel refused its first try (${r.refused})`
        : `; the kernel first refused to let it ${toolVerb(r.tool)} (${r.refused})`;
    }
    const tool = start.final ?? start.attempts.at(-1)?.tool;
    if (tool === "divide") {
      const carves = u.children.map((c) => model.units.get(c)?.systems.s3.budget).filter((b): b is number => b != null);
      if (carves.length) {
        const lo = Math.min(...carves), hi = Math.max(...carves);
        s += Math.abs(hi - lo) < 0.005 ? `; S3 gave each ${money(lo)}` : `; S3 gave them ${money(lo)} to ${money(hi)}`;
      }
    } else if (tool === "hand_out") {
      const done = u.tasks.filter((t) => t.status === "done").length;
      const failed = u.tasks.filter((t) => t.status === "failed").length;
      const n = choiceCount(start) ?? u.tasks.length;
      if (n) s += `; ${done} of ${n} done${failed ? `, ${failed} failed` : ""}`;
    }
    parts.push(s + ".");
  }
  for (const c of choices) {
    if (c === start) continue;
    parts.push(`Then, ${choiceSentence(c)}.`);
  }
  const open = alarmsAt(model, unitId).filter((a) => a.open).length;
  if (open) parts.push(`${plural(open, "alarm")} ${open === 1 ? "is" : "are"} open.`);
  const done = ["done", "failed", "over_budget", "budget_short", "needs_human", "cancelled"];
  if (done.includes(u.status) && start) parts.push(`It finished ${u.status === "done" ? "done" : u.status.replace(/_/g, " ")}, spending ${money(u.systems.s3.spent)}.`);
  return parts.join(" ").replace(/\s+/g, " ").trim();
}
