// Organisation · Graph view: the v1 xyflow org canvas (components/Unfold.tsx Tree), restyled and
// extended to any depth: units, the task DAG of delegate units, and S2 interface channels.
import { useMemo } from "react";
import dagre from "@dagrejs/dagre";
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Dot, Meter, statusLabel, statusTone } from "../../ui";
import { choiceTag } from "../../lib/choice";
import { shortUnit, unitBudget, unitMode, unitTasks, unitTitle, type UnitIndex } from "./model";

type UnitData = { kind: "unit"; id: string; short: string; title: string; status: string | null; mode: string; spent: number | null; carved: number | null; paused: boolean; selected: boolean };
type TaskData = { kind: "task"; id: string; unit: string; title: string; status: string; selected: boolean };
type GNode = Node<UnitData | TaskData, "unit" | "task">;

function UnitNode({ data }: NodeProps<Node<UnitData>>) {
  return (
    <div className={"rc-gnode" + (data.selected ? " is-selected" : "")}>
      <Handle type="target" position={Position.Top} />
      <div className="rc-gnode-row">
        <Dot tone={statusTone(data.status)} label={statusLabel(data.status)} />
        <b className="ui-mono">{data.short}</b>
        <span className="rc-gnode-mode ui-mono">{data.mode}</span>
      </div>
      <div className="rc-gnode-title" title={data.title}>{data.title}</div>
      <div className="rc-gnode-row">
        <Meter value={data.spent} max={data.carved} width={64} />
        {data.paused && <span className="rc-gnode-paused">paused</span>}
      </div>
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}

function TaskNode({ data }: NodeProps<Node<TaskData>>) {
  return (
    <div className={"rc-gtask" + (data.selected ? " is-selected" : "")} title={data.title}>
      <Handle type="target" position={Position.Top} />
      <Dot tone={statusTone(data.status)} label={statusLabel(data.status)} />
      <b className="ui-mono">{data.id}</b>
      <span className="rc-gtask-title">{data.title}</span>
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}

const nodeTypes = { unit: UnitNode, task: TaskNode };
const UNIT_W = 220, UNIT_H = 92, TASK_W = 168, TASK_H = 34;

export function OrgGraph({ idx, selected, task, paused, onSelect }: {
  idx: UnitIndex; selected: string | null; task: string | null; paused: Set<string>;
  onSelect: (unit: string, task?: string | null) => void;
}) {
  const { nodes, edges } = useMemo(() => {
    const root = idx.root?.unit_id;
    const g = new dagre.graphlib.Graph().setGraph({ rankdir: "TB", ranksep: 48, nodesep: 28 }).setDefaultEdgeLabel(() => ({}));
    const nodes: GNode[] = [];
    const edges: Edge[] = [];
    const quiet = { stroke: "var(--border-strong)" };
    for (const u of idx.list) {
      const b = unitBudget(idx, u);
      nodes.push({
        id: u.unit_id, type: "unit", position: { x: 0, y: 0 },
        data: { kind: "unit", id: u.unit_id, short: shortUnit(u.unit_id, root), title: unitTitle(idx, u.unit_id), status: u.status === "running" ? null : u.status,
          mode: choiceTag(unitMode(u)), spent: b.spent, carved: b.carved, paused: paused.has(u.unit_id), selected: selected === u.unit_id && !task },
      });
      g.setNode(u.unit_id, { width: UNIT_W, height: UNIT_H });
      const parent = idx.parent.get(u.unit_id);
      if (parent) {
        g.setEdge(parent.unit_id, u.unit_id);
        edges.push({ id: `p-${u.unit_id}`, source: parent.unit_id, target: u.unit_id, type: "smoothstep", style: quiet });
      }
      if (unitMode(u) === "delegate") {
        const tasks = unitTasks(u);
        for (const t of tasks) {
          const nid = `${u.unit_id}#${t.id}`;
          nodes.push({ id: nid, type: "task", position: { x: 0, y: 0 },
            data: { kind: "task", id: t.id, unit: u.unit_id, title: t.title, status: t.status, selected: selected === u.unit_id && task === t.id } });
          g.setNode(nid, { width: TASK_W, height: TASK_H });
          if (!t.deps.length) {
            g.setEdge(u.unit_id, nid);
            edges.push({ id: `t-${nid}`, source: u.unit_id, target: nid, type: "smoothstep", style: { ...quiet, strokeDasharray: "3 3" } });
          }
          for (const d of t.deps) {
            g.setEdge(`${u.unit_id}#${d}`, nid);
            edges.push({ id: `d-${nid}-${d}`, source: `${u.unit_id}#${d}`, target: nid, type: "smoothstep", style: quiet,
              markerEnd: { type: MarkerType.ArrowClosed, color: "var(--border-strong)", width: 14, height: 14 } });
          }
        }
      }
    }
    // S2 interface channels between sibling units (from the org graph).
    for (const u of idx.list) {
      for (const c of u.org?.orggraph?.channels ?? []) {
        if (!c.kind.startsWith("interface:")) continue;
        edges.push({ id: `i-${c.from}-${c.to}-${c.kind}`, source: c.from, target: c.to, type: "straight", animated: false,
          label: c.kind.slice(10), labelStyle: { fill: "var(--fg-muted)", fontSize: 11 }, labelBgStyle: { fill: "var(--surface)" },
          style: { stroke: "var(--fg-muted)" }, markerEnd: { type: MarkerType.ArrowClosed, color: "var(--fg-muted)" } });
      }
    }
    dagre.layout(g);
    for (const n of nodes) {
      const p = g.node(n.id);
      if (p) n.position = { x: p.x - p.width / 2, y: p.y - p.height / 2 };
    }
    const seen = new Set<string>();
    return { nodes, edges: edges.filter((e) => (seen.has(e.id) ? false : (seen.add(e.id), true))) };
  }, [idx, selected, task, paused]);

  return (
    <div className="rc-graph">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
        minZoom={0.2}
        nodesConnectable={false}
        nodesDraggable={false}
        elementsSelectable={false}
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, n) => {
          const d = n.data as UnitData | TaskData;
          if (d.kind === "task") onSelect(d.unit, d.id);
          else onSelect(d.id, null);
        }}
      >
        <Background gap={20} size={1} color="var(--border)" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
