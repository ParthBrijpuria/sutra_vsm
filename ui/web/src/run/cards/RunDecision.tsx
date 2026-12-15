// The DecisionCard bound to a run: an open alarm while the run works, or a run that stopped short
// (out of budget, failed). Options map only to actions that already exist: Add requirement and
// Stop (the live bar's form and confirm dialog), Re-run (the existing #/new/<task> route), and
// Keep as it is (hides the card; nothing is sent).
import { useState } from "react";
import type { RunDetail, VsmEvent } from "../../api";
import { fmtCost } from "../../ui";
import { runSituation } from "../side/model";
import { DecisionCard, type DecisionOption } from "./DecisionCard";

export type LiveRequest = "require" | "cancel";

export function RunDecision({ detail, events, live, onRequest }: {
  detail: RunDetail;
  events: VsmEvent[];
  live: boolean;
  /** Opens the live bar's Add requirement form or Cancel dialog. */
  onRequest: (r: LiveRequest) => void;
}) {
  const [dismissed, setDismissed] = useState<string | null>(null);
  const s = runSituation(detail, events, live);
  if (!s || s.key === dismissed) return null;
  const task = detail.header?.task;
  const rerun = task && task !== "goal" ? `#/new/${encodeURIComponent(task)}` : null;
  const budget = detail.unit?.budget?.budget_usd ?? (typeof detail.header?.budget_usd === "number" ? detail.header.budget_usd : null);

  const options: DecisionOption[] = [];
  if (s.actions.includes("require") && live) {
    options.push({ label: "Add requirement", suggested: true, onSelect: () => onRequest("require"),
      cost: "Add requirement steers the run at its next check and spends nothing extra." });
  }
  if (s.actions.includes("cancel") && live) {
    options.push({ label: "Stop run", onSelect: () => onRequest("cancel"),
      cost: "Stop run stops every unit now; finished work is kept and the run can be continued." });
  }
  if (s.actions.includes("rerun")) {
    options.push(rerun
      ? { label: "Re-run", suggested: true, href: rerun, cost: `Re-run starts the same task again${budget != null ? ` and can spend up to ${fmtCost(budget)}` : ""}.` }
      : { label: "Start a new run", suggested: true, href: "#/new", cost: "Start a new run opens the new-run dialog; nothing starts until you confirm." });
  }
  options.push({ label: "Keep as it is", onSelect: () => setDismissed(s.key), cost: "Keep as it is changes nothing and spends nothing." });

  return <DecisionCard kind={s.kind} title={s.title} body={s.body} options={options} />;
}
