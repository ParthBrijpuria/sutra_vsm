// VSM tab (one mode, part B1): the pure parts. Model (events → tree/systems/choice), replay steps,
// captions, layout, LOD, the zoom state machine and breadcrumbs. Runs over every fixture in
// src/fixtures/v2/vsm_fixtures.ts plus targeted checks on the real runs.
import { describe, expect, test } from "vitest";
import { VSM_FIXTURES } from "../../fixtures/v2/vsm_fixtures";
import type { VsmEvent } from "../../api";
import { buildCaption } from "./caption";
import { choiceFromLegacy, choicesFromContract, choiceSentence, plainReason } from "./choice";
import {
  compose, fitTransform, innerTransform, invert, layoutLevel, lodFor, MAX_VISIBLE, ownsLabel, visibleCount,
} from "./layout";
import { alarmsAt, boxEvents, buildVsm, pathTo, treeDepth } from "./model";
import { cutForStep, isStep, segments, stepForCut, stepIndices, STEP_TYPES } from "./steps";
import { breadcrumbs, current, initialZoom, unitParam, zoomReducer, type ZoomState } from "./zoom";

const F = VSM_FIXTURES;
const unfold = F["unfold 830da318 (2 levels)"];
const handout = F["hand out 62fd9a8d (alarm, integration round)"];
const contract = F["CONTRACT SAMPLE (830da318 + unit_choice)"];
const restructure = F["stage 5 restructure + rollback"];
const recursive = F["stage 4 recursive"];
const execute = F["execute 534ae1ab"];

let seq = 0;
function ev(type: string, data: Record<string, unknown> = {}, extra: Partial<VsmEvent> = {}): VsmEvent {
  return {
    seq: seq++, run_id: "r", engine: "fake", src: "ours", type, time: "2026-12-15T10:00:00Z", unit_id: "u-r",
    parent_unit_id: null, turn: 0, summary: type, data, meaningful: true, ...extra,
  };
}

describe("model", () => {
  test.each(Object.entries(F))("%s: every replay step folds without throwing, root first", (_name, run) => {
    const events = run.events;
    const steps = stepIndices(events);
    expect(steps.length).toBeGreaterThan(0);
    for (let k = 0; k <= steps.length; k++) {
      const m = buildVsm(events, cutForStep(steps, k, events.length));
      if (m.rootId) {
        expect(m.order[0]).toBe(m.rootId);
        for (const id of m.order) {
          const u = m.units.get(id)!;
          expect(u.s1.length).toBeGreaterThan(0);
          expect(buildCaption(m, id)).not.toMatch(/\bmode\b/i);
        }
      }
    }
  });

  test("830da318: a two-level tree; the root divided into 3 viable units, c1/c2 handed out tasks, c3 worked itself", () => {
    const m = buildVsm(unfold.events);
    const root = m.units.get(m.rootId!)!;
    expect(m.rootId).toBe("u-830da318");
    expect(root.children).toEqual(["u-830da318.c1", "u-830da318.c2", "u-830da318.c3"]);
    expect(root.s1.map((s) => s.kind)).toEqual(["unit", "unit", "unit"]);
    expect(treeDepth(m)).toBe(1);
    expect(root.choices[0].final).toBe("divide");
    expect(root.choices[0].parts).toBe(3);
    expect(root.choices[0].source).toBe("legacy");
    const c1 = m.units.get("u-830da318.c1")!;
    expect(c1.choices[0].final).toBe("hand_out");
    expect(c1.s1.map((s) => s.key)).toEqual(["task:T1", "task:T2", "task:T3", "task:T4", "task:T5"]);
    const c3 = m.units.get("u-830da318.c3")!;
    expect(c3.choices[0].final).toBe("work_myself");
    expect(c3.s1).toHaveLength(1);
    expect(c3.s1[0].kind).toBe("worker");
    expect(c3.status).toBe("done");
    // S3: carves and spend; S3*: spot checks of the children; S2: the registry
    expect(root.systems.s3.carves).toBe(3);
    expect(root.systems.s3.budget).toBe(12);
    expect(root.systems.s3.spent).toBeGreaterThan(0.3);
    expect(root.systems.s3x.spotChecks).toBe(3);
    expect(root.systems.s2.registryVersion).toBe(1);
    expect(root.s1.every((s) => s.audited)).toBe(true);
    expect(root.systems.s5.charter?.customer).toMatch(/personal money tracking/);
  });

  test("units appear when they are created (prefix state)", () => {
    const events = unfold.events;
    const created = events.findIndex((e) => e.type === "unit_created");
    const before = buildVsm(events, created);
    const after = buildVsm(events, created + 1);
    const ids = (m: ReturnType<typeof buildVsm>) => m.units.get(m.rootId!)!.children;
    // The org graph already listed the planned child before it was created.
    expect(ids(after).length).toBeGreaterThanOrEqual(ids(before).length);
    const first = buildVsm(events, events.findIndex((e) => e.type === "orggraph_version" && e.data.version === 2));
    expect(first.units.get(first.rootId!)!.children).toEqual([]);
    expect(first.units.get(first.rootId!)!.s1[0].kind).toBe("pending");
    expect(buildVsm(events, 0).rootId).toBeNull();
  });

  test("62fd9a8d: hand out 5 tasks after the kernel refused divide; an alarm opens and resolves", () => {
    const events = handout.events;
    const m = buildVsm(events);
    const root = m.units.get(m.rootId!)!;
    const c = root.choices[0];
    expect(c.source).toBe("legacy");
    expect(c.final).toBe("hand_out");
    expect(c.tasks).toBe(5);
    expect(c.attempts.map((a) => [a.tool, a.accepted])).toEqual([["divide", false], ["hand_out", true]]);
    expect(c.attempts[0].refused).toMatch(/no unfold candidate passes its rules/);
    expect(root.s1.map((s) => s.title)).toContain("Database storage layer");
    expect(root.s1).toHaveLength(5);
    const alarmAt = events.findIndex((e) => e.type === "alarm_raised");
    expect(alarmsAt(buildVsm(events, alarmAt + 1), m.rootId!).filter((a) => a.open)).toHaveLength(1);
    expect(alarmsAt(m, m.rootId!).filter((a) => a.open)).toHaveLength(0);
    expect(root.status).toBe("over_budget");
  });

  test("stage 5: health signals reach the parent's S3, the restructure and its rollback count", () => {
    const m = buildVsm(restructure.events);
    const root = m.units.get(m.rootId!)!;
    expect(root.systems.s3.health.length).toBe(2);
    expect(root.systems.s3.restructures).toBe(2);
    expect(root.systems.s4.diagnoses).toBe(2);
    expect(root.s1.find((s) => s.unitId === "u-9de70a9b.c2")?.unhealthy).toBe(true);
    expect(root.systems.s3x.mismatches).toBe(4);
  });

  test("split and merge from restructure_applied; a rollback's org graph brings units back", () => {
    seq = 0;
    const events = [
      ev("unit_started", { unit_id: "u-r", budget: { budget_usd: 2 } }),
      ev("orggraph_version", { version: 1, orggraph: { units: [{ unit_id: "u-r", parent: null, depth: 0, title: "root" }] } }),
      ev("restructure_applied", { unit_id: "u-r", op: "split", plan: { op: "split", add: [
        { unit_id: "u-r.c1", parent: "u-r", depth: 1, title: "a", owns: ["a/"] },
        { unit_id: "u-r.c2", parent: "u-r", depth: 1, title: "b", owns: ["b/"] }] } }),
      ev("restructure_applied", { unit_id: "u-r.c2", op: "merge", plan: { op: "merge", remove: ["u-r.c2"], target: "u-r.c1" } }),
      ev("orggraph_version", { version: 3, op: "rollback", orggraph: { units: [
        { unit_id: "u-r", parent: null, depth: 0, title: "root" },
        { unit_id: "u-r.c1", parent: "u-r", depth: 1, title: "a" },
        { unit_id: "u-r.c2", parent: "u-r", depth: 1, title: "b" }] } }),
      ev("orggraph_version", { version: 4, orggraph: { units: [
        { unit_id: "u-r", parent: null, depth: 0, title: "root" }, { unit_id: "u-r.c1", parent: "u-r", depth: 1, title: "a" }] } }),
    ];
    const kids = (k: number) => buildVsm(events, k).units.get("u-r")!.children;
    expect(kids(2)).toEqual([]);
    expect(kids(3)).toEqual(["u-r.c1", "u-r.c2"]);
    expect(kids(4)).toEqual(["u-r.c1"]);
    expect(kids(5)).toEqual(["u-r.c1", "u-r.c2"]);
    expect(kids(6)).toEqual(["u-r.c1"]);
  });

  test("boxEvents: S3* lists audits and spot checks, alarm lists the alarm, a task lists its own events", () => {
    const events = handout.events;
    const m = buildVsm(events);
    const root = m.rootId!;
    const s3x = boxEvents(events, m, { unit: root, box: "S3*" }).map((e) => e.type);
    expect(s3x).toContain("audit_verdict");
    expect(s3x).toContain("review_findings");
    expect(new Set(boxEvents(events, m, { unit: root, box: "alarm" }).map((e) => e.type))).toEqual(
      new Set(["alarm_raised", "alarm_routed", "alarm_resolved"]));
    const t3 = boxEvents(events, m, { unit: root, box: "s1", item: "task:T3" });
    expect(t3.every((e) => e.task_id === "T3")).toBe(true);
    expect(t3.map((e) => e.type)).toContain("task_rework");
    expect(boxEvents(events, m, { unit: root, box: "S5" }).map((e) => e.type)).toContain("charter_set");
    expect(boxEvents(events, m, { unit: root, box: "S2" }).map((e) => e.type)).toContain("plan_accepted");
    expect(boxEvents(events, m, { unit: root, box: "S3" }).map((e) => e.type)).toContain("work_mode_chosen");
  });
});

describe("choice", () => {
  test("old runs: execute → worked itself, delegate → handed out N tasks, unfold → divided into N units", () => {
    seq = 0;
    const ex = choiceFromLegacy([ev("work_mode_chosen", { mode: "execute", reason: "small job: size unknown, 1 done check (< 8), 4 files named" })], null, null)!;
    expect(ex.final).toBe("work_myself");
    expect(choiceSentence(ex)).toBe("worked itself because it is a small job (1 done check)");
    const del = choiceFromLegacy([ev("work_mode_chosen", { mode: "delegate", reason: "x" })], 5, null)!;
    expect(choiceSentence(del)).toBe("chose to hand out 5 tasks because x");
    const un = choiceFromLegacy([ev("unfold_decision", { chosen: "unfold", reason: "unfold 3 (by area) wins with net +2.13; execute: net -7.00",
      candidates: [{ kind: "unfold", chosen: true, children: [{}, {}, {}], rules: [{ rule: "r", passed: true }] }] })], null, null)!;
    expect(choiceSentence(un)).toBe("chose to divide into 3 viable units because it scored best of the options (net +2.13)");
    expect(un.attempts[0].rules).toEqual([{ rule: "r", passed: true, detail: "", hard: true }]);
    expect(choiceFromLegacy([], null, null)).toBeNull();
    expect(plainReason("26 done checks across 10 files; plan has width 2")).toBe("it has 26 done checks across 10 files and 2 can run side by side");
  });

  test("new events: a refusal, a re-choice and the kernel's fallback", () => {
    seq = 0;
    const cs = choicesFromContract([
      ev("unit_choice", { tool: "divide", attempt: 1, when: "start", reason: "big", parts: [{}, {}, {}, {}] }),
      ev("unit_choice_checked", { tool: "divide", accepted: false, attempt: 1, refused: "two parts own x", next: "re_choose",
        rules: [{ rule: "disjoint ownership", passed: false, detail: "x twice", hard: true }] }),
      ev("unit_choice", { tool: "divide", attempt: 2, when: "start", reason: "its parts barely share files", parts: [{}, {}, {}] }),
      ev("unit_choice_checked", { tool: "divide", accepted: true, attempt: 2, next: "proceed", rules: [] }),
      ev("unit_choice", { tool: "divide", attempt: 1, when: "mid_work", by: "T3", reason: "two jobs", parts: [{}, {}] }),
      ev("unit_choice_checked", { tool: "divide", accepted: true, attempt: 1, next: "proceed", rules: [] }),
    ]);
    expect(cs).toHaveLength(2);
    expect(cs[0].attempts.map((a) => a.accepted)).toEqual([false, true]);
    expect(cs[0].attempts[0].rules[0]).toEqual({ rule: "disjoint ownership", passed: false, detail: "x twice", hard: true });
    expect(cs[0].parts).toBe(3);
    expect(choiceSentence(cs[0])).toBe("chose to divide into 3 viable units because its parts barely share files");
    expect(cs[1].when).toBe("mid_work");
    expect(choiceSentence(cs[1])).toBe("mid-work, T3 chose to divide into 2 viable units because two jobs");

    const fb = choicesFromContract([
      ev("unit_choice", { tool: "hand_out", attempt: 1, reason: "a" }),
      ev("unit_choice_checked", { tool: "hand_out", accepted: false, attempt: 1, refused: "width 1", next: "re_choose" }),
      ev("unit_choice", { tool: "hand_out", attempt: 2, reason: "b" }),
      ev("unit_choice_checked", { tool: "hand_out", accepted: false, attempt: 2, refused: "width 1", next: "re_choose" }),
      ev("unit_choice", { tool: "divide", attempt: 3, reason: "c" }),
      ev("unit_choice_checked", { tool: "divide", accepted: false, attempt: 3, refused: "depth", next: "fallback" }),
    ]);
    expect(fb).toHaveLength(1);
    expect(fb[0].fallback).toBe(true);
    expect(fb[0].final).toBe("work_myself");
    expect(choiceSentence(fb[0])).toMatch(/fell back to working itself after the kernel refused/);
  });

  test("the contract sample: the root's refusal + re-choice, c2's mid-work divide by T3 becomes a depth-2 unit", () => {
    const m = buildVsm(contract.events);
    const root = m.units.get(m.rootId!)!;
    expect(root.choices[0].source).toBe("unit_choice");
    expect(root.choices[0].attempts.map((a) => a.accepted)).toEqual([false, true]);
    const c2 = m.units.get("u-830da318.c2")!;
    expect(c2.choices.map((c) => c.when)).toEqual(["start", "mid_work"]);
    expect(c2.s1.map((s) => s.kind)).toEqual(["task", "task", "unit"]);
    expect(c2.s1[2].unitId).toBe("u-830da318.c2.t3");
    expect(treeDepth(m)).toBe(2);
    expect(m.units.get("u-830da318.c2.t3")!.choices[0].final).toBe("work_myself");
    const c1Help = m.alarms.find((a) => a.type === "help")!;
    expect(c1Help.unit).toBe("u-830da318.c1");
    expect(c1Help.open).toBe(false);
    expect(alarmsAt(m, m.rootId!).map((a) => a.id)).toContain(c1Help.id);
  });
});

describe("replay", () => {
  test("the step filter keeps structural and system events, never tokens or samples", () => {
    for (const t of ["unit_started", "unit_created", "orggraph_version", "unit_choice", "unit_choice_checked", "alarm_raised",
      "alarm_resolved", "restructure_applied", "restructure_rolled_back", "spot_check", "merge_done", "registry_version"]) {
      expect(isStep({ src: "ours", type: t })).toBe(true);
    }
    for (const t of ["call_started", "call_finished", "task_status", "commitment_sample", "load_sample", "check_result"]) {
      expect(isStep({ src: "ours", type: t })).toBe(false);
    }
    expect(isStep({ src: "agent", type: "unit_started" })).toBe(false);
    expect(STEP_TYPES.has("tool_call")).toBe(false);
    const steps = stepIndices(unfold.events);
    expect(steps.length).toBeLessThan(unfold.events.length / 5);
    expect(steps.length).toBeGreaterThan(50);
  });

  test("step k folds the prefix up to its event; the last step folds everything", () => {
    const events = unfold.events;
    const steps = stepIndices(events);
    expect(cutForStep(steps, 0, events.length)).toBe(0);
    expect(cutForStep(steps, 1, events.length)).toBe(steps[0] + 1);
    expect(cutForStep(steps, steps.length, events.length)).toBe(events.length);
    expect(stepForCut(steps, events.length)).toBe(steps.length);
    expect(stepForCut(steps, cutForStep(steps, 7, events.length))).toBe(7);
    const k = steps.findIndex((i) => events[i].type === "unit_started" && events[i].unit_id === "u-830da318.c1") + 1;
    expect(buildVsm(events, cutForStep(steps, k - 1, events.length)).units.get("u-830da318.c1")?.status).not.toBe("running");
    expect(buildVsm(events, cutForStep(steps, k, events.length)).units.get("u-830da318.c1")?.status).toBe("running");
  });

  test("alarm pulse: open from alarm_raised, off after alarm_resolved", () => {
    const events = unfold.events;
    const steps = stepIndices(events);
    const raised = steps.findIndex((i) => events[i].type === "alarm_raised") + 1;
    const resolved = steps.findIndex((i) => events[i].type === "alarm_resolved") + 1;
    const open = (k: number) => alarmsAt(buildVsm(events, cutForStep(steps, k, events.length)), "u-830da318").filter((a) => a.open).length;
    expect(open(raised - 1)).toBe(0);
    expect(open(raised)).toBe(1);
    expect(open(resolved - 1)).toBe(1);
    expect(open(resolved)).toBe(0);
  });

  test("progress segments cover every step once", () => {
    expect(segments(0)).toEqual([]);
    expect(segments(5)).toEqual([1, 2, 3, 4, 5].map((i) => ({ from: i, to: i })));
    const s = segments(110, 48);
    expect(s).toHaveLength(48);
    expect(s[0].from).toBe(1);
    expect(s.at(-1)!.to).toBe(110);
    for (let i = 1; i < s.length; i++) expect(s[i].from).toBe(s[i - 1].to + 1);
  });
});

describe("caption", () => {
  test("divide, hand out, work myself, still deciding, refusal, open alarm", () => {
    const m = buildVsm(unfold.events);
    expect(buildCaption(m, "u-830da318")).toBe(
      "This unit chose to divide into 3 viable units because it scored best of the options (net +2.13); S3 gave each $2.96. It finished failed, spending $0.74.");
    expect(buildCaption(m, "u-830da318.c3")).toMatch(/^This unit worked itself because it is a small job \(3 done checks\)\. It finished done/);
    expect(buildCaption(m, "u-830da318.c2")).toMatch(/^This unit chose to hand out 3 tasks because it has 26 done checks across 10 files and 2 can run side by side; 3 of 3 done\./);
    const h = buildVsm(handout.events);
    expect(buildCaption(h, h.rootId!)).toMatch(/hand out 5 tasks because the plan lets 3 tasks run side by side; the kernel first refused to let it divide into viable units \(no unfold candidate passes its rules\); 3 of 5 done/);
    const e = buildVsm(execute.events);
    expect(buildCaption(e, e.rootId!)).toMatch(/^This unit worked itself\./);
    const events = handout.events;
    const open = buildVsm(events, events.findIndex((e) => e.type === "alarm_raised") + 1);
    expect(buildCaption(open, open.rootId!)).toMatch(/1 alarm is open\./);
    const early = buildVsm(unfold.events, 3);
    expect(buildCaption(early, early.rootId!)).toBe("This unit is still deciding how to do its work.");
    const c = buildVsm(contract.events);
    expect(buildCaption(c, "u-830da318.c2")).toMatch(/Then, mid-work, T3 chose to divide into 2 viable units because/);
    expect(buildCaption(c, c.rootId!)).toMatch(/because its three packages barely share files; the kernel refused its first try \(bank importer and receipts importer both own importers\/__init__\.py\); S3 gave each \$2\.96/);
  });
});

describe("layout", () => {
  test("deterministic, rows in order, nothing overlaps", () => {
    const a = layoutLevel(3);
    expect(layoutLevel(3)).toEqual(a);
    expect(a.rows.map((r) => r.index)).toEqual([0, 1, 2]);
    for (let i = 1; i < a.rows.length; i++) {
      const p = a.rows[i - 1], r = a.rows[i];
      expect(r.s1.cy - p.s1.cy).toBeGreaterThanOrEqual(p.s1.r + r.s1.r);
      expect(r.env.cy - r.env.ry).toBeGreaterThanOrEqual(p.env.cy + p.env.ry - 1e-9);
    }
    // the top boxes stack, and S3* / S2 sit above the first row's circle
    expect(a.s4.y).toBeGreaterThanOrEqual(a.s5.y + a.s5.h);
    expect(a.s3.y).toBeGreaterThanOrEqual(a.s4.y + a.s4.h);
    expect(a.s3x.y + a.s3x.h).toBeLessThanOrEqual(a.rows[0].s1.cy - a.rows[0].s1.r);
    expect(a.rows[0].s1.cx + a.rows[0].s1.r).toBeLessThan(a.rows[0].mgmt.x);
    expect(a.rows[0].mgmt.x + a.rows[0].mgmt.w).toBeLessThan(a.rail.x);
    expect(a.height).toBeGreaterThan(a.rows[2].s1.cy + a.rows[2].s1.r);
    // a single S1 still draws the full diagram
    expect(layoutLevel(1).rows).toHaveLength(1);
    expect(layoutLevel(0).rows).toHaveLength(1);
  });

  test("up to 7 S1s per level, then a '+n more' stack that expands", () => {
    expect(MAX_VISIBLE).toBe(7);
    expect(visibleCount(7)).toEqual({ shown: 7, hidden: 0 });
    expect(visibleCount(12)).toEqual({ shown: 7, hidden: 5 });
    expect(visibleCount(12, { expanded: true })).toEqual({ shown: 12, hidden: 0 });
    const l = layoutLevel(12);
    expect(l.rows).toHaveLength(7);
    expect(l.more?.hidden).toBe(5);
    expect(l.more!.y).toBeGreaterThan(l.rows[6].y);
    expect(layoutLevel(12, { expanded: true }).rows).toHaveLength(12);
    expect(layoutLevel(12, { expanded: true }).more).toBeNull();
  });

  test("fit, inner and the seamless zoom maths", () => {
    const plate = layoutLevel(3);
    const fit = fitTransform(plate, { width: 1000, height: 700 });
    expect(plate.width * fit.k).toBeLessThanOrEqual(1000);
    expect(plate.height * fit.k).toBeLessThanOrEqual(700);
    expect(fit.x).toBeGreaterThanOrEqual(0);
    const circle = plate.rows[1].s1;
    const inner = innerTransform(circle, plate);
    // the child plate's corners stay inside the circle
    for (const [x, y] of [[0, 0], [plate.width, 0], [0, plate.height], [plate.width, plate.height]]) {
      const px = inner.k * x + inner.x, py = inner.k * y + inner.y;
      expect(Math.hypot(px - circle.cx, py - circle.cy)).toBeLessThanOrEqual(circle.r);
    }
    // the parent view that shows the child plate exactly where its own fit puts it
    const v = compose(fit, invert(inner));
    const both = compose(v, inner);
    expect(both.k).toBeCloseTo(fit.k);
    expect(both.x).toBeCloseTo(fit.x);
    expect(both.y).toBeCloseTo(fit.y);
  });

  test("level of detail: full, miniatures down to 2 levels, then a dot", () => {
    expect([0, 1, 2, 3, 4].map(lodFor)).toEqual(["full", "mini", "mini", "dot", "dot"]);
    expect(ownsLabel(["ledger/", "tests/x.py", "y"])).toBe("ledger/ +2");
    expect(ownsLabel([])).toBe("");
  });
});

describe("zoom", () => {
  const m = buildVsm(recursive.events);
  const reduce = zoomReducer(m);
  const root = m.rootId!;
  const c1 = root + ".c1";

  test("select, enter (the selected S1), done, exit, Esc", () => {
    let s: ZoomState = initialZoom(root);
    expect(current(s)).toBe(root);
    s = reduce(s, { type: "enter" });
    expect(current(s)).toBe(root); // nothing selected
    s = reduce(s, { type: "select", key: c1 });
    expect(s.selected).toBe(c1);
    s = reduce(s, { type: "enter" });
    expect(s.path).toEqual([root, c1]);
    expect(s.anim).toEqual({ kind: "in", from: root, to: c1 });
    expect(reduce(s, { type: "exit" })).toBe(s); // busy animating
    s = reduce(s, { type: "done" });
    expect(s.anim).toBeNull();
    s = reduce(s, { type: "exit" });
    expect(s.path).toEqual([root]);
    expect(s.anim?.kind).toBe("out");
    expect(s.selected).toBe(c1); // the unit we left stays selected
    s = reduce(s, { type: "done" });
    s = reduce(s, { type: "esc" });
    expect(s.selected).toBeNull();
    expect(reduce(s, { type: "esc" })).toEqual(s); // at the root, Esc does nothing more
    s = reduce(s, { type: "enter", unit: c1 });
    s = reduce(reduce(s, { type: "done" }), { type: "esc" });
    expect(s.path).toEqual([root]);
  });

  test("only child units can be entered (not tasks or the worker)", () => {
    const h = buildVsm(handout.events);
    const r = zoomReducer(h);
    const s = r(initialZoom(h.rootId), { type: "enter", unit: "task:T1" });
    expect(s.path).toEqual([h.rootId]);
  });

  test("breadcrumb jump, URL sync, ?unit= param and breadcrumbs", () => {
    const deep = c1 + ".c2";
    let s = reduce(initialZoom(root), { type: "sync", unit: deep });
    expect(s.path).toEqual([root, c1, deep]);
    expect(s.anim).toBeNull();
    expect(unitParam(s, m)).toBe(deep);
    expect(breadcrumbs(m, s).map((b) => b.label)).toEqual(["root", "c1", "c1.c2"]);
    s = reduce(s, { type: "jump", unit: c1 });
    expect(s.path).toEqual([root, c1]);
    expect(s.anim?.kind).toBe("out");
    s = reduce(reduce(s, { type: "done" }), { type: "jump", unit: root });
    expect(s.path).toEqual([root]);
    expect(unitParam(s, m)).toBeNull();
    s = reduce(s, { type: "jump", unit: deep });
    expect(s.path).toEqual([root, c1, deep]);
    expect(s.anim).toBeNull(); // two levels at once: no animation
    expect(reduce(s, { type: "sync", unit: "u-unknown" })).toBe(s);
    expect(reduce(s, { type: "sync", unit: null }).path).toEqual([root]);
    expect(pathTo(m, deep)).toEqual([root, c1, deep]);
    expect(treeDepth(m)).toBe(2);
  });

  test("an empty run waits for its root", () => {
    const empty = buildVsm([]);
    const s = zoomReducer(empty)(initialZoom(null), { type: "sync", unit: null });
    expect(s.path).toEqual([]);
    expect(buildVsm(execute.events).units.get(buildVsm(execute.events).rootId!)!.s1[0].kind).toBe("worker");
  });
});

describe("choice wording", () => {
  test("an agent's reason reads as a clause after 'because'", async () => {
    const { clause } = await import("./choice");
    expect(clause("The evidence says small job, so I'll build it myself.")).toBe("the evidence says small job, so I'll build it myself");
    expect(clause("UI and API are separate")).toBe("UI and API are separate");
    expect(clause("u-1 owns it. ")).toBe("u-1 owns it");
  });
});
