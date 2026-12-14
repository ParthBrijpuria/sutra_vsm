// PLACEHOLDER (part A). Part C replaces this with the v2 Organisation tab (DESIGN.md §4.4).
// Until then it renders the v1 Unfold (org tree + inspector) or Delegation (task lanes) views.
import { Network } from "lucide-react";
import { Delegation } from "../../components/Delegation";
import { Unfold } from "../../components/Unfold";
import { CharterCard, Checks } from "../../components/UnitView";
import { EmptyState } from "../../ui";
import type { RunTabProps } from "../types";

export function OrganisationTab({ detail, events }: RunTabProps) {
  const u = detail.unit;
  if (u?.work_mode?.mode === "unfold" && u.org) {
    return (
      <Unfold unit={u} org={u.org} events={events} inspect={(child) => (
        <>
          {child.charter && <CharterCard charter={child.charter} removed={child.invented_scope} />}
          <article className="unit-card"><h2>Child audit</h2><Checks checks={child.checks} /></article>
        </>
      )} />
    );
  }
  if (u?.work_mode?.mode === "delegate") return <Delegation unit={u} time={events.at(-1)?.time} />;
  return (
    <EmptyState
      icon={Network}
      title={u ? "Single unit: this run did the work itself (execute mode)." : "Plain run: no organisation."}
    />
  );
}
