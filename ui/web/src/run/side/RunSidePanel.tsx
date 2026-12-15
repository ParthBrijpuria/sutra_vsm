// Run side panel (DESIGN.md §4 "Run page"): beside the tab content on wide screens, below it on
// narrow ones. "Structure": the units as quiet rows (state dot, name, what it is doing, its tasks
// indented) with links to the VSM view and Organisation. "Plan & budget": spend against the
// budget, the root's parts with state dots and spend, and a one-line note. Derived from the run.
import { useMemo } from "react";
import { ArrowRight } from "lucide-react";
import type { RunDetail, VsmEvent } from "../../api";
import { runHref } from "../../lib/router";
import { Dot, fmtCost, Icon, Meter, statusLabel } from "../../ui";
import { indexUnits } from "../rc/model";
import { dotTone, runPlan, structureRows } from "./model";
import "./side.css";

const MAX_TASKS = 6;

export function RunSidePanel({ id, detail, events, live }: { id: string; detail: RunDetail; events: VsmEvent[]; live: boolean }) {
  const idx = useMemo(() => indexUnits(detail.unit), [detail.unit]);
  const rows = useMemo(() => structureRows(detail, events, idx), [detail, events, idx]);
  const plan = useMemo(() => runPlan(detail, events, idx, live), [detail, events, idx, live]);
  return (
    <div className="rs">
      <section className="rs-sec" aria-labelledby="rs-structure">
        <h2 className="rs-title" id="rs-structure">Structure</h2>
        {rows.length ? (
          <ul className="rs-units" aria-label="Units">
            {rows.map((r) => (
              <li key={r.id} className="rs-unit" style={{ ["--rs-depth" as string]: r.depth }} data-unit={r.id}>
                <div className="rs-row" title={`${r.short} · ${statusLabel(r.status)}`}>
                  <Dot tone={dotTone(r.status)} attention={r.status === "needs_human"} label={statusLabel(r.status)} />
                  <span className="rs-name">{r.name}</span>
                  <span className="rs-doing">{r.paused ? "paused at checkpoint" : r.doing}</span>
                </div>
                {!!r.tasks.length && (
                  <ul className="rs-tasks" aria-label={`Tasks of ${r.name}`}>
                    {r.tasks.slice(0, MAX_TASKS).map((t) => (
                      <li key={t.id} className="rs-row rs-task">
                        <Dot tone={dotTone(t.status)} label={statusLabel(t.status)} />
                        <span className="rs-name">{t.title}</span>
                        {t.worker && <span className="rs-doing">{t.worker}</span>}
                      </li>
                    ))}
                    {r.tasks.length > MAX_TASKS && <li className="rs-more">{r.tasks.length - MAX_TASKS} more tasks</li>}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="rs-note">A plain run: one worker, no units.</p>
        )}
        <div className="rs-links">
          <a href={runHref(id, "vsm")}>Open VSM view <Icon icon={ArrowRight} size={14} /></a>
          <a href={runHref(id, "organisation")}>Open organisation <Icon icon={ArrowRight} size={14} /></a>
        </div>
      </section>

      <section className="rs-sec" aria-labelledby="rs-plan">
        <h2 className="rs-title" id="rs-plan">Plan &amp; budget</h2>
        {(plan.spent != null || plan.budget != null) && (
          <div className="rs-budget">
            <Meter value={plan.spent} max={plan.budget} width="100%" showText={false} />
            <span className="rs-money ui-mono">{fmtCost(plan.spent)}{plan.budget != null && <span className="rs-faint"> of {fmtCost(plan.budget)}</span>}</span>
          </div>
        )}
        {!!plan.parts.length && (
          <ul className="rs-parts" aria-label={plan.kind === "units" ? "Units the work was divided into" : "Tasks"}>
            {plan.parts.map((p) => (
              <li key={p.id} className="rs-row rs-part">
                <Dot tone={dotTone(p.status)} attention={p.status === "needs_human"} label={statusLabel(p.status)} />
                <span className="rs-name">{p.title}</span>
                {(p.spent != null || p.carved != null) && (
                  <span className="rs-doing ui-mono">{fmtCost(p.spent)}{p.carved != null && ` / ${fmtCost(p.carved)}`}</span>
                )}
              </li>
            ))}
          </ul>
        )}
        <p className="rs-note">{plan.note}</p>
      </section>
    </div>
  );
}
