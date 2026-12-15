import type { VsmEvent } from "../api";

type Data = VsmEvent["data"];

export function decisionText(d: Data) {
  const checks = d.done_checks?.join(", ");
  const action = d.action === "retry" ? "retry" + (checks ? " narrowed to " + checks : "")
    : (d.action === "absorb" ? "absorbed by parent" : "fail") + (checks ? " · " + checks : "");
  return "Attempt " + d.attempt + " failed · " + action;
}

export function fixText(d: Data) {
  return ["Parent fix", d.reason, d.status, "Allowed paths · " + ((d.paths ?? []).join(", ") || "none"),
    "Changed files · " + ((d.files ?? []).join(", ") || "none")].join(" · ");
}

export function overText(d: Data) {
  return "$" + d.over_usd + " charged to parent reserve · $" + d.parent_left_usd + " left" +
    (d.stopped ? " · Run stopped" : "");
}

export function triggerText(d: Data) {
  const trigger = typeof d.trigger === "string" ? d.trigger : d.trigger && "drift";
  return [trigger, d.dropped?.length && "Parent took over " + d.dropped.join(", ")].filter(Boolean).join(" · ");
}

export function checkText(d: Data) {
  const flags = ["missing", "failing", "hollow", "skipped"];
  const checks = new Set<string>([...(d.done_checks ?? []), ...flags.flatMap(k => d[k] ?? [])]);
  return [d.attempt && "Attempt " + d.attempt, ...Array.from(checks, id => {
    const issues = flags.filter(k => d[k]?.includes(id));
    return id + " · " + (issues.join(", ") || "passed");
  })].filter(Boolean).join(" · ");
}
