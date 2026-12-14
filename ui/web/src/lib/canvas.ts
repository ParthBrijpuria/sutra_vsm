import dagre from "@dagrejs/dagre";
import { MarkerType, type Node, type Edge } from "@xyflow/react";
import type { TaskState, Unit, VsmEvent } from "../api";
import { isKnown } from "./timeline";

type Kind = "unit" | "work" | "charter" | "audit" | "guard" | "report" | "generic" | "task";
type Data = {
  kind: Kind;
  title: string;
  system: string;
  events: VsmEvent[];
  status?: string;
  cost?: number;
  budget?: number;
  calls?: number;
  round?: number;
  taskId?: string;
  task?: TaskState;
  worker?: string;
  files?: string[];
  systems?: string[];
};
export type FlowNode = Node<Data, "stage">;
const systems: Record<Kind, string> = {
  unit: "",
  work: "S1",
  task: "S1",
  charter: "S5",
  audit: "S3*",
  guard: "S3",
  report: "S5",
  generic: "",
};

function delegateSystem(e: VsmEvent) {
  if (/^(interface_|merge_|plan_accepted)/.test(e.type) || e.data.kind === "ownership") return "S2";
  if (/^(task_check|check_result|audit_verdict|review_findings)/.test(e.type)) return "S3*";
  if (["replan", "task_rework", "integration_round"].includes(e.type)) return "S4";
  if (["charter_set", "unit_report", "human_answer"].includes(e.type)) return "S5";
  return e.task_id ? "S1" : "S3";
}

export function eventsToGraph(events: VsmEvent[], unit?: Unit | null) {
  const nodes: FlowNode[] = [],
    edges: Edge[] = [];
  const calls = events.filter((e) => e.type === "call_started");
  const reworks = events.filter((e) => e.type === "rework_sent");
  const starts = events.filter((e) => e.type === "unit_started");
  const counts: Record<string, number> = { S2: 0, S4: reworks.length };
  const unitId = (e: VsmEvent) => e.unit_id ?? e.data.unit_id;
  function make(kind: Kind, id: string, title: string, parentId?: string): FlowNode {
    const system = systems[kind];
    const node: FlowNode = {
      zIndex: kind === "unit" ? 0 : 2,
      id,
      parentId,
      type: "stage",
      position: { x: 0, y: 0 },
      width: 196,
      height: 108,
      data: { kind, title, system, events: [] },
    };
    nodes.push(node);
    return node;
  }
  function connect(from: FlowNode, to: FlowNode, retry?: VsmEvent) {
    edges.push({
      zIndex: 1,
      id: from.id + "-" + to.id,
      source: from.id,
      target: to.id,
      type: "smoothstep",
      markerEnd: { type: MarkerType.ArrowClosed },
      ...(retry && {
        sourceHandle: "retry",
        targetHandle: "resume",
        label: "retry ×" + retry.data.round,
        labelStyle: { fill: "var(--accent)", fontSize: 13 },
        labelBgStyle: { fill: "var(--panel)" },
        style: { stroke: "var(--accent)", strokeDasharray: "5 3" },
        data: { event: retry },
      }),
    });
  }
  // Lay out each container bottom-up. Retry edges return to the work column
  // and do not introduce a cycle into the rank calculation.
  function build(start: VsmEvent, parent?: string) {
    const id = unitId(start);
    const box = make("unit", id, "Unit · " + id, parent);
    const local = events.filter((e) => unitId(e) === id || (!unitId(e) && start === starts[0]));
    const budget = start.data.budget;
    Object.assign(box.data, {
      events: local,
      status: "running",
      budget: budget?.budget_usd ?? budget?.usd,
      calls: 0,
      cost: 0,
    });
    const children: FlowNode[] = [];
    if (unit?.work_mode?.mode === "delegate" && unit.taskgraph && id === unit.unit_id) {
      Object.assign(box.data, { status: unit.status, cost: unit.spent_usd, calls: unit.calls.length });
      const graph = unit.taskgraph.graph;
      const tasks = new Map<string, FlowNode>();
      for (const plan of graph.nodes) {
        const task = unit.tasks?.[plan.id];
        const n = make("task", id + "-" + plan.id, plan.title, id);
        const history = local.filter(e => e.task_id === plan.id);
        n.width = 232;
        n.height = 132;
        n.data = {
          ...n.data, taskId: plan.id, task, events: history,
          status: task?.status ?? plan.status,
          worker: task?.worker ?? task?.runs.at(-1)?.worker ?? plan.worker,
          cost: task?.runs.reduce((sum, run) => sum + run.cost_usd, 0),
          files: unit.s2?.merges.filter(m => m.task_id === plan.id).flatMap(m => m.files),
          systems: ["S1", "S3", ...history.map(delegateSystem)],
        };
        tasks.set(plan.id, n);
        children.push(n);
      }
      for (const edge of graph.edges) connect(tasks.get(edge.source)!, tasks.get(edge.target)!);
      return layout(box, children);
    }
    const byCall = new Map<string, FlowNode>();
    let retry: VsmEvent | undefined;
    let audit: FlowNode | undefined;
    let charter: FlowNode | undefined;
    let report: FlowNode | undefined;
    for (const e of local) {
      const d = e.data;
      function add(kind: Kind, title: string) {
        const n = make(kind, id + "-" + e.seq, title, id);
        const prev = children.at(-1);
        if (prev) connect(prev, n, retry);
        retry = undefined;
        children.push(n);
        return n;
      }
      function currentAudit() {
        if (!audit || audit.data.round !== d.round) {
          audit = add("audit", "Audit · R" + d.round);
          audit.data.round = d.round;
        }
        return audit;
      }
      let target = e.call_id ? byCall.get(e.call_id) : undefined;
      switch (e.type) {
        case "unit_finished":
          box.data.status = d.status;
          break;
        case "run_resumed":
          box.data.status = "running";
          report = undefined;
          break;
        case "needs_human":
          box.data.status = "needs_human";
          target = charter;
          break;
        case "call_started":
          box.data.calls!++;
          if (d.purpose === "review") target = currentAudit();
          else if (d.purpose === "charter") target = charter = add("charter", "Charter");
          else target = add("work", "Work · R" + d.round);
          target.data.status = "running";
          byCall.set(e.call_id ?? d.call_id, target);
          break;
        case "call_finished":
          box.data.cost = d.ledger?.spent_usd ?? box.data.cost! + (d.cost_usd ?? 0);
          if (target) Object.assign(target.data, { cost: d.cost_usd, status: d.status });
          break;
        case "charter_set":
        case "invented_scope":
        case "human_answer":
          target = charter ??= add("charter", "Charter");
          break;
        case "check_result":
        case "review_findings":
        case "audit_verdict":
          target = currentAudit();
          if (e.type === "audit_verdict") target.data.status = d.passed ? "PASS" : "FAIL";
          break;
        case "rework_sent":
          retry = e;
          target = audit;
          break;
        case "guard_blocked":
          target = add("guard", "Guard block");
          target.data.status = d.kind;
          break;
        case "unit_report":
          target = report = add("report", "Report");
          target.data.status = d.report.status;
          break;
        case "report_mismatch":
        case "tests_checked":
          target = report;
          break;
        case "worker_result":
        case "gap_planted":
          target = children.at(-1);
          break;
        default:
          if (!isKnown(e)) target = add("generic", e.type);
      }
      target?.data.events.push(e);
    }
    for (const child of starts.filter((s) => (s.parent_unit_id ?? s.data.parent_unit_id) === id))
      children.push(build(child, id));
    return layout(box, children);
  }
  function layout(box: FlowNode, children: FlowNode[]) {
    const g = new dagre.graphlib.Graph().setGraph({ rankdir: "LR", ranksep: 60, nodesep: 62 });
    g.setDefaultEdgeLabel(() => ({}));
    for (const n of children) g.setNode(n.id, { width: n.width!, height: n.height! });
    for (const edge of edges)
      if (g.hasNode(edge.source) && g.hasNode(edge.target) && !edge.data?.event)
        g.setEdge(edge.source, edge.target);
    const first = children.find((n) => n.data.kind === "charter");
    if (first) for (const n of children.filter((n) => n.data.kind === "work")) g.setEdge(first.id, n.id);
    if (children.length) dagre.layout(g);
    let w = 430,
      h = 78;
    for (const n of children) {
      const pos = g.node(n.id);
      n.position = { x: pos.x - n.width! / 2 + 24, y: pos.y - n.height! / 2 + 64 };
      w = Math.max(w, n.position.x + n.width! + 24);
      h = Math.max(h, n.position.y + n.height! + 24);
    }
    box.width = w;
    box.height = h;
    return box;
  }
  let top = 0;
  for (const start of starts.filter(
    (s) => !starts.some((p) => unitId(p) === (s.parent_unit_id ?? s.data.parent_unit_id)),
  )) {
    const root = build(start);
    root.position.y = top;
    top += root.height! + 32;
  }
  if (unit?.work_mode?.mode === "delegate") {
    counts.S4 = 0;
    for (const e of events.filter(e => e.src === "ours")) {
      const s = delegateSystem(e);
      counts[s] = (counts[s] ?? 0) + 1;
    }
    return { nodes, edges, calls, reworks, counts };
  }
  for (const n of nodes)
    if (n.data.system)
      counts[n.data.system] =
        (counts[n.data.system] ?? 0) + n.data.events.filter((e) => e.src === "ours").length;
  counts.S3 =
    (counts.S3 ?? 0) +
    events.filter((e) => e.type === "limits_set" || (e.type === "call_finished" && e.data.ledger)).length;
  return { nodes, edges, calls, reworks, counts };
}
