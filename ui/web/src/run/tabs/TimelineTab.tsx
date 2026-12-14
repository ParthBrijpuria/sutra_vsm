// PLACEHOLDER (part A). Part D replaces this with the v2 Timeline tab (DESIGN.md §4.5).
// Until then: the v1 Timeline (list) and Canvas (event graph), toggled by ?view=list|canvas.
// The legacy route #/runs/<id>/canvas arrives here with view=canvas already in the query.
import { Canvas } from "../../components/Canvas";
import { Timeline } from "../../components/Timeline";
import { useQuery } from "../../lib/router";
import { Segmented } from "../../ui";
import type { RunTabProps } from "../types";

export function TimelineTab({ detail, events }: RunTabProps) {
  const [query, setQuery] = useQuery();
  const view = query.get("view") === "canvas" ? "canvas" : "list";
  return (
    <div className="rp-stack">
      <div className="rp-toolbar">
        <Segmented label="Timeline view" value={view} onChange={(v) => setQuery({ view: v === "list" ? null : v })}
          options={[{ value: "list", label: "List" }, { value: "canvas", label: "Canvas" }]} />
      </div>
      {view === "canvas" ? <div className="rp-canvas"><Canvas events={events} unit={detail.unit} /></div> : <Timeline events={events} />}
    </div>
  );
}
