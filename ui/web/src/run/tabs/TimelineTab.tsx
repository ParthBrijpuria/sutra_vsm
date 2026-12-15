// Timeline tab (DESIGN.md §4, Run page): List and Canvas views (?view=). The list reads one quiet line
// per step: the S-tag of who did it (grouped under the unit), a plain line of what happened, and the
// time. A finished model call collapses to one line with a tick; only the newest running line sweeps;
// lines that arrive live rise in. Filters (text, unit, kind, "meaningful only") sit behind one control
// and live in the query. Every line opens the detail drawer (?ev=<seq>) with the full data.
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { lazyRetry } from "../../lib/lazyRetry";
import { Activity, ChevronDown, ChevronLeft, ChevronRight, ListFilter } from "lucide-react";
import type { VsmEvent } from "../../api";
import { elapsed, groupByUnit, type Row } from "../../lib/timeline";
import { useQuery } from "../../lib/router";
import { stagResolver, type STag as Tag } from "../../lib/stag";
import {
  Button, Checkbox, Dot, EmptyState, Icon, IconButton, SearchInput, Segmented, Select, Sheet, Skeleton, STag,
} from "../../ui";
import { EventDetail } from "../EventDetail";
import { EVENT_KINDS, eventAction, eventKind, KIND_LABELS, shortUnit, type EventKind } from "../lib/events";
import { buildSteps, callIndex, newestRunning, stepLine, type Step } from "../lib/steps";
import { filterRows, filtersFromQuery, unitOptions } from "../lib/timelineView";
import type { RunTabProps } from "../types";
import "./rd-timeline.css";

const RunCanvas = lazyRetry(() => import("../timeline/RunCanvas").then((m) => ({ default: m.RunCanvas })));

const PAGE = 400;

export function TimelineTab({ id, detail, events, live }: RunTabProps) {
  const [query, setQuery] = useQuery();
  const view = query.get("view") === "canvas" ? "canvas" : "list";
  const f = filtersFromQuery(query);
  const active = !!(f.q || f.unit || f.kind || !f.meaningful);
  const [open, setOpen] = useState(active);
  useEffect(() => { if (active) setOpen(true); }, [active]);
  return (
    <div className="rd-tl">
      <div className="rd-tl-bar">
        <Segmented label="Timeline view" value={view} onChange={(v) => setQuery({ view: v === "list" ? null : v, ev: null })}
          options={[{ value: "list", label: "List" }, { value: "canvas", label: "Canvas" }]} />
        {view === "list" && (
          <Button size="sm" variant="secondary" className="rd-tl-ftoggle" icon={<Icon icon={ListFilter} />}
            aria-expanded={open} aria-controls="rd-tl-filters" onClick={() => setOpen(!open)}>
            {active ? "Filtered" : "Filter"}
          </Button>
        )}
      </div>
      {view === "list" && open && (
        <div className="rd-tl-filters" id="rd-tl-filters" role="group" aria-label="Timeline filters">
          <Filters events={events} query={query} setQuery={setQuery} />
        </div>
      )}
      {view === "canvas" ? (
        <Suspense fallback={<Skeleton height={480} width="100%" />}>
          <RunCanvas runId={id} events={events} unit={detail.unit} />
        </Suspense>
      ) : (
        <TimelineList runId={id} events={events} live={live} />
      )}
    </div>
  );
}

function Filters({ events, query, setQuery }: { events: VsmEvent[]; query: URLSearchParams; setQuery: (q: Record<string, string | null>) => void }) {
  const f = filtersFromQuery(query);
  const [text, setText] = useState(f.q);
  useEffect(() => setText(f.q), [f.q]);
  useEffect(() => {
    if (text === f.q) return;
    const t = setTimeout(() => setQuery({ q: text || null }), 150);
    return () => clearTimeout(t);
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  const units = useMemo(() => unitOptions(events), [events]);
  const kinds = useMemo(() => {
    const c = new Map<EventKind, number>();
    for (const e of events) c.set(eventKind(e), (c.get(eventKind(e)) ?? 0) + 1);
    return c;
  }, [events]);
  const active = !!(f.q || f.unit || f.kind || !f.meaningful);
  return (
    <>
      <SearchInput size="sm" placeholder="Filter events" aria-label="Filter events" value={text}
        onChange={(e) => setText(e.target.value)} wrapperClassName="rd-tl-search" />
      {units.length > 1 && (
        <Select size="sm" aria-label="Unit" value={f.unit ?? ""} onChange={(e) => setQuery({ unit: e.target.value || null })}>
          <option value="">All units</option>
          {units.map((u) => <option key={u.id} value={u.id}>{"  ".repeat(Math.max(0, u.depth))}{u.label}</option>)}
        </Select>
      )}
      <Select size="sm" aria-label="Kind" value={f.kind ?? ""} onChange={(e) => setQuery({ kind: e.target.value || null })}>
        <option value="">All kinds</option>
        {EVENT_KINDS.filter((k) => kinds.get(k)).map((k) => <option key={k} value={k}>{KIND_LABELS[k]} · {kinds.get(k)}</option>)}
      </Select>
      <Checkbox label="Meaningful only" checked={f.meaningful} onChange={(e) => setQuery({ meaningful: e.target.checked ? null : "0" })} />
      {active && <Button size="sm" variant="ghost" onClick={() => setQuery({ q: null, unit: null, kind: null, meaningful: null })}>Clear</Button>}
    </>
  );
}

function TimelineList({ runId, events, live }: { runId: string; events: VsmEvent[]; live: boolean }) {
  const [query, setQuery] = useQuery();
  const f = filtersFromQuery(query);
  const [limit, setLimit] = useState(PAGE);
  // Lines whose rows arrive after the first render rise in; the first render stays still.
  const born = useRef<number | null>(null);
  if (born.current === null) born.current = events.reduce((m, e) => Math.max(m, e.seq), -1);
  const { rows, hidden, total } = useMemo(() => filterRows(events, f), [events, f.q, f.unit, f.kind, f.meaningful]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = useMemo(() => rows.slice(0, limit), [rows, limit]);
  const calls = useMemo(() => callIndex(events), [events]);
  const groups = useMemo(() => groupByUnit(shown).map((g) => ({ ...g, steps: buildSteps(g.rows, calls, live) })), [shown, calls, live]);
  const sweeping = useMemo(() => (live ? newestRunning(groups.map((g) => g.steps)) : null), [groups, live]);
  const titles = useMemo(() => new Map(unitOptions(events).map((u) => [u.id, u.label])), [events]);
  const tagOf = useMemo(() => stagResolver(events), [events]);
  const t0 = events[0]?.time;
  const selectedSeq = query.get("ev");
  const selIndex = selectedSeq == null ? -1 : rows.findIndex((r) => String(r.ev.seq) === selectedSeq);
  const selected: Row | undefined = selIndex >= 0 ? rows[selIndex] : selectedSeq != null ? findRow(events, selectedSeq) : undefined;
  const open = (r: Row | undefined) => setQuery({ ev: r ? String(r.ev.seq) : null });

  if (!events.length) return <EmptyState icon={Activity} title="Nothing has happened yet." compact />;
  return (
    <>
      <div className="rd-tl-count" aria-live="polite">
        <span className="ui-mono">{rows.length}</span> of <span className="ui-mono">{total}</span> events
        {hidden > 0 && (
          <> · <button type="button" className="rd-link" onClick={() => setQuery({ meaningful: "0" })}>{hidden} more hidden, show all</button></>
        )}
      </div>
      {!rows.length ? (
        <EmptyState icon={ListFilter} title="No events match these filters." compact
          action={<Button size="sm" onClick={() => setQuery({ q: null, unit: null, kind: null, meaningful: null })}>Clear filters</Button>} />
      ) : (
        <div className="rd-tl-list" role="list" aria-label="Events">
          {groups.map((g) => (
            <section key={g.unit ?? "_run"} className="rd-tl-group" style={{ ["--rd-depth" as string]: Math.max(0, g.depth - 1) }}>
              {(groups.length > 1 || g.unit) && (
                <header className="rd-tl-ghead">
                  <span className="rd-tl-gunit" title={g.unit ?? undefined}>{g.unit ? (g.depth <= 1 && !g.parent ? "root" : shortUnit(g.unit)) : "run"}</span>
                  {g.unit && titles.get(g.unit)?.includes(" · ") && <span className="rd-tl-gtitle">{titles.get(g.unit)!.replace(/^[^·]*· /, "")}</span>}
                </header>
              )}
              {g.steps.map((s) => (
                <StepLine key={s.key} step={s} t0={t0} tag={tagOf(s.head.ev)} tagOf={tagOf} sweep={s.key === sweeping}
                  fresh={s.rows[0].ev.seq > (born.current ?? -1)} doneFresh={s.head.ev.seq > (born.current ?? -1)}
                  selectedSeq={selected?.ev.seq} onOpen={open} />
              ))}
            </section>
          ))}
          {rows.length > limit && (
            <div className="rd-tl-more">
              <Button size="sm" onClick={() => setLimit(limit + PAGE)}>Show {Math.min(PAGE, rows.length - limit)} more</Button>
              <span className="ui-faint">{rows.length - limit} not shown</span>
            </div>
          )}
        </div>
      )}
      <Sheet open={!!selected} onClose={() => open(undefined)} width={560}
        title={selected ? eventAction(selected.ev) : ""}
        footer={selected && (
          <div className="rd-tl-nav">
            <IconButton label="Previous event" icon={<Icon icon={ChevronLeft} />} disabled={selIndex <= 0} onClick={() => open(rows[selIndex - 1])} />
            <span className="ui-faint ui-mono">{selIndex >= 0 ? `${selIndex + 1} / ${rows.length}` : "#" + selected.ev.seq}</span>
            <IconButton label="Next event" icon={<Icon icon={ChevronRight} />} disabled={selIndex < 0 || selIndex >= rows.length - 1} onClick={() => open(rows[selIndex + 1])} />
          </div>
        )}>
        {selected && <EventDetail ev={selected.ev} result={selected.result} runId={runId} t0={t0} tag={tagOf(selected.ev)} />}
      </Sheet>
    </>
  );
}

function findRow(events: VsmEvent[], seq: string): Row | undefined {
  const ev = events.find((e) => String(e.seq) === seq);
  return ev ? { ev } : undefined;
}

/** The green check that draws itself (motion.css .mo-tick) when the step finishes live. */
export function Tick({ animate }: { animate?: boolean }) {
  return (
    <svg className={"rd-tl-tick" + (animate ? " mo-tick" : "")} width="16" height="16" viewBox="0 0 16 16" role="img" aria-label="done">
      <path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Marker({ step, sweep, animate }: { step: Step; sweep: boolean; animate: boolean }) {
  switch (step.state) {
    case "done": return <Tick animate={animate} />;
    case "running": return sweep ? <Dot tone="live" label="working" /> : <Dot tone="ok" label="working" />;
    case "failed":
    case "error": return <Dot tone="err" label="went wrong" />;
    case "stopped": return <Dot tone="neutral" label="stopped" />;
    default: return null;
  }
}

function StepLine({ step, t0, tag, tagOf, sweep, fresh, doneFresh, selectedSeq, onOpen }: {
  step: Step; t0?: string; tag: Tag; tagOf: (e: VsmEvent) => Tag; sweep: boolean; fresh: boolean; doneFresh: boolean;
  selectedSeq?: number; onOpen: (r: Row) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const { head } = step;
  const inner = step.kind === "call" ? step.rows : [];
  const selected = step.rows.some((r) => r.ev.seq === selectedSeq);
  const bash = step.kind === "event" && head.ev.type === "tool_call" && head.ev.data?.tool === "Bash";
  const cls = "rd-tl-row" + (step.state === "error" || step.state === "failed" ? " is-err" : "") + (selected ? " is-selected" : "") +
    (step.kind === "event" && !head.ev.meaningful ? " is-quiet" : "");
  return (
    <div role="listitem" className={"rd-tl-step" + (fresh ? " mo-rise" : "")}>
      <div className="rd-tl-line">
        <button type="button" className={cls} data-action={step.kind === "call" ? "call" : eventAction(head.ev)} onClick={() => onOpen(head)} aria-label={`${step.text}${step.note ? ` · ${step.note}` : ""}`}
          title={step.kind === "call" ? undefined : eventAction(head.ev)}>
          <span className="rd-tl-mark"><Marker step={step} sweep={sweep} animate={doneFresh} /></span>
          <STag tag={tag} className="rd-tl-stag" />
          <span className="rd-tl-text">
            <span className={"rd-tl-sum" + (bash ? " ui-mono" : "") + (sweep ? " mo-sweep" : "")}>{step.text}</span>
            {step.note && <span className="rd-tl-note"> · {step.note}</span>}
          </span>
          <span className="rd-tl-time ui-mono">{elapsed(t0, head.ev.time)}</span>
        </button>
        {inner.length > 1 && (
          <IconButton size="sm" className={"rd-tl-expand" + (expanded ? " is-open" : "")} label={expanded ? "Hide the steps inside" : `Show the ${inner.length} steps inside`}
            icon={<Icon icon={ChevronDown} />} aria-expanded={expanded} onClick={() => setExpanded(!expanded)} />
        )}
      </div>
      {expanded && (
        <div className="rd-tl-inner" role="list" aria-label="Inside this call">
          {inner.map((r) => (
            <div role="listitem" key={r.ev.seq}>
              <button type="button" className={"rd-tl-row rd-tl-sub" + (r.ev.seq === selectedSeq ? " is-selected" : "") + (r.ev.meaningful ? "" : " is-quiet")}
                onClick={() => onOpen(r)} title={eventAction(r.ev)}>
                <span className="rd-tl-mark" />
                <STag tag={tagOf(r.ev)} className="rd-tl-stag" />
                <span className="rd-tl-text"><span className={"rd-tl-sum" + (r.ev.type === "tool_call" && r.ev.data?.tool === "Bash" ? " ui-mono" : "")}>{stepLine(r.ev, r.result)}</span></span>
                <span className="rd-tl-time ui-mono">{elapsed(t0, r.ev.time)}</span>
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
