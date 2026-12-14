// PLACEHOLDER (part A). Part D replaces this with the v2 live bar (DESIGN.md §3 "Live runs"):
// Answer (needs_human) · Add requirement · Cancel. It renders inside the sticky slot above the
// run tabs (RunPage), only while `live` is true or the run needs an answer.
import { Dot } from "../ui";
import type { RunTabProps } from "./types";

export function LiveBar({ detail, live }: RunTabProps) {
  const waiting = detail.unit?.status === "needs_human";
  if (!live && !waiting) return null;
  return (
    <div className="rp-livebar-placeholder" role="status">
      <Dot tone={waiting ? "warn" : "live"} />
      <span>{waiting ? "Waiting for your answer. Answer it on the Overview tab." : "Live. New events stream in as they happen."}</span>
    </div>
  );
}
