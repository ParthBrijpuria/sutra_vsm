// PLACEHOLDER (part A). Part C replaces this with the v2 Overview (DESIGN.md §4.3).
// Until then it renders the v1 unit view + the old sidebar, so nothing is lost.
// NOTE for C: src/stage.test.tsx "resume reconnects…" renders the default tab and expects a
// Questions textarea + form here, "Answered questions" after resume, and api.deliverable to be
// called twice (DeliverablePane below). If you drop any of these, move that assertion to the tab
// that now owns it (DESIGN.md §7 rules).
import { DeliverablePane } from "../../components/DeliverablePane";
import { Timeline } from "../../components/Timeline";
import { UnitView } from "../../components/UnitView";
import { runOutcome } from "../../lib/timeline";
import { RunContext } from "../RunDetails";
import type { RunTabProps } from "../types";

export function OverviewTab({ id, detail, events, resume }: RunTabProps) {
  const closed = events.at(-1)?.type === "run_closed" ? events.at(-1)?.seq : undefined;
  return (
    <div className="rp-legacy-split">
      <div className="rp-legacy-main">
        {detail.unit ? <UnitView unit={detail.unit} events={events} id={id} resume={resume} /> : <Timeline events={events} />}
      </div>
      <div className="rp-legacy-side">
        <DeliverablePane id={id} status={detail.unit?.status ?? runOutcome(events).status} closedAt={closed} />
        <RunContext detail={detail} events={events} />
      </div>
    </div>
  );
}
