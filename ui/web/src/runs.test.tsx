// @vitest-environment jsdom
// Runs (#/runs): filters live in the hash query, client-side sort, rows link to the run,
// attention chips, clear-filters empty state, "–" fallback for rows without tree fields.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, type RunRow } from "./api";
import { RunsPage } from "./pages/RunsPage";
import { flush, mount, navigate, NOW, RUNS, text, type Mounted } from "./pageTestUtils";

let m: Mounted | null = null;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  vi.spyOn(api, "runs").mockResolvedValue(RUNS);
});

afterEach(() => {
  m?.unmount();
  m = null;
  window.history.replaceState(null, "", "#/");
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const bodyRows = () => [...m!.host.querySelectorAll<HTMLTableRowElement>("tbody tr:not(.is-empty):not(.is-skeleton)")];
const select = (label: string) => m!.host.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
const hashQuery = () => new URLSearchParams(window.location.hash.split("?")[1] ?? "");

async function choose(label: string, value: string) {
  await act(async () => {
    const s = select(label);
    s.value = value;
    s.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await flush();
}

test("table lists every run newest first, rows link to the run, tree shape falls back to –", async () => {
  const rows: RunRow[] = RUNS.map((r) => ({ ...r }));
  delete rows[5].work_mode; delete rows[5].units; delete rows[5].depth;
  vi.mocked(api.runs).mockResolvedValue(rows);
  await navigate("#/runs");
  m = await mount(<RunsPage />);
  const trs = bodyRows();
  expect(trs).toHaveLength(42);
  expect(text(m.host.querySelector(".pg-filter-count"))).toBe("42 runs");
  expect(trs[0].getAttribute("data-href")).toBe(`#/runs/${RUNS[0].run_id}`);
  expect([...m.host.querySelectorAll("thead th")].map((th) => text(th))).toEqual(["Status", "Run", "Shape", "Tests", "Cost", "Time", "Started"]);
  expect(text(trs[1].cells[2])).toBe("4u·d1·–t");
  expect(trs[1].cells[2].querySelector(".pg-shape")!.getAttribute("data-choice")).toBe("divide");
  expect(text(trs[2].cells[2])).toBe("1u·d0·4t"); // a root that handed out 4 tasks
  expect(text(trs[1].cells[3])).toBe("24/24");
  expect(text(trs[5].cells[2])).toBe("–");
  // a goal run has no hidden tests: "audit"
  const goal = RUNS.findIndex((r) => r.task === "goal");
  expect(text(trs[goal].cells[3])).toBe("audit");
  // v3: no blue on the Runs page (New run is the sidebar's outlined button).
  expect(m.host.querySelector(".ui-btn-primary")).toBeNull();
});

test("filters write to the hash query and are read back from it", async () => {
  await navigate("#/runs?shape=divide");
  m = await mount(<RunsPage />);
  expect(bodyRows().map((r) => r.getAttribute("data-href")!.slice(7, 15))).toEqual(["7ae1c320", "830da318", "650ff002"]);
  expect(text(m.host.querySelector(".pg-filter-count"))).toBe("3 of 42 runs");

  await choose("Status", "failed");
  expect(hashQuery().get("status")).toBe("failed");
  expect(hashQuery().get("shape")).toBe("divide");
  expect(bodyRows()).toHaveLength(2);

  await choose("Shape", "");
  await choose("Task", "demo-03");
  expect(window.location.hash).toBe("#/runs?status=failed&task=demo-03");
  expect(bodyRows().every((r) => text(r).includes("demo-03"))).toBe(true);

  await navigate("#/runs?since=24h&task=goal");
  expect(select("Date").value).toBe("24h");
  const day = RUNS.filter((r) => r.task === "goal" && NOW.getTime() - Date.parse(r.started_at!) <= 24 * 3600e3);
  expect(day.length).toBeLessThan(RUNS.filter((r) => r.task === "goal").length); // the range really narrows
  expect(bodyRows()).toHaveLength(day.length);
});

test("search is in the query, an empty result offers Clear filters", async () => {
  await navigate("#/runs");
  m = await mount(<RunsPage />);
  const input = m.host.querySelector<HTMLInputElement>('input[type="search"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "830da318");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await flush();
  expect(hashQuery().get("q")).toBe("830da318");
  expect(bodyRows()).toHaveLength(1);

  await navigate("#/runs?q=no-such-run&mode=delegate");
  expect(text(m.host.querySelector("tbody .ui-empty"))).toContain("No runs match.");
  const clear = [...m.host.querySelectorAll("tbody button")].find((b) => b.textContent === "Clear filters")!;
  await act(async () => (clear as HTMLButtonElement).click());
  await flush();
  expect(window.location.hash).toBe("#/runs");
  expect(bodyRows()).toHaveLength(42);
});

test("client-side sort by cost, kept in the query", async () => {
  await navigate("#/runs");
  m = await mount(<RunsPage />);
  const costHeader = [...m.host.querySelectorAll<HTMLButtonElement>("th button")].find((b) => b.textContent?.includes("Cost"))!;
  await act(async () => costHeader.click());
  await flush();
  expect(hashQuery().get("sort")).toBe("-cost");
  expect(bodyRows()[0].getAttribute("data-href")).toContain("0216b9f7"); // the most expensive run ($1.36)
  await act(async () => costHeader.click());
  await flush();
  expect(hashQuery().get("sort")).toBe("cost");
  const costs = bodyRows().map((r) => text(r.cells[4])).filter((c) => c !== "–").map((c) => Number(c.slice(1)));
  expect(costs).toEqual([...costs].sort((a, b) => a - b));
});

test("running and needs_human runs are prominent: chips filter to them", async () => {
  await navigate("#/runs");
  m = await mount(<RunsPage />);
  const chips = [...m.host.querySelectorAll<HTMLButtonElement>(".pg-chip")];
  expect(chips.map((c) => text(c))).toEqual(["3 need your answer", "1 running"]);
  await act(async () => chips[0].click());
  await flush();
  expect(hashQuery().get("status")).toBe("needs_human");
  expect(bodyRows().map((r) => r.querySelector(".ui-status")!.getAttribute("data-status"))).toEqual(["needs_human", "needs_human", "needs_human"]);
  await choose("Status", "attention");
  expect(bodyRows()).toHaveLength(4);
});
