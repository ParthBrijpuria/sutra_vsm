// PLACEHOLDER (part A). Part C replaces this with the v2 Decisions tab (DESIGN.md §4.6).
// Until then: the work-mode decision, v1 Restructuring chains, and the decision events as a timeline.
import { Scale } from "lucide-react";
import { Restructuring } from "../../components/Restructuring";
import { Timeline } from "../../components/Timeline";
import { EmptyState } from "../../ui";
import { DECISION_TYPES } from "../model";
import type { RunTabProps } from "../types";

export function DecisionsTab({ detail, events }: RunTabProps) {
  const wm = detail.unit?.work_mode;
  const decisions = events.filter((e) => DECISION_TYPES.has(e.type));
  return (
    <div className="unit-view">
      {wm && (
        <div className="unit-card" data-testid="work-mode">
          S3 work mode · <strong>{wm.mode}</strong>
          {wm.requested !== "auto" ? ` (asked for ${wm.requested})` : ""} · <span className="muted">{wm.reason}</span>
        </div>
      )}
      <Restructuring events={events} />
      {decisions.length ? <Timeline events={decisions} /> : !wm && <EmptyState icon={Scale} title="No decisions recorded yet." compact />}
    </div>
  );
}
