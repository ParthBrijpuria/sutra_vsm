import { useMemo, useState } from "react";
import { ReactFlow, Background, Controls, MiniMap, Handle, Position, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { VsmEvent } from "../api";
import { eventsToGraph, type FlowNode } from "../lib/canvas";
import { fmtCost, StatusBadge, Empty } from "./common";
import { CharterCard, Checks, Findings } from "./UnitView";
import { Timeline } from "./Timeline";

function StageNode({ data: d }: NodeProps<FlowNode>) {
  const start = d.events.find((e) => e.type === "call_started")?.data;
  const finish = d.events.find((e) => e.type === "call_finished")?.data;
  const checks = d.events.filter((e) => e.type === "check_result");
  const findings = d.events.find((e) => e.type === "review_findings")?.data.findings;
  const tests = d.events.find((e) => e.type === "tests_checked")?.data;
  if (d.kind === "unit")
    return (
      <div className="flow-unit">
        <b>{d.title}</b>
        <StatusBadge status={d.status} />
        {fmtCost(d.cost)} / {fmtCost(d.budget)} est. · {d.calls} calls
      </div>
    );
  return (
    <div className={"flow-card " + d.kind}>
      <Handle type="target" position={Position.Left} />
      <Handle type="target" id="resume" position={Position.Top} />
      <div>
        <small>{d.system}</small> <b>{d.title}</b>
      </div>
      {d.kind === "audit" ? (
        <>
          <div>
            {checks.filter((e) => e.data.passed).length}/{checks.length} checks passed
          </div>
          <div>
            {findings
              ? findings.length + " findings"
              : d.events.some((e) => e.data.review_skipped)
                ? "Review skipped"
                : "Review pending"}
          </div>
        </>
      ) : start ? (
        <>
          <div>
            {start.engine} · {finish?.model ?? start.model}
          </div>
          <div>{fmtCost(d.cost)} est.</div>
        </>
      ) : (
        <div>{tests ? tests.passed + "/" + tests.total + " acceptance tests" : d.events[0]?.summary}</div>
      )}
      <strong
        className={
          d.status === "FAIL" || d.kind === "guard"
            ? "fail"
            : ["PASS", "done", "ok"].includes(d.status ?? "")
              ? "pass"
              : ""
        }
      >
        {d.status}
      </strong>
      <Handle type="source" position={Position.Right} />
      <Handle type="source" id="retry" position={Position.Bottom} />
    </div>
  );
}
const nodeTypes = { stage: StageNode };

function Inspector({ data: d, close }: { data: FlowNode["data"]; close: () => void }) {
  const charter = d.events.find((e) => e.type === "charter_set")?.data.charter;
  const checks = d.events
    .filter((e) => e.type === "check_result")
    .map((e) => ({ name: e.data.name, detail: e.data.detail, passed: e.data.passed }));
  const findings = d.events.find((e) => e.type === "review_findings")?.data.findings;
  return (
    <section className="inspector">
      <header>
        <h2>{d.title}</h2>
        <button onClick={close}>Close</button>
      </header>
      {d.kind === "charter" && charter && (
        <CharterCard charter={charter} removed={d.events.flatMap((e) => e.data.removed ?? [])} />
      )}
      {d.kind === "audit" && (
        <>
          <Checks checks={checks} />
          <Findings items={findings ?? []} />
        </>
      )}
      {d.kind === "report" && (
        <p>
          <a href={"#/runs/" + d.events[0].run_id + "/diff"}>View deliverable diff</a>
        </p>
      )}
      <Timeline events={d.events} />
    </section>
  );
}

export function Canvas({ events }: { events: VsmEvent[] }) {
  const graph = useMemo(() => eventsToGraph(events), [events]);
  const [mode, setMode] = useState("Work");
  const [filter, setFilter] = useState("");
  const [collapsed, setCollapsed] = useState(false);
  const [selected, select] = useState("");
  const current = graph.nodes.find((n) => n.id === selected);
  const workers = graph.calls.filter((e) => e.data.purpose === "work");
  if (!graph.nodes.length)
    return <Empty>Plain runs have no unit graph. Open Timeline to inspect this run.</Empty>;
  const nodes = graph.nodes
    .filter((n) => !collapsed || !n.parentId)
    .map((n) => ({
      ...n,
      ...(collapsed && { height: 56, width: 480 }),
      className:
        filter &&
        n.data.kind !== "unit" &&
        n.data.system !== filter &&
        !(filter === "S4" && graph.edges.some((e) => e.data?.event && [e.source, e.target].includes(n.id))) &&
        !(filter === "S3" && n.data.events.some((e) => e.data.ledger))
          ? "dim"
          : n.id === selected
            ? "picked"
            : "",
    }));
  const toggle = (s: string) => setFilter(filter === s ? "" : s);
  return (
    <div className="canvas">
      <div className="flow-tools">
        <div className="switch">
          {["Work", "Organization"].map((m) => (
            <button
              key={m}
              aria-pressed={mode === m}
              onClick={() => {
                setMode(m);
                setCollapsed(m === "Organization");
                select("");
              }}
            >
              {m}
            </button>
          ))}
        </div>
        <button
          onClick={() => {
            select("");
            setCollapsed(!collapsed);
          }}
        >
          {collapsed ? "Expand" : "Collapse"}
        </button>
      </div>
      <div className="systems">
        {["S5", "S4", "S3", "S3*", "S2"].map((s) => (
          <button
            key={s}
            disabled={!graph.counts[s]}
            aria-pressed={filter === s}
            onClick={() => {
              toggle(s);
              setCollapsed(false);
            }}
          >
            <b>{s}</b> {graph.counts[s] ? graph.counts[s] + " events" : "idle"}
          </button>
        ))}
      </div>
      <div className="flow-area">
        <ReactFlow
          key={String(collapsed) + nodes.length}
          nodes={nodes}
          edges={collapsed ? [] : graph.edges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.09, maxZoom: 1.2 }}
          minZoom={0.1}
          nodesDraggable={false}
          nodesConnectable={false}
          onNodeClick={(_, n) => select(n.id)}
          onEdgeClick={(_, e) => {
            if (e.data?.event) select(e.source);
          }}
          onPaneClick={() => select("")}
        >
          <Background color="var(--line-2)" gap={18} />
          <Controls showInteractive={false} />
          <MiniMap
            position="top-right"
            pannable
            zoomable
            style={{ width: 128, height: 78 }}
            maskColor="transparent"
            nodeColor={(n) => (n.data.kind === "unit" ? "var(--line)" : "var(--muted)")}
          />
        </ReactFlow>
        {current && <Inspector data={current.data} close={() => select("")} />}
      </div>
      <div className="systems">
        <button
          disabled={!workers.length}
          aria-pressed={filter === "S1"}
          onClick={() => {
            toggle("S1");
            setCollapsed(false);
          }}
        >
          <b>S1</b> Worker · {workers.length} work calls {workers[0]?.data.model}
        </button>
      </div>
    </div>
  );
}
