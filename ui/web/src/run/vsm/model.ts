// The VSM model: a pure fold of the event prefix into {unit tree, per-unit systems state,
// channels used, open alarms, the unit's choice}. Replay calls it with a shorter prefix; live
// runs call it again as events arrive. No React, no RunDetail.unit (so it works mid-run).
//
//   buildVsm(events, cut?)  → VsmModel           fold events[0..cut)
//   boxEvents(events, model, ref) → VsmEvent[]   the events behind a box (side sheet)
//   boxTag(e)               → STag               stagOf(e) plus the few types it doesn't map yet
import { stagOf, type STag } from "../../lib/stag";
import { choiceFromLegacy, choicesFromContract, choiceUnit } from "./choice";
import type {
  Alarm, BoxRef, S1Item, Systems, Tascoi, TaskState, VsmEvent, VsmModel, VsmUnit,
} from "./types";

const arr = (v: unknown): any[] => (Array.isArray(v) ? v : []);
const str = (v: unknown): string => (typeof v === "string" ? v : v == null ? "" : String(v));
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const strs = (v: unknown): string[] => arr(v).map(str).filter(Boolean);

/** Types lib/stag.ts doesn't map yet (it returns "none" for them). Kept here so this tab doesn't
 *  edit the shared mapping; see docs/one_mode_vsm_tab.md (open issues). */
const EXTRA_TAG: Record<string, STag> = {
  s5_decision: "S5", s4_proposal: "S4", s4_triggered: "S4", s4_scan: "S4", unit_started: "S1", unit_finished: "S1",
};

export function boxTag(e: Pick<VsmEvent, "type" | "data"> & { task_id?: string | null }): STag {
  const t = stagOf(e);
  return t === "none" ? EXTRA_TAG[e.type] ?? "none" : t;
}

function emptySystems(): Systems {
  return {
    s5: { charter: null, rulings: 0, functionsVersion: null, checks: 0, last: null },
    s4: { proposals: 0, diagnoses: 0, requirements: 0, models: 0, scanned: false, last: null },
    s3: { budget: null, spent: 0, carved: 0, carves: 0, returned: 0, commitments: 0, health: [], restructures: 0, last: null },
    s3x: { audits: 0, passed: 0, failed: 0, spotChecks: 0, mismatches: 0, findings: 0, last: null },
    s2: { interfaces: 0, registryVersion: null, merges: 0, plan: false, last: null },
  };
}

function tascoi(c: any): Tascoi | null {
  if (!c || typeof c !== "object") return null;
  const list = (v: unknown) => (Array.isArray(v) ? strs(v) : str(v) ? [str(v)] : []);
  return {
    goal: str(c.goal),
    transformation: str(c.transformation) || null,
    actors: list(c.actors),
    suppliers: list(c.suppliers),
    customer: str(c.customer ?? c.customers) || null,
    owner: list(c.owners ?? c.owner),
    interveners: list(c.interveners),
  };
}

/** The parent of "u-x.c1.c2" by id shape, when no event said so. */
function parentById(id: string): string | null {
  const i = id.lastIndexOf(".");
  return i > 0 ? id.slice(0, i) : null;
}

/** The short title of a unit: the org-graph / created title up to ":" or " + ", else the goal's first line. */
export function shortTitle(raw: string, max = 44): string {
  const s = raw.split(/\n/)[0].split(/:\s| \+ /)[0].trim();
  return s.length > max ? s.slice(0, max - 1).trimEnd() + "…" : s;
}

interface Work {
  unit: VsmUnit;
  ownSpent: number;
  taskMap: Map<string, TaskState>;
  choiceEvents: VsmEvent[];
  legacyEvents: VsmEvent[];
  selfAudited: boolean;
  worked: boolean;
  budgetFromParent: number | null;
  childSpentReported: number | null;
  audited: Set<string>;
  coordinated: Set<string>;
  unhealthy: Set<string>;
}

/** Fold events[0..cut) into the model. Deterministic and side-effect free. */
export function buildVsm(events: VsmEvent[], cut: number = events.length): VsmModel {
  const n = Math.max(0, Math.min(cut, events.length));
  const work = new Map<string, Work>();
  const alarms = new Map<string, Alarm>();
  const graphs = new Map<string, Set<string>>();
  let rootId: string | null = null;
  let finished: string | null = null;

  const ensure = (id: string, seq: number, parent?: string | null): Work => {
    let w = work.get(id);
    if (!w) {
      const p = parent === undefined ? parentById(id) : parent;
      w = {
        unit: {
          id, parent: p, depth: 0, title: "", goal: "", status: "pending", owns: [], createdSeq: seq, fromTask: null,
          removed: false, children: [], tasks: [], choices: [], systems: emptySystems(), s1: [],
        },
        ownSpent: 0, taskMap: new Map(), choiceEvents: [], legacyEvents: [], selfAudited: false, worked: false,
        budgetFromParent: null, childSpentReported: null, audited: new Set(), coordinated: new Set(), unhealthy: new Set(),
      };
      work.set(id, w);
      if (!p && !rootId) rootId = id;
    } else if (parent && !w.unit.parent && id !== rootId) {
      w.unit.parent = parent;
    }
    return w;
  };
  const owner = (e: VsmEvent): Work | null => (e.unit_id ? ensure(e.unit_id, e.seq) : rootId ? ensure(rootId, e.seq) : null);
  const task = (w: Work, id: string, seq: number): TaskState => {
    let t = w.taskMap.get(id);
    if (!t) {
      t = { id, title: id, owns: [], status: "pending", spent: 0, audited: false, merged: false, seq };
      w.taskMap.set(id, t);
    }
    return t;
  };
  const isTerminal = (s: string) => !["pending", "running", "created"].includes(s);

  for (let i = 0; i < n; i++) {
    const e = events[i];
    const d = (e.data ?? {}) as Record<string, any>;
    switch (e.type) {
      case "unit_started": {
        const id = str(d.unit_id) || e.unit_id;
        if (!id) break;
        const parent = str(d.parent_unit_id) || e.parent_unit_id || null;
        const w = ensure(id, e.seq, parent);
        if (!parent && !rootId) rootId = id;
        w.unit.goal = str(d.goal) || w.unit.goal;
        if (num(d.depth) != null) w.unit.depth = d.depth;
        if (strs(d.owns).length) w.unit.owns = strs(d.owns);
        w.unit.status = "running";
        w.unit.systems.s3.budget = num(d.budget?.budget_usd) ?? w.unit.systems.s3.budget;
        break;
      }
      case "unit_created": {
        const id = str(d.unit_id);
        if (!id) break;
        const w = ensure(id, e.seq, str(d.parent_unit_id) || e.unit_id || null);
        if (num(d.depth) != null) w.unit.depth = d.depth;
        if (d.title) w.unit.title = shortTitle(str(d.title));
        if (strs(d.owns).length) w.unit.owns = strs(d.owns);
        w.unit.fromTask = str(d.task_id ?? d.from_task) || w.unit.fromTask;
        w.unit.removed = false;
        const b = num(d.budget?.budget_usd) ?? num(d.budget);
        if (b != null) w.budgetFromParent = b;
        if (!w.unit.goal && d.charter?.goal) w.unit.goal = str(d.charter.goal);
        break;
      }
      case "orggraph_version": {
        const g = d.orggraph;
        const emitter: string = e.unit_id ?? rootId ?? "";
        const ids = new Set<string>();
        for (const u of arr(g?.units)) {
          const id: string = str(u?.unit_id);
          if (!id) continue;
          ids.add(id);
          const w = ensure(id, e.seq, u.parent ?? null);
          if (num(u.depth) != null) w.unit.depth = u.depth;
          if (u.title && u.title !== "root") w.unit.title = shortTitle(str(u.title));
          if (strs(u.owns).length) w.unit.owns = strs(u.owns);
          if (u.status && isTerminal(str(u.status)) && !isTerminal(w.unit.status)) w.unit.status = str(u.status);
          w.unit.removed = false;
          const carved = num(u.budget?.carved_usd);
          if (carved != null) w.budgetFromParent = carved;
        }
        // Units this emitter listed before but not now were merged away (or rolled back).
        for (const id of graphs.get(emitter) ?? []) if (!ids.has(id) && work.has(id) && id !== rootId) work.get(id)!.unit.removed = true;
        graphs.set(emitter, ids);
        const w = owner(e);
        if (w && (d.op || d.reason)) w.unit.systems.s3.last = e.seq;
        break;
      }
      case "charter_set": {
        const w = owner(e);
        if (!w) break;
        w.unit.systems.s5.charter = tascoi(d.charter);
        if (!w.unit.goal) w.unit.goal = str(d.charter?.goal);
        w.unit.systems.s5.last = e.seq;
        break;
      }
      case "functions_table": {
        const w = owner(e);
        if (w) { w.unit.systems.s5.functionsVersion = num(d.version); w.unit.systems.s5.last = e.seq; }
        break;
      }
      case "s5_decision": {
        const w = owner(e);
        if (w) { w.unit.systems.s5.rulings++; w.unit.systems.s5.last = e.seq; }
        break;
      }
      case "restructure_checked": {
        const w = owner(e);
        if (w) { w.unit.systems.s5.checks++; w.unit.systems.s5.last = e.seq; }
        break;
      }
      case "unit_choice":
      case "unit_choice_checked": {
        const id = choiceUnit(e);
        if (!id) break;
        const w = ensure(id, e.seq);
        w.choiceEvents.push(e);
        if (e.type === "unit_choice") w.unit.systems.s3.last = e.seq;
        else { w.unit.systems.s5.checks++; w.unit.systems.s5.last = e.seq; }
        break;
      }
      case "unfold_decision":
      case "work_mode_chosen": {
        const w = owner(e);
        if (w) { w.legacyEvents.push(e); w.unit.systems.s3.last = e.seq; }
        break;
      }
      case "activities_proposed": case "activities_accepted": case "drivers_set": {
        const w = owner(e);
        if (w) { w.unit.systems.s4.models++; w.unit.systems.s4.last = e.seq; }
        break;
      }
      case "s4_proposal": case "restructure_proposed": {
        const w = owner(e);
        if (w) { w.unit.systems.s4.proposals++; w.unit.systems.s4.last = e.seq; }
        break;
      }
      case "s4_triggered": case "replan": case "rework_sent": case "integration_round": {
        const w = owner(e);
        if (w) w.unit.systems.s4.last = e.seq;
        break;
      }
      case "diagnosis": {
        const about = str(d.unit_id);
        const by = str(d.by) || (about ? work.get(about)?.unit.parent ?? parentById(about) : null) || e.unit_id;
        if (!by) break;
        const w = ensure(by, e.seq);
        w.unit.systems.s4.diagnoses++;
        w.unit.systems.s4.last = e.seq;
        break;
      }
      case "requirement_received": {
        const w = owner(e);
        if (w) { w.unit.systems.s4.requirements++; w.unit.systems.s4.last = e.seq; }
        break;
      }
      case "s4_scan": {
        // Future event: S4 looked at the outside & future environment (docs/one_mode_vsm_tab.md).
        const w = owner(e);
        if (w) { w.unit.systems.s4.scanned = true; w.unit.systems.s4.last = e.seq; }
        break;
      }
      case "budget_carved": case "budget_moved": {
        const w = owner(e);
        if (!w) break;
        const usd = num(d.usd) ?? num(d.amount) ?? 0;
        w.unit.systems.s3.carves++;
        w.unit.systems.s3.last = e.seq;
        if (e.type === "budget_carved") {
          w.unit.systems.s3.carved += usd;
          const child = str(d.unit_id);
          if (child) ensure(child, e.seq, w.unit.id).budgetFromParent = usd;
        }
        break;
      }
      case "budget_returned": {
        const w = owner(e);
        if (!w) break;
        w.unit.systems.s3.returned += num(d.returned) ?? 0;
        w.unit.systems.s3.last = e.seq;
        const child = str(d.unit_id);
        if (child && num(d.spent) != null) ensure(child, e.seq, w.unit.id).childSpentReported = d.spent;
        break;
      }
      case "commitment_sample": {
        const w = owner(e);
        if (w) { w.unit.systems.s3.commitments++; w.unit.systems.s3.last = e.seq; }
        break;
      }
      case "health_signal": {
        const about = str(d.unit_id) || e.unit_id || "";
        if (!about) break;
        const reg = work.get(about)?.unit.parent ?? parentById(about) ?? about;
        const w = ensure(reg, e.seq);
        w.unit.systems.s3.health.push({ unit: about, signal: str(d.signal), value: num(d.value), threshold: num(d.threshold), seq: e.seq });
        w.unit.systems.s3.last = e.seq;
        w.unhealthy.add(about);
        break;
      }
      case "restructure_applied": case "restructure_rolled_back": {
        const w = owner(e);
        if (!w) break;
        w.unit.systems.s3.restructures++;
        w.unit.systems.s3.last = e.seq;
        if (e.type === "restructure_applied") {
          for (const a of arr(d.plan?.add)) {
            const id = str(a?.unit_id);
            if (!id) continue;
            const c = ensure(id, e.seq, str(a.parent) || w.unit.id);
            if (a.title) c.unit.title = shortTitle(str(a.title));
            if (strs(a.owns).length) c.unit.owns = strs(a.owns);
            if (num(a.depth) != null) c.unit.depth = a.depth;
            c.unit.fromTask = str(a.task_id ?? a.from_task) || c.unit.fromTask;
            c.unit.removed = false;
          }
          for (const id of strs(d.plan?.remove)) if (work.has(id)) work.get(id)!.unit.removed = true;
        }
        break;
      }
      case "check_result": case "review_findings": case "audit_verdict": {
        const w = owner(e);
        if (!w) break;
        const x = w.unit.systems.s3x;
        if (e.type === "audit_verdict") { x.audits++; if (d.passed) x.passed++; else x.failed++; }
        if (e.type === "review_findings") x.findings += arr(d.findings).length;
        x.last = e.seq;
        w.selfAudited = true;
        break;
      }
      case "task_check": {
        const w = owner(e);
        if (!w || !e.task_id) break;
        task(w, e.task_id, e.seq).audited = true;
        w.unit.systems.s3x.last = e.seq;
        break;
      }
      case "spot_check": case "report_mismatch": {
        const w = owner(e);
        if (!w) break;
        if (e.type === "spot_check") w.unit.systems.s3x.spotChecks++;
        else w.unit.systems.s3x.mismatches++;
        w.unit.systems.s3x.last = e.seq;
        const about = str(d.unit_id);
        if (about) w.audited.add(about);
        break;
      }
      case "plan_accepted": {
        const w = owner(e);
        if (!w) break;
        for (const node of arr(d.taskgraph?.graph?.nodes)) {
          const id = str(node?.id);
          if (!id) continue;
          const t = task(w, id, e.seq);
          t.title = str(node.title) || id;
          t.owns = strs(node.owns);
        }
        w.unit.systems.s2.plan = true;
        w.unit.systems.s2.last = e.seq;
        break;
      }
      case "interface_proposed": case "interface_decided": case "interface_notified": {
        const w = owner(e);
        if (!w) break;
        if (e.type === "interface_decided") w.unit.systems.s2.interfaces++;
        w.unit.systems.s2.last = e.seq;
        break;
      }
      case "registry_version": {
        const w = owner(e);
        if (!w) break;
        w.unit.systems.s2.registryVersion = num(d.version);
        w.unit.systems.s2.interfaces = Math.max(w.unit.systems.s2.interfaces, arr(d.interfaces).length);
        w.unit.systems.s2.last = e.seq;
        break;
      }
      case "merge_done": case "merge_conflict": {
        const w = owner(e);
        if (!w) break;
        w.unit.systems.s2.merges++;
        w.unit.systems.s2.last = e.seq;
        if (e.task_id) task(w, e.task_id, e.seq).merged = true;
        const about = str(d.unit_id);
        if (about) w.coordinated.add(about);
        break;
      }
      case "task_started": case "task_status": case "task_finished": case "task_rework": case "task_waiting": case "task_blocked": {
        const w = owner(e);
        if (!w || !e.task_id) break;
        const t = task(w, e.task_id, e.seq);
        if (e.type === "task_started") {
          t.status = "running";
          const m = /·\s*task #\d+\s*·\s*(.+)$/.exec(e.summary ?? "");
          if (m && t.title === t.id) t.title = m[1].trim();
        } else if (e.type === "task_rework") t.status = "rework";
        else if (e.type === "task_waiting") t.status = "waiting";
        else if (e.type === "task_blocked") t.status = "blocked";
        else if (d.status) t.status = str(d.status);
        break;
      }
      case "call_finished": {
        const w = owner(e);
        if (!w) break;
        const cost = num(d.cost_usd) ?? 0;
        w.ownSpent += cost;
        if (e.task_id) task(w, e.task_id, e.seq).spent += cost;
        if (d.purpose === "work") w.worked = true;
        break;
      }
      case "worker_result": {
        const w = owner(e);
        if (w) w.worked = true;
        break;
      }
      case "child_report": {
        const about = str(d.unit_id);
        if (about && d.status) ensure(about, e.seq, e.unit_id).unit.status = str(d.status);
        break;
      }
      case "unit_report": {
        const w = owner(e);
        const s = str(d.report?.status);
        if (w && s) { w.unit.status = s; w.unit.systems.s5.last = e.seq; }
        break;
      }
      case "unit_finished": {
        const w = owner(e);
        if (w && d.status) w.unit.status = str(d.status);
        break;
      }
      case "alarm_raised": {
        const id = str(d.alarm_id) || `alarm-${e.seq}`;
        alarms.set(id, {
          id, type: str(d.type) || "alarm", text: str(d.text) || e.summary, unit: str(d.unit_id) || e.unit_id,
          to: null, open: true, raisedSeq: e.seq, resolvedSeq: null, resolution: null,
        });
        break;
      }
      case "alarm_routed": {
        const a = alarms.get(str(d.alarm_id));
        if (a) a.to = str(d.to_unit) || a.to;
        break;
      }
      case "alarm_resolved": {
        const a = alarms.get(str(d.alarm_id));
        if (a) { a.open = false; a.resolvedSeq = e.seq; a.resolution = str(d.action) || null; }
        break;
      }
      case "run_finished":
        finished = str(d.status) || "finished";
        break;
      default:
        break;
    }
  }

  // Children, depth, spend (own + subtree), tasks, choices, S1 items.
  for (const w of work.values()) w.unit.children = [];
  for (const w of work.values()) {
    const p = w.unit.parent;
    if (p && work.has(p) && !w.unit.removed) work.get(p)!.unit.children.push(w.unit.id);
  }
  const order: string[] = [];
  const spentOf = new Map<string, number>();
  const visit = (id: string, depth: number, seen: Set<string>): number => {
    if (seen.has(id)) return 0;
    seen.add(id);
    const w = work.get(id)!;
    w.unit.depth = depth;
    order.push(id);
    let total = w.ownSpent;
    for (const c of w.unit.children) total += visit(c, depth + 1, seen);
    // A finished child's report is the final word on its spend.
    const reported = w.childSpentReported;
    const spent = reported != null && reported > total ? reported : total;
    spentOf.set(id, spent);
    return spent;
  };
  const seen = new Set<string>();
  if (rootId && work.has(rootId)) visit(rootId, 0, seen);
  // Orphans (their parent hasn't appeared in this prefix): hang them under the root.
  for (const w of work.values()) {
    if (!seen.has(w.unit.id) && !w.unit.removed && rootId && w.unit.id !== rootId) {
      work.get(rootId)!.unit.children.push(w.unit.id);
      visit(w.unit.id, (work.get(rootId)!.unit.depth ?? 0) + 1, seen);
    }
  }

  for (const w of work.values()) {
    const u = w.unit;
    u.systems.s3.spent = spentOf.get(u.id) ?? w.ownSpent;
    if (u.systems.s3.budget == null && w.budgetFromParent != null) u.systems.s3.budget = w.budgetFromParent;
    if (!u.title) u.title = u.id === rootId ? shortTitle(u.goal || "Run", 56) || "Run" : shortTitle(u.goal || u.id);
    u.tasks = [...w.taskMap.values()];
    const contract = w.choiceEvents.length ? choicesFromContract(w.choiceEvents) : [];
    const kids = u.children.filter((c) => !work.get(c)?.unit.fromTask).length;
    const legacy = contract.length ? null : choiceFromLegacy(w.legacyEvents, u.tasks.length || null, kids || null);
    u.choices = contract.length ? contract : legacy ? [legacy] : [];
    if (!u.choices.length && w.worked) {
      // Stage 1 runs have no decision event at all: the unit simply worked itself.
      u.choices = [{
        when: "start", by: null, final: "work_myself", fallback: false, parts: null, tasks: null, source: "legacy", seq: u.createdSeq,
        attempts: [{ attempt: 1, tool: "work_myself", reason: "", accepted: true, refused: null, rules: [], next: "proceed", forced: false, seq: u.createdSeq, checkSeq: null }],
      }];
    }
    for (const c of u.choices) {
      if (c.parts == null && (c.final === "divide")) c.parts = kids || null;
      if (c.tasks == null && c.final === "hand_out") c.tasks = u.tasks.length || null;
    }
    u.s1 = s1Items(w, work);
  }

  return {
    rootId, units: new Map([...work].map(([id, w]) => [id, w.unit])), order, alarms: [...alarms.values()],
    lastSeq: n > 0 ? events[n - 1].seq : -1, count: n, finished,
  };
}

function s1Items(w: Work, work: Map<string, Work>): S1Item[] {
  const u = w.unit;
  const children = u.children.map((id) => work.get(id)!).filter(Boolean);
  const byTask = new Map(children.filter((c) => c.unit.fromTask).map((c) => [c.unit.fromTask!, c]));
  const unitItem = (c: Work): S1Item => ({
    key: c.unit.id, kind: "unit", title: c.unit.title || c.unit.id, status: c.unit.status, owns: c.unit.owns,
    spent: c.unit.systems.s3.spent || c.childSpentReported || 0, unitId: c.unit.id, taskId: c.unit.fromTask,
    audited: w.audited.has(c.unit.id), coordinated: w.coordinated.has(c.unit.id), unhealthy: w.unhealthy.has(c.unit.id),
    seq: c.unit.createdSeq,
  });
  const items: S1Item[] = [];
  const used = new Set<string>();
  for (const t of u.tasks) {
    const promoted = byTask.get(t.id);
    if (promoted) {
      // a promoted task keeps what S2/S3* already did for the task it replaced
      const it = unitItem(promoted);
      items.push({ ...it, coordinated: it.coordinated || t.merged, audited: it.audited || t.audited });
      used.add(promoted.unit.id);
      continue;
    }
    items.push({
      key: "task:" + t.id, kind: "task", title: t.title, status: t.status, owns: t.owns, spent: t.spent, unitId: null,
      taskId: t.id, audited: t.audited, coordinated: t.merged, unhealthy: false, seq: t.seq,
    });
  }
  for (const c of children) if (!used.has(c.unit.id)) items.push(unitItem(c));
  if (items.length) return items;
  const chose = u.choices.at(-1);
  if (w.worked || chose?.final === "work_myself" || (chose?.final == null && chose?.attempts.at(-1)?.tool === "work_myself")) {
    return [{
      key: "worker", kind: "worker", title: "its own worker", status: u.status, owns: u.owns, spent: w.ownSpent,
      unitId: null, taskId: null, audited: w.selfAudited, coordinated: false, unhealthy: false, seq: u.createdSeq,
    }];
  }
  return [{
    key: "pending", kind: "pending", title: chose ? "starting…" : "deciding…", status: "pending", owns: u.owns, spent: null,
    unitId: null, taskId: null, audited: false, coordinated: false, unhealthy: false, seq: u.createdSeq,
  }];
}

/** Ancestors + self, root first: ["u-x", "u-x.c2", "u-x.c2.c1"]. Empty when unknown. */
export function pathTo(model: VsmModel, id: string | null | undefined): string[] {
  const out: string[] = [];
  let cur = id ? model.units.get(id) : undefined;
  const guard = new Set<string>();
  while (cur && !guard.has(cur.id)) {
    guard.add(cur.id);
    out.unshift(cur.id);
    cur = cur.parent ? model.units.get(cur.parent) : undefined;
  }
  return out[0] === model.rootId ? out : [];
}

/** Deepest level below the root (root = 0). */
export function treeDepth(model: VsmModel): number {
  let d = 0;
  for (const id of model.order) d = Math.max(d, model.units.get(id)?.depth ?? 0);
  return d;
}

/** Alarms that show on a unit's diagram: raised by it or one of its S1 units, or routed to it. */
export function alarmsAt(model: VsmModel, unitId: string): Alarm[] {
  const u = model.units.get(unitId);
  if (!u) return [];
  const kids = new Set(u.children);
  return model.alarms.filter((a) => a.unit === unitId || a.to === unitId || (a.unit != null && kids.has(a.unit)));
}

/** The unit whose diagram an event belongs to (for the side sheet and the replay highlight). */
export function eventOwner(e: VsmEvent, model: VsmModel): string | null {
  const d = e.data ?? {};
  if (e.type === "unit_choice" || e.type === "unit_choice_checked") return choiceUnit(e);
  if (e.type === "health_signal" || e.type === "diagnosis") {
    const about = str(d.unit_id) || e.unit_id || "";
    return str(d.by) || model.units.get(about)?.parent || parentById(about) || about || null;
  }
  return e.unit_id ?? model.rootId;
}

/** Which box of its owner's diagram an event lights up. */
export function eventBox(e: VsmEvent): BoxRef["box"] {
  if (e.type === "health_signal") return "S3";
  const t = boxTag(e);
  if (t === "S5" || t === "S4" || t === "S3" || t === "S3*" || t === "S2" || t === "alarm") return t;
  return "s1";
}

const S1_SKIP = new Set(["notice", "limit_info", "session_started", "other"]);

/** The events behind a clicked box, oldest first (only the given prefix). */
export function boxEvents(events: VsmEvent[], model: VsmModel, ref: BoxRef, cut: number = events.length): VsmEvent[] {
  const n = Math.min(cut, events.length);
  const out: VsmEvent[] = [];
  const u = model.units.get(ref.unit);
  if (!u) return out;
  const item = ref.item ? u.s1.find((s) => s.key === ref.item) : undefined;
  const alarmIds = ref.box === "alarm" ? new Set(alarmsAt(model, ref.unit).map((a) => a.id)) : null;
  for (let i = 0; i < n; i++) {
    const e = events[i];
    if (ref.box === "alarm") {
      if (boxTag(e) === "alarm" && alarmIds!.has(str(e.data?.alarm_id))) out.push(e);
      continue;
    }
    if (ref.box === "s1" || ref.box === "env") {
      if (!item) continue;
      if (S1_SKIP.has(e.type)) continue;
      if (item.kind === "unit" && item.unitId) {
        const mine = e.unit_id === item.unitId && e.src === "ours";
        const aboutIt = e.unit_id === ref.unit && str(e.data?.unit_id) === item.unitId;
        const asTask = item.taskId && e.unit_id === ref.unit && e.task_id === item.taskId && e.src === "ours";
        if (mine || aboutIt || asTask) out.push(e);
      } else if (item.kind === "task" && item.taskId) {
        if (e.unit_id === ref.unit && e.task_id === item.taskId && e.src === "ours") out.push(e);
      } else if (item.kind === "worker") {
        if (e.unit_id === ref.unit && e.src === "ours" && !e.task_id && boxTag(e) === "S1") out.push(e);
      }
      continue;
    }
    if (e.src !== "ours") continue;
    if (eventOwner(e, model) !== ref.unit) continue;
    if (eventBox(e) === ref.box) out.push(e);
  }
  return out;
}
