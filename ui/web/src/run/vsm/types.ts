// Types of the VSM tab (one mode, part B1). The model is a pure function of the event prefix:
// events[0..cut) → VsmModel. Nothing here depends on RunDetail.unit, so replay and live runs use
// the same code. Event shapes follow docs/one_mode_plan.md (event contract) and the real logs.
import type { VsmEvent } from "../../api";
import type { STag } from "../../lib/stag";

export type { VsmEvent, STag };

/** The tools a unit can choose (docs/one_mode_plan.md). */
export type ChoiceTool = "work_myself" | "hand_out" | "divide" | "ask_for_help" | "raise_alarm";

export interface ChoiceRule {
  rule: string;
  passed: boolean;
  detail: string;
  hard: boolean;
}

/** One attempt: what the unit chose, and the kernel's check of it (S5). */
export interface ChoiceAttempt {
  attempt: number;
  tool: ChoiceTool;
  reason: string;
  /** null while the kernel has not checked it yet. */
  accepted: boolean | null;
  refused: string | null;
  rules: ChoiceRule[];
  next: "proceed" | "re_choose" | "fallback" | null;
  forced: boolean;
  seq: number;
  checkSeq: number | null;
}

/** A unit's choice: at the start, or mid-work (a worker or a task that divides). Attempts 1..3. */
export interface UnitChoice {
  when: "start" | "mid_work";
  /** The unit, or the task id that asked (a mid-work divide by a task). */
  by: string | null;
  attempts: ChoiceAttempt[];
  /** The tool that ended up running: the last accepted attempt, or the kernel's fallback. */
  final: ChoiceTool | null;
  /** The kernel replaced the choice with work_myself after refusals. */
  fallback: boolean;
  /** Divide: how many parts. Hand out: how many tasks. */
  parts: number | null;
  tasks: number | null;
  /** "unit_choice" (new runs) or "legacy" (derived from unfold_decision / work_mode_chosen). */
  source: "unit_choice" | "legacy";
  seq: number;
}

export interface Tascoi {
  goal: string;
  transformation: string | null;
  actors: string[];
  suppliers: string[];
  customer: string | null;
  owner: string[];
  interveners: string[];
}

export interface Alarm {
  id: string;
  type: string;
  text: string;
  /** The unit where it was raised. */
  unit: string | null;
  /** The unit it was routed to. */
  to: string | null;
  open: boolean;
  raisedSeq: number;
  resolvedSeq: number | null;
  resolution: string | null;
}

export interface HealthSignal {
  unit: string;
  signal: string;
  value: number | null;
  threshold: number | null;
  seq: number;
}

/** What one unit's systems have done so far (counts + the last event per system). */
export interface Systems {
  s5: { charter: Tascoi | null; rulings: number; functionsVersion: number | null; checks: number; last: number | null };
  s4: { proposals: number; diagnoses: number; requirements: number; models: number; scanned: boolean; last: number | null };
  s3: {
    budget: number | null;
    spent: number;
    carved: number;
    carves: number;
    returned: number;
    commitments: number;
    health: HealthSignal[];
    restructures: number;
    last: number | null;
  };
  s3x: { audits: number; passed: number; failed: number; spotChecks: number; mismatches: number; findings: number; last: number | null };
  s2: { interfaces: number; registryVersion: number | null; merges: number; plan: boolean; last: number | null };
}

export type S1Kind = "unit" | "task" | "worker" | "pending";

/** One operational part of a unit: a child unit, a task, the unit's own worker, or a placeholder. */
export interface S1Item {
  key: string;
  kind: S1Kind;
  title: string;
  status: string;
  owns: string[];
  spent: number | null;
  /** kind "unit": the child unit id. */
  unitId: string | null;
  /** kind "task": the task id (also set on a unit promoted from a task). */
  taskId: string | null;
  /** The channels this part used so far (for replay lighting). */
  audited: boolean;
  coordinated: boolean;
  unhealthy: boolean;
  seq: number;
}

export interface VsmUnit {
  id: string;
  parent: string | null;
  depth: number;
  title: string;
  goal: string;
  status: string;
  owns: string[];
  createdSeq: number;
  /** A unit promoted from one of its parent's tasks (mid-work divide). */
  fromTask: string | null;
  removed: boolean;
  children: string[];
  tasks: TaskState[];
  choices: UnitChoice[];
  systems: Systems;
  s1: S1Item[];
}

export interface TaskState {
  id: string;
  title: string;
  owns: string[];
  status: string;
  spent: number;
  audited: boolean;
  merged: boolean;
  seq: number;
}

export interface VsmModel {
  rootId: string | null;
  units: Map<string, VsmUnit>;
  /** Depth-first unit ids, root first (removed units left out). */
  order: string[];
  alarms: Alarm[];
  /** Seq of the last event folded in, -1 when none. */
  lastSeq: number;
  /** The number of events folded in. */
  count: number;
  finished: string | null;
}

/** A clickable part of the diagram; the side sheet lists the events behind it. */
export type BoxKind = "S5" | "S4" | "S3" | "S3*" | "S2" | "alarm" | "env" | "s1";
export interface BoxRef {
  unit: string;
  box: BoxKind;
  /** For box "s1": the S1 item key. */
  item?: string;
}
