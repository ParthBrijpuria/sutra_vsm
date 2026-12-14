// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { RunDetail, VsmEvent } from "./api";
import { UnitView } from "./components/UnitView";
import { Timeline } from "./components/Timeline";
import fixture from "./fixtures/stage3_unfold_audit_run.json";

const run = fixture as unknown as RunDetail;
const unit = run.unit!;
const host = document.createElement("div");
let root: ReturnType<typeof createRoot>;

function render(view: React.ReactNode) {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("DOMMatrixReadOnly", class { m22 = 1; });
  vi.stubGlobal("DOMMatrix", class { m22 = 1; });
  root = createRoot(host);
  act(() => root.render(view));
}

afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
});

test("organization preserves the failed attempts and attributes the repair to root", () => {
  render(<UnitView unit={unit} events={run.events} id={run.run_id} resume={() => {}} />);
  const card = host.querySelector<HTMLButtonElement>(".org-node button:has(.st-absorbed)")!;
  expect(card.textContent).toContain("c2 · words");
  expect(card.textContent).toContain("Done checks · dc2");
  act(() => card.click());
  expect(host.querySelector(".org-inspector")?.textContent).toMatch(
    /Attempt 1 failed · retry narrowed to dc2.*Attempt 2 failed · absorbed by parent/s);
  const org = host.querySelector(".org-view")!;
  expect(org.textContent).toContain("Interface registry · v2");
  expect(org.textContent).toContain("calc labels use it");
  expect(org.textContent).toContain("slug v2 · Pushed to running c2");
  expect(org.textContent).toContain("Spot check · c1 · Pass · Attempt 1 · dc1 · passed");
  const integration = Array.from(org.querySelectorAll("article")).find(a => a.textContent?.includes("Spot checks and integration"));
  for (const panel of [org.querySelector(".org-fixes"), integration]) {
    expect(panel?.textContent).toContain("Parent fix · absorb " + unit.unit_id + ".c2 · done");
    expect(panel?.textContent).toContain("Allowed paths · tests/c2/, tests/test_text.py, words/__init__.py, words/text.py");
    expect(panel?.textContent).toContain("Changed files · tests/test_text.py, words/__init__.py, words/text.py");
  }
});

test("timeline names reserve charges, stopped runs, hollow checks and trimmed checks", () => {
  const extra = (type: string, data: VsmEvent["data"], seq: number): VsmEvent => ({
    ...run.events[0], type, seq, data, meaningful: true, unit_id: unit.unit_id,
  });
  const events = run.events.filter(e => ["child_decision", "parent_fix"].includes(e.type));
  events.push(
    extra("over_carve", {unit_id: "c2", over_usd: 0.13, parent_left_usd: 0, stopped: true}, 901),
    extra("spot_check", {unit_id: "c1", passed: false, done_checks: ["dc1", "dc3"], hollow: ["dc3"]}, 902),
    extra("renegotiation", {unit_id: "c2", action: "trim", trigger: "stall", dropped: ["dc4"]}, 903),
    extra("integration_round", {round: 2, fix_units: [{unit_id: unit.unit_id, paths: ["words/"]}]}, 904),
  );
  render(<Timeline events={events} />);
  expect(host.querySelector(".generic")).toBeNull();
  expect(host.querySelector(".is-err")?.textContent).toContain("c2 · $0.13 charged to parent reserve · $0 left · Run stopped");
  expect(host.textContent).toContain("dc1 · passed · dc3 · hollow");
  expect(host.textContent).toContain("trim · stall · Parent took over dc4");
  expect(host.textContent).toContain("Round 2 · Parent fix · words/");
});
