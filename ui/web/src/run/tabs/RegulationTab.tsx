// PLACEHOLDER (part A). Part D replaces this with the v2 Regulation tab (DESIGN.md §4.7).
// Until then it renders the v1 Regulation view (org tree, restructuring, alarms, S4/S5, functions table).
import { Activity } from "lucide-react";
import { Regulation } from "../../components/Regulation";
import { EmptyState } from "../../ui";
import { regulationTypes } from "../../lib/timeline";
import type { RunTabProps } from "../types";

export function RegulationTab({ detail, events }: RunTabProps) {
  const any = events.some((e) => regulationTypes.has(e.type) || (e.type === "unit_created" && e.data.path) || (e.type === "orggraph_version" && e.data?.op));
  if (!detail.unit || !any) return <EmptyState icon={Activity} title="No regulation signals yet: no alarms, health signals or restructures." compact />;
  return <Regulation unit={detail.unit} events={events} />;
}
