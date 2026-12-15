// Raw tab (DESIGN.md §4.9): every model call (a row opens its raw engine log), the run header
// (engine versions, permissions), guard blocks and the full event JSON, paged.
import { choicePhrase, toolOf } from "../../lib/choice";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, ExternalLink, ShieldCheck } from "lucide-react";
import type { RunDetail, VsmEvent } from "../../api";
import { fmtCost, fmtTokens } from "../../ui/format";
import {
  Badge, Button, Callout, CodeBlock, Duration, EmptyState, Icon, IconButton, KeyValue, Money, SearchInput, Section, Select, Sheet, Skeleton,
  STag, StatusBadge, Stat, Table, Tokens, type Column,
} from "../../ui";
import { permissionText } from "../RunDetails";
import { EventDetail, rawCallHref } from "../EventDetail";
import { callRows, GUARD_TYPES, type CallRow } from "../lib/calls";
import { eventAction, eventSummary, shortUnit } from "../lib/events";
import { runOutcome } from "../../lib/timeline";
import { STAGS, type STag as Tag } from "../../lib/stag";
import type { RunTabProps } from "../types";
import "./rd-raw.css";

export function RawTab({ id, detail, events }: RunTabProps) {
  const calls = useMemo(() => callRows(detail, events), [detail, events]);
  const [call, setCall] = useState<CallRow | null>(null);
  const [eventSeq, setEventSeq] = useState<number | null>(null);
  const inspected = eventSeq != null ? events.find((e) => e.seq === eventSeq) : undefined;
  const multiUnit = new Set(calls.map((c) => c.unit_id)).size > 1;
  return (
    <div className="rd-raw">
      <Totals calls={calls} events={events} />
      <Section title="Calls" description={`${calls.length} model ${calls.length === 1 ? "call" : "calls"}. Open one for its raw engine log.`}>
        <CallsTable calls={calls} multiUnit={multiUnit} onOpen={setCall} />
      </Section>
      <Section title="Run header" description="Engine, versions and permissions as recorded when the run started.">
        <Header detail={detail} />
      </Section>
      <Section title="Guard blocks" description="Actions the kernel's guard or the engine's permission layer stopped.">
        <GuardBlocks detail={detail} events={events} onOpen={setEventSeq} />
      </Section>
      <Section title="Events" description="The full event log as JSON.">
        <EventJson events={events} onOpen={setEventSeq} />
      </Section>
      <Sheet open={!!call} onClose={() => setCall(null)} width={720}
        title={call ? `${call.purpose}${call.round != null ? " · R" + call.round : ""}${call.task_id ? " · " + call.task_id : ""}` : ""}
        description={call ? `${shortUnit(call.unit_id)} · ${[call.engine, call.model].filter(Boolean).join(" · ")}` : undefined}>
        {call && <RawLog runId={id} call={call} />}
      </Sheet>
      <Sheet open={!!inspected} onClose={() => setEventSeq(null)} width={560} title={inspected ? eventAction(inspected) : ""}>
        {inspected && <EventDetail ev={inspected} runId={id} t0={events[0]?.time} />}
      </Sheet>
    </div>
  );
}

function Totals({ calls, events }: { calls: CallRow[]; events: VsmEvent[] }) {
  const o = runOutcome(events);
  const cost = o.cost ?? calls.reduce((n, c) => n + (c.cost_usd ?? 0), 0);
  // Same rule as each call row: input counts uncached + cache-read + cache-write tokens.
  const t = o.tokens as Record<string, unknown> | undefined;
  const tin = t?.input_tokens != null
    ? ["input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"].reduce((n, k) => n + (Number(t[k]) || 0), 0)
    : calls.reduce((n, c) => n + (c.tokens_in ?? 0), 0);
  const tout = o.tokens?.output_tokens ?? calls.reduce((n, c) => n + (c.tokens_out ?? 0), 0);
  const turns = o.turns ?? calls.reduce((n, c) => n + (c.turns ?? 0), 0);
  const time = calls.reduce((n, c) => n + (c.duration_s ?? 0), 0);
  return (
    <div className="ui-stat-grid" role="group" aria-label="Run totals">
      <Stat label="Calls" value={calls.length} sub={`${calls.filter((c) => c.status && c.status !== "ok").length} not ok`} />
      <Stat label="Cost (est.)" value={<span className="ui-mono">{fmtCost(cost)}</span>} />
      <Stat label="Tokens in / out" value={<span className="ui-mono">{fmtTokens(tin)} / {fmtTokens(tout)}</span>} sub="input includes cache" />
      <Stat label="Turns · agent time" value={turns} sub={<Duration seconds={time} />} />
    </div>
  );
}

function CallsTable({ calls, multiUnit, onOpen }: { calls: CallRow[]; multiUnit: boolean; onOpen: (c: CallRow) => void }) {
  const cols: Column<CallRow>[] = [
    { key: "n", header: "#", numeric: true, width: 48, cell: (c) => c.n, sortValue: (c) => c.n },
    ...(multiUnit ? [{ key: "unit", header: "Unit", mono: true, cell: (c: CallRow) => <span title={c.unit_id ?? ""}>{shortUnit(c.unit_id) === c.unit_id ? "root" : shortUnit(c.unit_id)}</span>, sortValue: (c: CallRow) => c.unit_id }] : []),
    { key: "purpose", header: "Purpose", cell: (c) => (
      <span className="rd-raw-purpose">{c.purpose}{c.round != null && <span className="ui-faint"> · R{c.round}</span>}{c.task_id && <span className="ui-faint ui-mono"> · {c.task_id}{c.worker ? "/" + c.worker : ""}</span>}</span>
    ), sortValue: (c) => c.purpose },
    { key: "vsm", header: "VSM", cell: (c) => c.vsm ? (isTag(c.vsm) ? <STag tag={c.vsm} title={c.vsmInferred ? `${c.vsm} · inferred from the purpose` : undefined} />
      : <span title={c.vsmInferred ? "inferred from the purpose" : undefined}>{c.vsm}</span>) : <span className="ui-faint">–</span>, sortValue: (c) => c.vsm },
    { key: "model", header: "Engine · model", mono: true, hideOnMobile: true, cell: (c) => [c.engine, c.model].filter(Boolean).join(" · ") || "–" },
    { key: "turns", header: "Turns", numeric: true, cell: (c) => c.turns ?? "–", sortValue: (c) => c.turns },
    { key: "cost", header: "Cost", numeric: true, cell: (c) => <Money value={c.cost_usd} />, sortValue: (c) => c.cost_usd },
    { key: "dur", header: "Time", numeric: true, hideOnMobile: true, cell: (c) => <Duration seconds={c.duration_s} />, sortValue: (c) => c.duration_s },
    { key: "status", header: "Status", cell: (c) => <StatusBadge status={c.status} />, sortValue: (c) => c.status ?? "" },
  ];
  return <Table columns={cols} rows={calls} rowKey={(c) => c.call_id} caption="Calls" onRowClick={onOpen} dense
    empty={<EmptyState title="No model calls yet." compact />} />;
}

const isTag = (v: string): v is Tag => (STAGS as string[]).includes(v);

const LOG_LINES = 1500;

function RawLog({ runId, call }: { runId: string; call: CallRow }) {
  const url = rawCallHref(runId, call.call_id);
  const [state, setState] = useState<{ text?: string; err?: string }>({});
  useEffect(() => {
    let active = true;
    fetch(url)
      .then(async (r) => { if (!r.ok) throw new Error(`${r.status} ${await r.text()}`); return r.text(); })
      .then((text) => active && setState({ text }), (e) => active && setState({ err: String(e.message ?? e) }));
    return () => { active = false; };
  }, [url]);
  const lines = state.text?.split("\n").filter(Boolean) ?? [];
  return (
    <div className="rd-raw-log">
      <KeyValue items={[
        { label: "Call", value: call.call_id, mono: true },
        { label: "Status", value: <StatusBadge status={call.status} /> },
        { label: "Cost · turns", value: <span className="ui-mono">{fmtCost(call.cost_usd)} · {call.turns ?? "–"}</span> },
        { label: "Tokens in / out", value: <span><Tokens value={call.tokens_in} /> / <Tokens value={call.tokens_out} /></span> },
      ]} />
      <Button size="sm" href={url} target="_blank" rel="noreferrer" iconRight={<Icon icon={ExternalLink} size={14} />}>Open raw log</Button>
      {state.err ? <Callout tone="err" title="Couldn’t load the raw log.">{state.err}</Callout>
        : state.text == null ? <Skeleton height={240} width="100%" />
        : !lines.length ? <EmptyState title="The raw log is empty (it may have been cleaned up)." compact />
        : <CodeBlock code={lines.slice(0, LOG_LINES).join("\n")} title={`${call.engine ?? "engine"} JSONL · ${lines.length} lines${lines.length > LOG_LINES ? ` (first ${LOG_LINES})` : ""}`} maxHeight="calc(100vh - 340px)" />}
    </div>
  );
}

function Header({ detail }: { detail: RunDetail }) {
  const h = detail.header ?? {};
  const commits = h.commits ?? {};
  const sha = (c: any) => (c?.commit ? String(c.commit).slice(0, 7) : "uncommitted") + (c?.dirty ? "*" : "");
  const perm = h.permission ?? {};
  const list = (label: string, items: unknown) => Array.isArray(items) && items.length
    ? <details className="rd-raw-list"><summary>{items.length} {label}</summary><ul>{items.map((x, i) => <li key={i} className="ui-mono">{String(x)}</li>)}</ul></details>
    : <span className="ui-faint">none</span>;
  const items: [ReactNode, ReactNode][] = [
    ["Run", <span className="ui-mono">{detail.run_id}</span>],
    ["Engine", <span className="ui-mono">{[h.engine, h.cli_version].filter(Boolean).join(" · ") || "–"}</span>],
    ["Model requested", <span className="ui-mono">{h.model_requested ?? "–"}</span>],
    ...(h.roles ? [["Roles", <span className="ui-mono">{Object.entries(h.roles as Record<string, string>).map(([k, v]) => `${k}: ${v}`).join(" · ")}</span>] as [ReactNode, ReactNode]] : []),
    ["Run kind", <span>{[h.mode, h.work_mode_requested && h.work_mode_requested !== "auto" && `asked to ${choicePhrase(toolOf(h.work_mode_requested))}`].filter(Boolean).join(" · ") || "–"}</span>],
    ["Permissions", <span>{permissionText(perm)}</span>],
    ...(perm.allowed ? [["Allowed", list("allowed rules", perm.allowed)] as [ReactNode, ReactNode]] : []),
    ...(perm.denied ? [["Denied", list("denied rules", perm.denied)] as [ReactNode, ReactNode]] : []),
    ["Executor", <span className="ui-mono">{[h.executor, h.image_digest].filter(Boolean).join(" · ") || "–"}</span>],
    ["Versions", <span className="ui-mono">project {sha(commits.project)} · task {sha(commits.task)} · roles {sha(commits.roles)}</span>],
    ["Host", <span className="ui-mono">{h.host ? `python ${h.host.python} · ${h.host.platform}` : "–"}</span>],
    ...(h.retry_of ? [["Attempt", <span>{h.attempt} · retry of <a href={`#/runs/${h.retry_of}`} className="ui-mono">{String(h.retry_of).slice(0, 8)}</a></span>] as [ReactNode, ReactNode]] : []),
  ];
  return (
    <div className="rd-raw-header">
      <KeyValue items={items} />
      <details className="rd-raw-json">
        <summary>Header JSON</summary>
        <CodeBlock code={JSON.stringify(h, null, 2)} title="header.json" maxHeight={480} />
      </details>
    </div>
  );
}

function GuardBlocks({ detail, events, onOpen }: { detail: RunDetail; events: VsmEvent[]; onOpen: (seq: number) => void }) {
  const blocks = events.filter((e) => GUARD_TYPES.has(e.type));
  const folded = (detail.unit?.guard_blocks ?? []).filter((g) => !blocks.some((b) => b.seq === g.seq));
  if (!blocks.length && !folded.length) return <EmptyState icon={ShieldCheck} title="Nothing was blocked." compact />;
  const cols: Column<VsmEvent>[] = [
    { key: "seq", header: "#", numeric: true, width: 64, cell: (e) => e.seq },
    { key: "unit", header: "Unit", mono: true, cell: (e) => (shortUnit(e.unit_id) === e.unit_id ? "root" : shortUnit(e.unit_id)) },
    { key: "kind", header: "Kind", cell: (e) => <Badge tone={e.type === "guard_blocked" ? "err" : "warn"}>{e.type === "permission_denied" ? `denied ${e.data?.tool ?? ""}` : String(e.data?.kind ?? e.type).replaceAll("_", " ")}</Badge> },
    { key: "what", header: "What", cell: (e) => <span className="rd-raw-what">{e.data?.reason ?? e.data?.path ?? e.data?.message ?? eventSummary(e)}</span> },
  ];
  return (
    <div className="rd-raw-stack">
      {blocks.length > 0 && <Table columns={cols} rows={blocks} rowKey={(e) => String(e.seq)} caption="Guard blocks" onRowClick={(e) => onOpen(e.seq)} dense />}
      {folded.map((g) => <Callout key={g.seq} tone="err" title={`#${g.seq} · ${g.kind}`}>{g.reason}</Callout>)}
    </div>
  );
}

const PAGE = 50;

function EventJson({ events, onOpen }: { events: VsmEvent[]; onOpen: (seq: number) => void }) {
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const types = useMemo(() => [...new Set(events.map((e) => e.type))].sort(), [events]);
  const rows = useMemo(() => {
    const needle = q.toLowerCase();
    return events.filter((e) => (!type || e.type === type) && (!needle || JSON.stringify(e).toLowerCase().includes(needle)));
  }, [events, type, q]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const p = Math.min(page, pages - 1);
  const slice = rows.slice(p * PAGE, p * PAGE + PAGE);
  return (
    <div className="rd-raw-stack">
      <div className="rd-raw-tools">
        <SearchInput size="sm" placeholder="Search event JSON" aria-label="Search event JSON" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} wrapperClassName="rd-raw-search" />
        <Select size="sm" aria-label="Event type" value={type} onChange={(e) => { setType(e.target.value); setPage(0); }}>
          <option value="">All types · {events.length}</option>
          {types.map((t) => <option key={t} value={t}>{t}</option>)}
        </Select>
        <span className="rd-raw-pager">
          <IconButton label="Previous page" icon={<Icon icon={ChevronLeft} />} disabled={p === 0} onClick={() => setPage(p - 1)} />
          <span className="ui-mono ui-faint">{rows.length ? `${p * PAGE + 1}–${Math.min(rows.length, (p + 1) * PAGE)} of ${rows.length}` : "0"}</span>
          <IconButton label="Next page" icon={<Icon icon={ChevronRight} />} disabled={p >= pages - 1} onClick={() => setPage(p + 1)} />
        </span>
      </div>
      {!slice.length ? <EmptyState title="No events match." compact /> : (
        <ol className="rd-raw-events">
          {slice.map((e) => (
            <li key={e.seq}>
              <details className="rd-raw-ev">
                <summary>
                  <span className="ui-mono ui-faint">#{e.seq}</span>
                  <span className="ui-mono rd-raw-type">{e.type}</span>
                  <span className="rd-raw-sum">{eventSummary(e) || e.summary}</span>
                  <button type="button" className="rd-link rd-raw-open" onClick={(ev) => { ev.preventDefault(); onOpen(e.seq); }}>Details</button>
                </summary>
                <CodeBlock code={JSON.stringify(e, null, 2)} lineNumbers={false} maxHeight={420} />
              </details>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
