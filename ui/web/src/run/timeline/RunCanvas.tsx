// Timeline · Canvas view (DESIGN.md §4.5): the event graph from lib/canvas.ts (units, calls,
// audits, retries, the task DAG of delegate units) drawn with v2 tokens. Clicking a node opens an
// inspector with its events; an event opens the same detail as the List view.
import { useMemo, useRef, useState } from "react";
import { Background, Controls, Handle, MiniMap, Position, ReactFlow, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { ArrowLeft, Workflow } from "lucide-react";
import type { Unit, VsmEvent } from "../../api";
import { eventsToGraph, type FlowNode } from "../../lib/canvas";
import { stagResolver, STAGS, type STag as Tag } from "../../lib/stag";
import { Badge, Button, EmptyState, Icon, KeyValue, Money, Segmented, Sheet, StatusBadge, STag, useTheme } from "../../ui";
import { EventDetail, elapsedText } from "../EventDetail";
import { eventAction, eventSummary, isErrorEvent } from "../lib/events";
import "./rd-canvas.css";

const SYSTEMS = ["S5", "S4", "S3", "S3*", "S2", "S1"] as const;

function nodeTone(status?: string): "ok" | "err" | "warn" | "live" | "neutral" {
  if (!status) return "neutral";
  if (["PASS", "done", "ok"].includes(status)) return "ok";
  if (["FAIL", "failed", "guard_blocked"].includes(status) || /error|denied|blocked/.test(status)) return "err";
  if (["needs_human", "over_budget", "budget_short", "need_change"].includes(status)) return "warn";
  if (status === "running") return "live";
  return "neutral";
}

function StageNode({ data: d }: NodeProps<FlowNode>) {
  if (d.kind === "unit") {
    return (
      <div className="rd-cv-unit">
        <span className="rd-cv-unit-title ui-mono">{d.title.replace(/^Unit · /, "")}</span>
        <StatusBadge status={d.status === "running" ? null : d.status} />
        <span className="rd-cv-unit-meta ui-mono"><Money value={d.cost} /> / <Money value={d.budget} /> · {d.calls ?? 0} calls</span>
      </div>
    );
  }
  const start = d.events.find((e) => e.type === "call_started")?.data;
  const finish = d.events.find((e) => e.type === "call_finished")?.data;
  const checks = d.events.filter((e) => e.type === "check_result");
  const findings = d.events.find((e) => e.type === "review_findings")?.data?.findings;
  const tests = d.events.find((e) => e.type === "tests_checked")?.data;
  const tone = d.kind === "guard" ? "err" : nodeTone(d.status);
  let line1: string | null = null;
  let line2: string | null = null;
  if (d.kind === "task") {
    const check = d.task?.runs.at(-1)?.check_passed;
    const rework = d.events.filter((e) => e.type === "task_rework").length;
    line1 = [d.worker, d.cost != null ? "$" + d.cost.toFixed(3) : null].filter(Boolean).join(" · ");
    line2 = [check == null ? "Unchecked" : check ? "Check passed" : "Check failed", rework ? `Rework ×${rework}` : null].filter(Boolean).join(" · ");
  } else if (d.kind === "audit") {
    line1 = `${checks.filter((e) => e.data?.passed).length}/${checks.length} checks passed`;
    line2 = findings ? `${findings.length} findings` : d.events.some((e) => e.data?.review_skipped) ? "Review skipped" : "Review pending";
  } else if (start) {
    line1 = `${start.engine} · ${finish?.model ?? start.model}`;
    line2 = d.cost != null ? "$" + d.cost.toFixed(3) + " est." : null;
  } else {
    line1 = tests ? `${tests.passed}/${tests.total} acceptance tests` : d.events[0]?.summary ?? null;
  }
  return (
    <div className={"rd-cv-card rd-cv-" + d.kind + " rd-tone-" + tone}>
      <Handle type="target" position={Position.Left} />
      <Handle type="target" id="resume" position={Position.Top} />
      <div className="rd-cv-card-head">
        {d.system && (STAGS as string[]).includes(d.system) && <STag tag={d.system as Tag} className="rd-cv-sys" />}
        <b title={d.title}>{d.taskId ? `${d.taskId} · ` : ""}{d.title}</b>
      </div>
      {line1 && <div className="rd-cv-line">{line1}</div>}
      {line2 && <div className="rd-cv-line">{line2}</div>}
      {d.status && <span className={"rd-cv-status rd-tone-" + tone}>{d.status.replaceAll("_", " ")}</span>}
      <Handle type="source" position={Position.Right} />
      <Handle type="source" id="retry" position={Position.Bottom} />
    </div>
  );
}
const nodeTypes = { stage: StageNode };

/** Below this zoom a fitted graph is unreadable, so a big run opens at READABLE_ZOOM on its start
 * (top-left) instead; the minimap and Controls still reach the rest. */
const MIN_FIT_ZOOM = 0.5;
const READABLE_ZOOM = 0.8;
function openView(nodes: { parentId?: string; position: { x: number; y: number }; width?: number; height?: number }[], area: HTMLElement | null) {
  const top = nodes.filter((n) => !n.parentId);
  if (!top.length || !area) return null;
  const minX = Math.min(...top.map((n) => n.position.x));
  const minY = Math.min(...top.map((n) => n.position.y));
  const maxX = Math.max(...top.map((n) => n.position.x + (n.width ?? 0)));
  const maxY = Math.max(...top.map((n) => n.position.y + (n.height ?? 0)));
  const fit = Math.min(area.clientWidth / Math.max(1, maxX - minX), area.clientHeight / Math.max(1, maxY - minY)) * 0.92;
  if (fit >= MIN_FIT_ZOOM) return null;
  return { x: 24 - minX * READABLE_ZOOM, y: 24 - minY * READABLE_ZOOM, zoom: READABLE_ZOOM };
}

export function RunCanvas({ runId, events, unit }: { runId: string; events: VsmEvent[]; unit?: Unit | null }) {
  const graph = useMemo(() => eventsToGraph(events, unit), [events, unit]);
  const tagOf = useMemo(() => stagResolver(events), [events]);
  const { resolved } = useTheme();
  const [collapsed, setCollapsed] = useState(false);
  const [filter, setFilter] = useState("");
  const [selected, select] = useState("");
  const [eventSeq, setEventSeq] = useState<number | null>(null);
  const area = useRef<HTMLDivElement>(null);
  const current = graph.nodes.find((n) => n.id === selected);
  const workers = graph.calls.filter((e) => ["work", "task"].includes(e.data?.purpose));
  const counts: Record<string, number> = { ...graph.counts, S1: workers.length };
  if (!graph.nodes.length)
    return <EmptyState icon={Workflow} title="This run has no unit graph. Use the List view." compact />;
  const nodes = graph.nodes
    .filter((n) => !collapsed || !n.parentId)
    .map((n) => {
      const dim = filter && n.data.kind !== "unit" && n.data.system !== filter && !n.data.systems?.includes(filter) &&
        !(filter === "S4" && graph.edges.some((e) => e.data?.event && [e.source, e.target].includes(n.id))) &&
        !(filter === "S3" && n.data.events.some((e) => e.data?.ledger));
      return { ...n, ...(collapsed && { height: 56, width: 480 }), className: dim ? "rd-cv-dim" : n.id === selected ? "rd-cv-picked" : "" };
    });
  const t0 = events[0]?.time;
  const ev = current?.data.events.find((e) => e.seq === eventSeq);
  return (
    <div className="rd-cv">
      <div className="rd-cv-tools">
        <Segmented label="Canvas detail" value={collapsed ? "org" : "work"}
          onChange={(v) => { setCollapsed(v === "org"); select(""); }}
          options={[{ value: "work", label: "Work" }, { value: "org", label: "Units only" }]} />
        <div className="rd-cv-systems" role="group" aria-label="Highlight a VSM system">
          {SYSTEMS.map((s) => (
            <button key={s} type="button" className="rd-cv-chip" aria-pressed={filter === s} disabled={!counts[s]}
              onClick={() => { setFilter(filter === s ? "" : s); setCollapsed(false); }}>
              <STag tag={s} /> <span>{counts[s] ? counts[s] : "idle"}</span>
            </button>
          ))}
        </div>
        {workers[0] && <span className="ui-faint rd-cv-worker">S1 worker · <span className="ui-mono">{workers[0].data?.model}</span></span>}
      </div>
      <div className="rd-cv-area" ref={area}>
        <ReactFlow
          key={String(collapsed) + nodes.length + (unit?.taskgraph ? "dag" : "")}
          nodes={nodes}
          edges={collapsed ? [] : graph.edges}
          nodeTypes={nodeTypes}
          colorMode={resolved}
          fitView
          fitViewOptions={{ padding: 0.08, maxZoom: 1.1 }}
          minZoom={0.1}
          onInit={(rf) => {
            const v = openView(nodes, area.current);
            if (v) requestAnimationFrame(() => rf.setViewport(v));
          }}
          nodesDraggable={false}
          nodesConnectable={false}
          onNodeClick={(_, n) => { select(n.id); setEventSeq(null); }}
          onEdgeClick={(_, e) => { if (e.data?.event) select(e.source); }}
          onPaneClick={() => select("")}
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={20} size={1} color="var(--border-strong)" />
          <Controls showInteractive={false} />
          <MiniMap position="top-right" pannable zoomable style={{ width: 128, height: 78 }}
            maskColor="transparent" nodeColor={(n) => (n.data.kind === "unit" ? "var(--border)" : "var(--fg-faint)")} />
        </ReactFlow>
      </div>
      <Sheet open={!!current} onClose={() => select("")} width={560}
        title={current ? (current.data.taskId ? current.data.taskId + " · " : "") + current.data.title : ""}>
        {current && (ev ? (
          <div className="rd-cv-inspect">
            <Button size="sm" variant="ghost" icon={<Icon icon={ArrowLeft} size={14} />} onClick={() => setEventSeq(null)}>All events</Button>
            <EventDetail ev={ev} runId={runId} t0={t0} tag={tagOf(ev)} />
          </div>
        ) : (
          <NodeInspector node={current} t0={t0} onEvent={setEventSeq} tagOf={tagOf} />
        ))}
      </Sheet>
    </div>
  );
}

function NodeInspector({ node, t0, onEvent, tagOf }: { node: FlowNode; t0?: string; onEvent: (seq: number) => void; tagOf: (e: VsmEvent) => Tag }) {
  const d = node.data;
  const runs = d.task?.runs ?? [];
  return (
    <div className="rd-cv-inspect">
      <KeyValue items={[
        ...(d.system ? [["System", (STAGS as string[]).includes(d.system) ? <STag tag={d.system as Tag} /> : <span className="ui-mono">{d.system}</span>] as [string, JSX.Element]] : []),
        ...(d.status ? [["Status", d.status.replaceAll("_", " ")] as [string, string]] : []),
        ...(d.cost != null ? [["Cost", <Money value={d.cost} />] as [string, JSX.Element]] : []),
        ...(d.worker ? [["Worker", <span className="ui-mono">{d.worker}</span>] as [string, JSX.Element]] : []),
        ...(d.files?.length ? [["Merged files", <span className="ui-mono">{[...new Set(d.files)].join(", ")}</span>] as [string, JSX.Element]] : []),
        ...(d.task ? [["Reads outside packet", <span className="ui-mono">{d.task.reads_outside.join(", ") || "None"}</span>] as [string, JSX.Element]] : []),
      ]} />
      {runs.length > 0 && (
        <div className="rd-cv-runs">
          <div className="rd-cv-h">Runs and packets</div>
          {runs.map((r, i) => (
            <details key={i} className="rd-cv-run" open={i === runs.length - 1}>
              <summary>
                <span className="ui-mono">#{r.attempt}</span> {r.worker} · {r.kind} · <Badge tone={r.status === "done" ? "ok" : r.status === "need_change" ? "warn" : "neutral"}>{r.status}</Badge> <Money value={r.cost_usd} />
              </summary>
              {(r.summary || r.cause) && <p className="rd-cv-p">{r.summary || r.cause}</p>}
              <pre className="rd-cv-packet">{r.packet || "No packet recorded"}</pre>
            </details>
          ))}
        </div>
      )}
      <div className="rd-cv-h">Events <span className="ui-faint ui-mono">{d.events.length}</span></div>
      <ul className="rd-cv-events">
        {d.events.map((e) => (
          <li key={e.seq}>
            <button type="button" className={"rd-cv-ev" + (isErrorEvent(e) ? " is-err" : "")} onClick={() => onEvent(e.seq)}>
              <span className="ui-mono ui-faint">{elapsedText(t0, e.time)}</span>
              <STag tag={tagOf(e)} />
              <span className="rd-cv-ev-act">{eventAction(e)}</span>
              <span className="rd-cv-ev-sum">{eventSummary(e) || e.summary}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
