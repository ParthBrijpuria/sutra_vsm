// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunDetail } from "./api";
import { UnitView } from "./components/UnitView";
import { Timeline } from "./components/Timeline";
import fixture from "./fixtures/stage5_restructure_run.json";

const run = fixture as unknown as RunDetail;
const host = document.createElement("div");
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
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

test("only structural versions show up, with approvals, field and channel changes and rollback", () => {
  replay();
  const versions = rows("Org-graph timeline");
  expect(versions).toHaveLength(2);
  expect(versions[0].textContent).toContain("v2 · split");
  expect(versions[0].textContent).toContain("Rolled back");
  expect(versions[0].textContent).toContain("Approved by S5");
  act(() => versions[0].querySelector("summary")!.click());
  expect(versions[0].querySelector("details")!.open).toBe(true);
  expect(versions[0].querySelector("del")?.textContent).toBe('["add","subtract"]');
  expect(versions[0].querySelector("ins")?.textContent).toBe("[]");
  expect(versions[1].textContent).toContain("Channel removed · calc to calc.add");
  expect(versions[1].textContent).not.toContain("Rolled back");
});

test("only the latest cited signal in the diagnosed unit is marked", () => {
  replay();
  const [calc, add] = rows("Unit health");
  expect(calc.querySelector("thead")?.textContent).toContain("Threshold");
  expect([...calc.querySelectorAll("tbody tr")].map(row => row.lastElementChild?.textContent))
    .toEqual(["—", "Triggered #4", "—", "Triggered #18"]);
  expect(add.textContent).toContain("Triggered #14");
});

test("applied chain becomes rolled back while a local fix and later refusal stay separate", () => {
  const applied = run.events.findIndex(e => e.type === "restructure_applied");
  replay(run.events.slice(0, applied));
  expect(rows("Decision chains")[0].textContent).toContain("Pending");
  replay(run.events.slice(0, applied + 1));
  expect(rows("Decision chains")[0].textContent).toMatch(/Applied.*escalation rate.*diagnosis.*S3.*S5.*applied/);
  replay();
  const chains = rows("Decision chains");
  expect(chains).toHaveLength(3);
  expect(chains[0].textContent).toMatch(/Rolled back.*regression/);
  expect(chains[1].textContent).toContain("Repeat arithmetic checks");
  expect(chains[2].textContent).toMatch(/Refused.*policy.*cooldown/);
});

test("timeline summarizes all restructuring events including checkpoints", () => {
  act(() => root.render(<Timeline events={run.events} />));
  expect(host.querySelector(".generic")).toBeNull();
  for (const text of ["threshold 0.3", "S3 · apply", "v2 to v3", "Paused · split", "unit resumed", "cooldown"])
    expect(host.textContent).toContain(text);
});
