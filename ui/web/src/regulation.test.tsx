// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { RunDetail, VsmEvent } from "./api";
import { Timeline } from "./components/Timeline";
import { UnitView } from "./components/UnitView";
import { Regulation } from "./components/Regulation";
import fixture from "./fixtures/stage4_recursive_run.json";

const run = fixture as unknown as RunDetail;
const unit = run.unit!;
const host = document.createElement("div");
let root: ReturnType<typeof createRoot>;

function setup() {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  root = createRoot(host);
}

afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
});

test("recursive replay shows both branches, inclusive spend, regulation and historical rights", () => {
  setup();
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("DOMMatrixReadOnly", class { m22 = 1; });
  vi.stubGlobal("DOMMatrix", class { m22 = 1; });
  act(() => root.render(<UnitView unit={unit} events={run.events} id={run.run_id} resume={() => {}} />));
  const tree = host.querySelector(".reg-tree")!;
  expect(tree.querySelectorAll(".st-done")).toHaveLength(5);
  expect(tree.querySelectorAll("li li li")).toHaveLength(2);
  expect(tree.querySelector("li li li")?.textContent).toContain(unit.unit_id + ".c1.c1");
  expect(tree.textContent).toContain("Spent $0.7500");
  expect(tree.textContent).toContain("Carved $1.1004 · Spent $0.2100");
  for (const e of run.events.filter(e => e.type === "unfold_decision"))
    expect(tree.textContent).toContain(e.data.reason);
  for (const text of ["4 raised · 1 suppressed", "Level 2", "Resolved by", "Suppressed · rate limit",
    "change approach", "within_charter", "Sent to human", "goal_change", "decide", "propose", "never"])
    expect(host.textContent).toContain(text);
  const charts = host.querySelectorAll('svg[aria-label$="input tokens by event"]');
  expect(charts).toHaveLength(2);
  for (const chart of charts) expect(chart.querySelectorAll("circle")).toHaveLength(6);
  const picker = host.querySelector<HTMLSelectElement>('[aria-label="Functions table version"]')!;
  for (const [value, count] of [["1", 1], ["", 5]] as const) {
    act(() => { picker.value = value; picker.dispatchEvent(new Event("change", { bubbles: true })); });
    expect(host.querySelectorAll(".reg-rights tbody tr")).toHaveLength(count);
  }
});

test("partial replay keeps unresolved alarms and failed candidate rules visible", () => {
  setup();
  const events = structuredClone(run.events.slice(0, run.events.findIndex(e => e.type === "alarm_resolved")));
  const leaf = events.find(e => e.type === "unfold_decision" && e.data.chosen === "execute")!;
  leaf.data.candidates.push({ name: "unfold", rules: [{ passed: false, rule: "depth", detail: "No depth left" }] });
  act(() => root.render(<Regulation unit={unit} events={events} />));
  expect(host.textContent).toContain("unfold failed · depth · No depth left");
  expect(host.textContent).toContain("Routed to");
  expect(host.textContent).not.toContain("Resolved by");
});

test("timeline recognizes regulation and propagated cancellation", () => {
  setup();
  const cancel: VsmEvent = { ...run.events.at(-1)!, seq: 999, type: "cancel_propagated",
    data: { by: "root", reason: "stop", units: [unit.unit_id], killed: 3 } };
  const events = run.events.filter(e => e.seq > run.events.find(e => e.type === "run_closed")!.seq);
  act(() => root.render(<Timeline events={[...events, cancel]} />));
  expect(host.querySelector(".generic")).toBeNull();
  for (const text of ["3 processes killed", "v5 · 5 units", "missing_dependency", "within_charter", "suppressed", "input tokens"])
    expect(host.textContent).toContain(text);
});
