// Timeline tab (DESIGN.md §4.5): List and Canvas views (?view=), the event stream grouped by
// unit, filters for text, unit, kind and "meaningful only" (all in the query), and a detail
// drawer per event (?ev=<seq>) with the full data and a link to the raw call.
import { Fragment, Suspense, useEffect, useMemo, useState } from "react";
import { lazyRetry } from "../../lib/lazyRetry";
import {
  Activity, BellRing, Box, ChevronLeft, ChevronRight, Circle, GitBranch, HeartPulse, ListFilter, MessageSquare, Network,
  ShieldAlert, ShieldCheck, User, Wallet, type LucideIcon,
} from "lucide-react";
import type { VsmEvent } from "../../api";
import { groupByUnit, type Row } from "../../lib/timeline";
import { useQuery } from "../../lib/router";
import { stagResolver, type STag as Tag } from "../../lib/stag";
import {
  Button, Checkbox, EmptyState, Icon, IconButton, Money, SearchInput, Segmented, Select, Sheet, Skeleton, STag,
} from "../../ui";
import { EventDetail, elapsedText } from "../EventDetail";
import { EVENT_KINDS, eventAction, eventKind, eventSummary, isErrorEvent, KIND_LABELS, shortUnit, type EventKind } from "../lib/events";
import { filterRows, filtersFromQuery, unitOptions } from "../lib/timelineView";
import type { RunTabProps } from "../types";
import "./rd-timeline.css";

const RunCanvas = lazyRetry(() => import("../timeline/RunCanvas").then((m) => ({ default: m.RunCanvas })));

const KIND_ICON: Record<EventKind, LucideIcon> = {
  calls: MessageSquare, audit: ShieldCheck, decisions: GitBranch, alarms: BellRing, health: HeartPulse,
  restructure: Network, budget: Wallet, guard: ShieldAlert, human: User, units: Box, other: Circle,
};
const PAGE = 400;

export function TimelineTab({ id, detail, events }: RunTabProps) {
  const [query, setQuery] = useQuery();
  const view = query.get("view") === "canvas" ? "canvas" : "list";
  return (
    <div className="rd-tl">
      <div className="rd-tl-bar">
        <Segmented label="Timeline view" value={view} onChange={(v) => setQuery({ view: v === "list" ? null : v, ev: null })}
          options={[{ value: "list", label: "List" }, { value: "canvas", label: "Canvas" }]} />
        {view === "list" && <Filters events={events} query={query} setQuery={setQuery} />}
      </div>
      {view === "canvas" ? (
        <Suspense fallback={<Skeleton height={480} width="100%" />}>
          <RunCanvas runId={id} events={events} unit={detail.unit} />
        </Suspense>
      ) : (
        <TimelineList runId={id} events={events} />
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

function TimelineList({ runId, events }: { runId: string; events: VsmEvent[] }) {
  const [query, setQuery] = useQuery();
  const f = filtersFromQuery(query);
  const [limit, setLimit] = useState(PAGE);
  const { rows, hidden, total } = useMemo(() => filterRows(events, f), [events, f.q, f.unit, f.kind, f.meaningful]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = rows.slice(0, limit);
  const groups = useMemo(() => groupByUnit(shown), [shown]);
  const titles = useMemo(() => new Map(unitOptions(events).map((u) => [u.id, u.label])), [events]);
  const tagOf = useMemo(() => stagResolver(events), [events]);
  const t0 = events[0]?.time;
  const selectedSeq = query.get("ev");
  const selIndex = selectedSeq == null ? -1 : rows.findIndex((r) => String(r.ev.seq) === selectedSeq);
  const selected: Row | undefined = selIndex >= 0 ? rows[selIndex] : selectedSeq != null ? findRow(events, selectedSeq) : undefined;
  const open = (r: Row | undefined) => setQuery({ ev: r ? String(r.ev.seq) : null });

  if (!events.length) return <EmptyState icon={Activity} title="No events yet." compact />;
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
                  <span className="rd-tl-gunit ui-mono">{g.unit ? (g.depth <= 1 && !g.parent ? "root" : shortUnit(g.unit)) : "run"}</span>
                  {g.unit && titles.get(g.unit) && <span className="rd-tl-gtitle">{titles.get(g.unit)!.replace(/^[^·]*· /, "")}</span>}
                  <span className="rd-tl-gline" aria-hidden />
                  <span className="ui-faint ui-mono">{g.rows.length}</span>
                </header>
              )}
              {g.rows.map((r, i) => {
                const prev = g.rows[i - 1]?.ev;
                const newCall = r.ev.call_id && r.ev.call_id !== prev?.call_id;
                return (
                  <Fragment key={r.ev.seq}>
                    {newCall && <CallHead ev={r.ev} events={events} />}
                    <EventRow row={r} t0={t0} tag={tagOf(r.ev)} selected={selected?.ev.seq === r.ev.seq} onOpen={() => open(r)} />
                  </Fragment>
                );
              })}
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

function CallHead({ ev, events }: { ev: VsmEvent; events: VsmEvent[] }) {
  const start = events.find((e) => e.type === "call_started" && e.call_id === ev.call_id);
  const d = start?.data ?? ev.data ?? {};
  const parts = [d.purpose, d.round != null && `R${d.round}`, ev.task_id, [d.engine, d.model].filter(Boolean).join(" ")].filter(Boolean);
  if (!parts.length) return null;
  return <div className="rd-tl-call ui-mono" role="presentation">{parts.join(" · ")}</div>;
}

function EventRow({ row, t0, tag, selected, onOpen }: { row: Row; t0?: string; tag: Tag; selected: boolean; onOpen: () => void }) {
  const { ev, result } = row;
  const kind = eventKind(ev);
  const err = isErrorEvent(ev, result);
  const cost = ev.type === "call_finished" ? ev.data?.cost_usd : undefined;
  const bash = ev.type === "tool_call" && ev.data?.tool === "Bash";
  return (
    <div role="listitem">
      <button type="button" className={"rd-tl-row" + (err ? " is-err" : "") + (selected ? " is-selected" : "") + (ev.meaningful ? "" : " is-quiet")}
        onClick={onOpen} aria-label={`${eventAction(ev)}: ${eventSummary(ev)}`}>
        <span className="rd-tl-time ui-mono">{elapsedText(t0, ev.time)}</span>
        <STag tag={tag} className="rd-tl-stag" />
        <span className={"rd-tl-kind rd-kind-" + kind} title={KIND_LABELS[kind]}><Icon icon={KIND_ICON[kind]} size={14} /></span>
        <span className="rd-tl-act" title={ev.type}>{eventAction(ev)}</span>
        <span className={"rd-tl-sum" + (bash ? " ui-mono" : "")}>{eventSummary(ev) || ev.summary}</span>
        <span className="rd-tl-end">
          {result?.data?.is_error && <span className="rd-tl-flag">error</span>}
          {cost != null && <Money value={cost} className="ui-faint" />}
        </span>
      </button>
    </div>
  );
}
