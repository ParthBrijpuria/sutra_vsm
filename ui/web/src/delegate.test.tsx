// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test, vi } from "vitest";
import type { RunDetail } from "./api";
import { Canvas } from "./components/Canvas";
import { UnitView } from "./components/UnitView";
import { eventsToGraph } from "./lib/canvas";
import fixture from "./fixtures/stage2_delegate_run.json";

const run = fixture as unknown as RunDetail;
const unit = run.unit!;

test("delegate Canvas draws dependencies and opens the current task packet", () => {
  const graph = eventsToGraph(run.events, unit);
  expect(graph.edges.map(e => [e.source, e.target])).toEqual([[unit.unit_id + "-T1", unit.unit_id + "-T3"]]);
  expect(graph.counts.S2).toBeGreaterThan(0);
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("DOMMatrixReadOnly", class { m22 = 1; });
  vi.stubGlobal("DOMMatrix", class { m22 = 1; });
  const host = document.createElement("div");
  const root = createRoot(host);
  try {
    act(() => root.render(<Canvas events={run.events} unit={unit} />));
    const cards = host.querySelectorAll<HTMLElement>(".task-card.outcome-done");
    expect(cards).toHaveLength(3);
    expect(cards[1].textContent).toMatch(/T2.*W2.*Check passed.*Rework ×1/);
    act(() => cards[1].click());
    const panel = host.querySelector(".inspector")!;
    expect(panel.querySelector("pre")?.textContent).toBe(unit.tasks!.T2.runs[0].packet);
    expect(panel.textContent).toMatch(/Merged files.*kit\/text.py.*Reads outside packet.*kit\/money.py.*Failed.*Passed.*Task timeline/s);
    expect(panel.querySelector(".timeline")).toBeTruthy();
  } finally {
    act(() => root.unmount());
    vi.unstubAllGlobals();
  }
});

test("Unit shows lanes, proposal decision, management costs and samples", () => {
  const host = document.createElement("div");
  host.innerHTML = renderToStaticMarkup(<UnitView unit={unit} events={run.events} id={run.run_id} resume={() => {}} />);
  expect(host.querySelectorAll(".worker-row")).toHaveLength(2);
  expect(host.querySelectorAll(".lane-bar")).toHaveLength(5);
  expect(host.querySelector(".lane-bar.outcome-need_change")?.getAttribute("title")).toContain("T3");
  expect(host.querySelector(".coordinator")?.textContent).toMatch(/Interfaces v2.*Accepted.*to_money.*small and needed.*Requeued · T1, T3/s);
  expect(host.querySelector(".load-meter")?.textContent).toMatch(/0.133×.*0.03×.*19.17.*\$0.040.*\$0.300/s);
  expect(host.querySelectorAll(".load-chart circle")).toHaveLength(unit.load!.series.length * 2);
});
