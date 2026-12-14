// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunDetail, VsmEvent } from "./api";
import { UnitView } from "./components/UnitView";
import { Timeline } from "./components/Timeline";
import fixture from "./fixtures/stage5_restructure_run.json";

const run = fixture as unknown as RunDetail;
const host = document.createElement("div");
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
});

function replay(events = run.events) {
  act(() => root.render(<UnitView unit={run.unit!} events={events} id={run.run_id} resume={() => {}} />));
}
function rows(title: string) {
  return [...host.querySelectorAll("article")].find(a => a.querySelector("h2")?.textContent?.includes(title))!
    .querySelectorAll(".reg-row");
}

test("generated run shows the rights diff and marks only the reverted version", () => {
  replay();
  expect(host.textContent).toContain("decide · the internal design of your own files");
  const versions = rows("Org-graph timeline");
  expect(versions).toHaveLength(2);
  expect(versions[0].textContent).toContain("adjust rights");
  expect(versions[0].textContent).toContain("Rolled back");
  expect(versions[0].textContent).toContain("Approved by " + run.unit!.unit_id);
  act(() => versions[0].querySelector("summary")!.click());
  expect(versions[0].querySelector("details")!.open).toBe(true);
  expect(versions[0].querySelector("ins")?.textContent).toBe('{"interface_changes":"never"}');
  expect(versions[1].textContent).toContain("rollback");
  expect(versions[1].textContent).not.toContain("Rolled back");
});

test("generated signals lead to a local fix then a checked, applied and rolled back plan", () => {
  const applied = run.events.findIndex(e => e.type === "restructure_applied");
  replay(run.events.slice(0, applied));
  expect(rows("Decision chains")[1].textContent).toContain("Pending");
  replay(run.events.slice(0, applied + 1));
  expect(rows("Decision chains")[1].textContent).toContain("Applied");
  replay();
  const diagnoses = run.events.filter(e => e.type === "diagnosis");
  expect([...rows("Unit health")[0].querySelectorAll("tbody tr")].map(row => row.lastElementChild?.textContent))
    .toEqual(diagnoses.map(d => "Triggered #" + d.seq));
  const chains = rows("Decision chains");
  expect(chains).toHaveLength(2);
  expect(chains[0].textContent).toMatch(/Local fix.*Say what you decided/);
  expect([...chains[1].querySelectorAll("li b")].map(b => b.textContent))
    .toEqual(["health signal", "diagnosis", "proposed", "checked", "checked", "applied", "rolled back"]);
  expect(chains[1].textContent).toMatch(/Rolled back.*report mismatch.*apply.*passed.*health worsened/);
});

function event(seq: number, type: string, data: VsmEvent["data"]): VsmEvent {
  return { ...run.events[0], meaningful: true, seq, type, data };
}

test("interleaved plans for the same unit and operation keep independent decisions", () => {
  const a = { unit_id: "a", op: "split", plan_id: "first" };
  const b = { ...a, plan_id: "second" };
  replay([
    event(1, "restructure_proposed", { ...a, reason: "First plan" }),
    event(2, "restructure_proposed", { ...b, reason: "Second plan" }),
    event(3, "restructure_checked", { ...a, passed: false, ok: false, rule: "cooldown" }),
    event(4, "restructure_checked", { plan_id: b.plan_id, decision: "human", ok: false }),
  ]);
  const chains = rows("Decision chains");
  expect(chains).toHaveLength(2);
  expect(chains[0].textContent).toMatch(/Refused.*First plan.*failed.*cooldown/);
  expect(chains[1].textContent).toMatch(/Human review.*Second plan.*human/);
});

test("incomplete payloads render in regulation and timeline", () => {
  const events = ["health_signal", "diagnosis", "restructure_proposed", "restructure_checked",
    "restructure_applied", "restructure_rolled_back", "unit_paused", "unit_resumed"]
    .map((type, i) => event(i, type, {}));
  events.push(event(9, "orggraph_version", { op: "split", diff: {} }));
  replay(events);
  expect(rows("Decision chains")).toHaveLength(5);
  act(() => root.render(<Timeline events={events} />));
  expect(host.textContent).not.toContain("undefined");
});

test("timeline summarizes both checks, checkpoints and the rollback", () => {
  act(() => root.render(<Timeline events={run.events} />));
  for (const text of ["threshold 2", "adjust rights · apply", "passed · anti_oscillation",
    "Paused", "unit resumed", "health worsened from 0 to 1"])
    expect(host.textContent).toContain(text);
});
