// The side sheet behind a clicked box: the events it stands for (up to the replay step), each with
// its S-tag colour, time and summary. Clicking one shows its data (EventDetail).
import { useMemo, useState } from "react";
import { STAG_NAME, stagVar } from "../../lib/stag";
import { Sheet } from "../../ui";
import { EventDetail } from "../EventDetail";
import { eventSummary } from "../lib/events";
import { shortId } from "./Diagram";
import { boxEvents, boxTag } from "./model";
import type { BoxRef, VsmEvent, VsmModel } from "./types";

const TITLES: Record<BoxRef["box"], string> = {
  S5: "S5 Identity", S4: "S4 Intelligence", S3: "S3 Control", "S3*": "S3* Audit", S2: "S2 Coordination",
  alarm: "Algedonic alarms", env: "Environment", s1: "S1",
};

const DESCRIBE: Record<BoxRef["box"], string> = {
  S5: "Charter, rulings, the functions table and the kernel's checks of choices and restructures.",
  S4: "Proposals, diagnoses, requirement changes and the activity model.",
  S3: "Budget, carves, commitments, health signals and the unit's choice.",
  "S3*": "Audit verdicts, review findings, spot checks and report mismatches.",
  S2: "The plan, interface proposals and decisions, registry versions and merges.",
  alarm: "Alarms raised, routed and resolved on this level.",
  env: "The part's own events.",
  s1: "The part's own events.",
};

export function EventSheet({ runId, events, cut, model, target, onClose }: {
  runId: string; events: VsmEvent[]; cut: number; model: VsmModel; target: BoxRef | null; onClose: () => void;
}) {
  const list = useMemo(() => (target ? boxEvents(events, model, target, cut) : []), [events, model, target, cut]);
  const [open, setOpen] = useState<number | null>(null);
  if (!target) return null;
  const u = model.units.get(target.unit);
  const item = target.item ? u?.s1.find((s) => s.key === target.item) : undefined;
  const title = `${item ? `S1 · ${item.title}` : TITLES[target.box]} · ${shortId(target.unit, model.rootId)}`;
  const t0 = events[0]?.time;
  return (
    <Sheet open onClose={() => { setOpen(null); onClose(); }} title={title} description={`${DESCRIBE[target.box]} ${list.length} event${list.length === 1 ? "" : "s"}.`} width={520} className="vsm-sheet">
      {list.length === 0 && <p className="ui-faint">Nothing here yet.</p>}
      <ol className="vsm-evlist">
        {list.map((e) => {
          const tag = boxTag(e);
          const v = stagVar(tag);
          const isOpen = open === e.seq;
          return (
            <li key={e.seq} className={isOpen ? "is-open" : ""}>
              <button type="button" className="vsm-ev" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : e.seq)}>
                <span className="vsm-ev-bar" style={{ background: v.fg }} aria-hidden />
                <span className="vsm-ev-tag" style={{ color: v.fg, background: v.bg }} title={STAG_NAME[tag]}>{tag === "none" ? "·" : tag}</span>
                <span className="vsm-ev-time ui-mono">{e.time.slice(11, 19)}</span>
                <span className="vsm-ev-type ui-mono">{e.type}</span>
                <span className="vsm-ev-sum">{safeSummary(e)}</span>
              </button>
              {isOpen && <div className="vsm-ev-detail"><EventDetail ev={e} runId={runId} t0={t0} /></div>}
            </li>
          );
        })}
      </ol>
    </Sheet>
  );
}

function safeSummary(e: VsmEvent): string {
  let s = "";
  try { s = eventSummary(e); } catch { s = ""; }
  s = (s || e.summary || "").split("\n")[0];
  return s.length > 160 ? s.slice(0, 159) + "…" : s;
}
