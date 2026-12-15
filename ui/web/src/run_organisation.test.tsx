// @vitest-environment jsdom
// Run · Organisation (part C): execute (one node, inspector open), delegate (task leaves, Tasks
// pane absorbing v1 Delegation), unfold depth 2 (children, budget carve, rights, audit, registry),
// [ / ] stepping, "paused at checkpoint", and the xyflow Graph view.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunDetail } from "./api";
import { OrganisationTab } from "./run/tabs/OrganisationTab";
import { OrgGraph } from "./run/rc/OrgGraph";
import { indexUnits } from "./run/rc/model";
import { SHELL_EVENTS } from "./ui/shell/events";
import unfold from "./fixtures/v2/stage4_unfold_830da318.json";
import delegate from "./fixtures/v2/stage2_delegate_2de459f0.json";
import execute from "./fixtures/v2/stage1_execute_534ae1ab.json";
import restructure from "./fixtures/stage5_restructure_run.json";
import recursive from "./fixtures/stage4_recursive_run.json";

beforeEach(() => vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true));
afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

async function render(run: RunDetail, query = "", events = run.events) {
  window.location.hash = `#/runs/${run.run_id}/organisation${query ? "?" + query : ""}`;
  const el = document.createElement("div");
  document.body.appendChild(el);
  const root = createRoot(el);
  await act(async () => root.render(<OrganisationTab id={run.run_id} detail={run} events={events} live={false} resume={() => {}} />));
  const go = async (q: string) => {
    await act(async () => {
      window.location.hash = `#/runs/${run.run_id}/organisation?${q}`;
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
  };
  return { el, go, unmount: () => { act(() => root.unmount()); el.remove(); } };
}

const items = (el: HTMLElement) => Array.from(el.querySelectorAll('.rc-tree [role="treeitem"]'));
const inspector = (el: HTMLElement) => el.querySelector(".rc-insp") as HTMLElement | null;

test("execute run: one node, its inspector open on the charter; TASCOI and rights panes", async () => {
  const run = execute as unknown as RunDetail;
  const { el, go, unmount } = await render(run);
  try {
    expect(items(el)).toHaveLength(1);
    expect(items(el)[0].getAttribute("aria-selected")).toBe("true");
    expect(inspector(el)!.getAttribute("aria-label")).toBe("Inspector: root");
    expect(inspector(el)!.textContent).toContain("Done checks");
    expect(Array.from(inspector(el)!.querySelectorAll(".ui-tab-label"), (t) => t.textContent))
      .toEqual(["Charter", "TASCOI", "Rights", "Budget", "Audit", "Interfaces"]);
    await go("pane=tascoi");
    expect(inspector(el)!.textContent).toContain("Transformation");
    expect(inspector(el)!.textContent).toContain("expenses/split.py");
    await go("pane=audit");
    expect(inspector(el)!.textContent).toContain("Round 0");
    expect(inspector(el)!.textContent).toContain("Report");
  } finally {
    unmount();
  }
});

test("delegate run: tasks are leaves; the Tasks pane shows the DAG, packets, attempts and S2", async () => {
  const run = delegate as unknown as RunDetail;
  const { el, go, unmount } = await render(run);
  try {
    expect(items(el).map((i) => i.getAttribute("data-node"))).toEqual([
      run.unit!.unit_id, `${run.unit!.unit_id}#T1`, `${run.unit!.unit_id}#T2`, `${run.unit!.unit_id}#T3`,
    ]);
    expect(el.querySelector('[aria-label="Interfaces"]')!.textContent).toContain("kit.money.to_money(value) -> Decimal");
    // Clicking a task leaf opens the Tasks pane on that task.
    await act(async () => (items(el)[3] as HTMLElement).click());
    expect(window.location.hash).toContain("task=T3");
    await go(`unit=${run.unit!.unit_id}&task=T3&pane=tasks`);
    const insp = inspector(el)!;
    expect(insp.querySelector('[aria-label="Task graph"]')!.textContent).toContain("after T1");
    expect(insp.querySelector('[aria-label="Task T3"]')!.textContent).toContain("Packet sent to the worker");
    expect(insp.querySelector('[aria-label="Task T3"]')!.textContent).toContain("kit/report.py");
    expect(insp.querySelector('[aria-label="S2 coordination"]')!.textContent).toContain("interfaces v1");
    expect(insp.querySelector('[aria-label="Worker lanes"]')!.textContent).toContain("W1");
    expect(insp.querySelectorAll('[aria-label="Tasks"] tbody tr')).toHaveLength(3);
  } finally {
    unmount();
  }
});

test("unfold run (depth 2): children with tasks, budget carve, rights, child audit and registry", async () => {
  const run = unfold as unknown as RunDetail;
  const root = run.unit!.unit_id;
  const { el, go, unmount } = await render(run, `unit=${root}.c2`);
  try {
    const ids = items(el).map((i) => i.getAttribute("data-node"));
    expect(ids.filter((x) => !x!.includes("#"))).toEqual([root, `${root}.c1`, `${root}.c3`, `${root}.c2`]);
    expect(ids.filter((x) => x!.includes("#"))).toHaveLength(8);
    expect(el.querySelector('[data-testid="org-facts"]')!.textContent).toBe("v11 · 4 units · depth 1");
    expect(inspector(el)!.getAttribute("aria-label")).toBe("Inspector: c2");
    expect(inspector(el)!.textContent).toContain("hands out");
    expect(Array.from(inspector(el)!.querySelectorAll(".ui-tab-label"), (t) => t.textContent)).toContain("Tasks");
    await go(`unit=${root}.c2&pane=budget`);
    expect(inspector(el)!.textContent).toContain("Carved");
    expect(inspector(el)!.textContent).toContain("$2.96");
    expect(inspector(el)!.textContent).toContain("Returned to the parent");
    await go(`unit=${root}.c2&pane=rights`);
    expect(inspector(el)!.querySelector('[aria-label="Functions table"]')!.textContent).toContain("interface changes");
    await go(`unit=${root}.c2&pane=audit`);
    expect(inspector(el)!.textContent).toContain("Spot checks by the parent");
    expect(inspector(el)!.textContent).toContain("Child report");
    expect(el.querySelector('[aria-label="Interfaces"]')!.textContent).toContain("registry v1");
    // ] and [ step through units in tree order.
    await act(async () => { window.dispatchEvent(new CustomEvent(SHELL_EVENTS.unitStep, { detail: { delta: 1 } })); });
    expect(inspector(el)!.getAttribute("aria-label")).toBe("Inspector: c2"); // c2 is last: stays
    await act(async () => { window.dispatchEvent(new CustomEvent(SHELL_EVENTS.unitStep, { detail: { delta: -1 } })); });
    expect(inspector(el)!.getAttribute("aria-label")).toBe("Inspector: c3");
  } finally {
    unmount();
  }
});

test("a recursive run nests grandchildren in the tree", async () => {
  const run = recursive as unknown as RunDetail;
  const idx = indexUnits(run.unit);
  expect(Math.max(...idx.depth.values())).toBe(2);
  const { el, unmount } = await render(run);
  try {
    expect(items(el).some((i) => i.getAttribute("aria-level") === "3")).toBe(true);
  } finally {
    unmount();
  }
});

test("units paused at a checkpoint get a badge until they resume", async () => {
  const run = restructure as unknown as RunDetail;
  const cut = run.events.findIndex((e) => e.type === "unit_resumed");
  const { el, unmount } = await render(run, "", run.events.slice(0, cut));
  try {
    const paused = items(el).filter((i) => i.textContent!.includes("Paused at checkpoint")).map((i) => i.getAttribute("data-node"));
    expect(paused).toEqual([`${run.unit!.unit_id}.c1`, `${run.unit!.unit_id}.c2`]);
  } finally {
    unmount();
  }
  const done = await render(run);
  try {
    expect(done.el.textContent).not.toContain("Paused at checkpoint");
  } finally {
    done.unmount();
  }
});

test("graph view draws units and delegate tasks with xyflow", async () => {
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("DOMMatrixReadOnly", class { m22 = 1; });
  const run = unfold as unknown as RunDetail;
  const el = document.createElement("div");
  const root = createRoot(el);
  const onSelect = vi.fn();
  try {
    await act(async () => root.render(<OrgGraph idx={indexUnits(run.unit)} selected={null} task={null} paused={new Set()} onSelect={onSelect} />));
    expect(el.querySelector(".react-flow")).toBeTruthy();
    expect(el.querySelectorAll(".rc-gnode")).toHaveLength(4);
    expect(el.querySelectorAll(".rc-gtask")).toHaveLength(8);
  } finally {
    act(() => root.unmount());
  }
});
