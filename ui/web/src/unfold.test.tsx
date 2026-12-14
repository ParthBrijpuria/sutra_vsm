// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import type { RunDetail } from "./api";
import { UnitView } from "./components/UnitView";
import { Timeline } from "./components/Timeline";
import fixture from "./fixtures/stage3_unfold_run.json";

const run = fixture as unknown as RunDetail;

test("unfold explains the decision, commitments and integration retry, and inspects a child", () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("DOMMatrixReadOnly", class { m22 = 1; });
  vi.stubGlobal("DOMMatrix", class { m22 = 1; });
  const host = document.createElement("div");
  const root = createRoot(host);
  try {
    act(() => root.render(<UnitView unit={run.unit!} events={run.events} id={run.run_id} resume={() => {}} />));
    const cards = host.querySelectorAll<HTMLButtonElement>(".org-node button");
    expect(cards).toHaveLength(2);
    expect(cards[0].textContent).toContain("calc");
    expect(cards[0].querySelector(".st-done")).toBeTruthy();
    expect(cards[1].textContent).toContain("words");
    expect(cards[1].querySelector(".st-over_budget")).toBeTruthy();
    expect(cards[1].textContent).toContain("returned −$0.1538");
    expect(cards[1].textContent).toContain("$0.3156");
    expect(host.querySelector(".chosen")?.textContent).toContain("unfold 2 (by area)");
    const org = host.querySelector(".org-view")!;
    for (const item of ["slug(s: str) -> str", "Renegotiation · extend $0.2000", "Spot check · c1 · Pass",
      "Fix attempt 2 · c2 · over_budget", "Management / work · 2.75", "120.6%", "technology · python model"])
      expect(org.textContent).toContain(item);
    act(() => cards[1].click());
    const inspector = host.querySelector(".org-inspector")!;
    expect(inspector.textContent).toContain("words/text.py with slug");
    expect(inspector.textContent).toContain("Child report · over_budget");
    expect(inspector.textContent).toContain("code checks failed");
    const orgData = structuredClone(run.unit!.org!);
    orgData.renegotiations[0] = { ...orgData.renegotiations[0], action: "trim", usd: null, source: null };
    orgData.spot_checks[0].passed = false;
    Object.values(orgData.children)[0].trust = "low";
    orgData.registry.proposals.push({ unit_id: "c1", interface: "slug", proposal: "Change signature", accept: false, reason: "Incompatible" });
    orgData.registry.notified.push({ interface: "slug", version: 2, units: ["c2"] });
    act(() => root.render(<UnitView unit={{...run.unit!, org: orgData}} events={run.events} id={run.run_id} resume={() => {}} />));
    for (const text of ["Low trust", "MISMATCH", "Rejected Incompatible", "Notified c2", "Renegotiation · trim"])
      expect(host.textContent).toContain(text);
    act(() => root.render(<Timeline events={run.events.filter(e => e.type === "budget_returned").map(e => ({...e, meaningful: true}))} />));
    expect(host.textContent).toContain("overspent $0.1538");
  } finally {
    act(() => root.unmount());
    vi.unstubAllGlobals();
  }
});
