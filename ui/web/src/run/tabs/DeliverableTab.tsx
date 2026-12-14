// PLACEHOLDER (part A). Part D replaces this with the v2 Deliverable tab (DESIGN.md §4.8).
// Until then it renders the v1 DeliverablePane (files, web preview, zip).
// src/stage.test.tsx renders this tab for the deliverable tests (.deliverable selectors).
import { DeliverablePane } from "../../components/DeliverablePane";
import { runOutcome } from "../../lib/timeline";
import type { RunTabProps } from "../types";

export function DeliverableTab({ id, detail, events }: RunTabProps) {
  const closed = events.at(-1)?.type === "run_closed" ? events.at(-1)?.seq : undefined;
  return <DeliverablePane id={id} status={detail.unit?.status ?? runOutcome(events).status} closedAt={closed} />;
}
