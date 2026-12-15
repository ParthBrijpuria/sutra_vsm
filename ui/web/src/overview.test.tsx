// @vitest-environment jsdom
// Overview (#/): the one lead line, needs-you cards with Answer, working rows, recent cards, quiet totals, on real run rows.
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, type RunDetail, type RunRow } from "./api";
import { OverviewPage } from "./pages/OverviewPage";
import { mount, NOW, RUNS, text, type Mounted } from "./pageTestUtils";

let m: Mounted | null = null;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  vi.spyOn(api, "run").mockResolvedValue({ unit: { spent_usd: 0.12 } } as unknown as RunDetail);
});

afterEach(() => {
  m?.unmount();
  m = null;
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const stat = (label: string) =>
  [...m!.host.querySelectorAll(".ui-stat")].find((s) => s.querySelector(".ui-stat-label")?.textContent === label)!;

test("KPIs come from the run rows: 30-day spend, runs, hidden-test pass rate, median cost", async () => {
  vi.spyOn(api, "runs").mockResolvedValue(RUNS);
  m = await mount(<OverviewPage />);
  // 42 runs, all within 30 days of NOW; $7.255 spent.
  expect(text(stat("Spend (30d)").querySelector(".ui-stat-value"))).toBe("$7.26");
  expect(text(stat("Spend (30d)"))).toContain("42 runs in 30 days");
  expect(text(stat("Runs").querySelector(".ui-stat-value"))).toBe("42");
  expect(text(stat("Runs"))).toContain("1 running · 3 need you");
  // 21 of the 26 demo runs with hidden tests had every test green.
  expect(text(stat("Hidden-test pass").querySelector(".ui-stat-value"))).toBe("81%");
  expect(text(stat("Hidden-test pass"))).toContain("21/26");
  // Median over the 35 finished runs with a cost.
  expect(text(stat("Median cost").querySelector(".ui-stat-value"))).toBe("$0.099");
});

test("needs attention lists needs_human runs with Answer, then running runs with live spend", async () => {
  vi.spyOn(api, "runs").mockResolvedValue(RUNS);
  m = await mount(<OverviewPage />);
  const rows = [...m.host.querySelectorAll(".pg-attn-row")];
  expect(rows.map((r) => r.getAttribute("data-status"))).toEqual(["needs_human", "needs_human", "needs_human", "running"]);
  const answer = [...rows[0].querySelectorAll("a")].find((a) => a.textContent === "Answer")!;
  const first = RUNS.find((r) => r.status === "needs_human")!;
  expect(first.run_id.startsWith("7157c952")).toBe(true);
  expect(answer.getAttribute("href")).toBe(`#/runs/${first.run_id}`);
  // The running run's spend comes from its unit ledger (the row has no cost until it finishes).
  expect(api.run).toHaveBeenCalledWith(RUNS[0].run_id);
  expect(text(rows[3])).toContain("$0.120");
  expect(rows[3].querySelector('[role="meter"]')?.getAttribute("aria-valuemax")).toBe("12");
});

test("recent runs are cards with tree shape, tests, cost and time; missing tree fields show –", async () => {
  const rows: RunRow[] = RUNS.map((r) => ({ ...r }));
  delete rows[2].work_mode; delete rows[2].units; delete rows[2].depth; // an older index row
  vi.spyOn(api, "runs").mockResolvedValue(rows);
  m = await mount(<OverviewPage />);
  const cards = [...m.host.querySelectorAll<HTMLAnchorElement>("a.pg-runcard")];
  expect(cards).toHaveLength(6);
  expect(cards[1].getAttribute("href")).toBe(`#/runs/${RUNS[1].run_id}`);
  expect(text(cards[1].querySelector(".pg-shape"))).toBe("divides·4 units·depth 1·– tasks");
  expect(cards[1].querySelector(".ui-vsm-glyph")!.getAttribute("data-active")).toBe("S5 S4 S3 S3* S2 S1");
  expect(cards[1].querySelector(".ui-status")?.getAttribute("data-status")).toBe("failed");
  expect(text(cards[1].querySelector(".pg-runcard-foot"))).toBe("Tests 24/24$0.31517h ago");
  expect(text(cards[2].querySelector(".pg-runcard-shape"))).toBe("–");
  expect(text(cards[3].querySelector(".pg-shape"))).toBe("hands out·1 unit·depth 0·7 tasks");
});

test("skeletons while loading, then a quiet empty state with one action", async () => {
  let resolve!: (rows: RunRow[]) => void;
  vi.spyOn(api, "runs").mockReturnValue(new Promise((r) => { resolve = r; }));
  m = await mount(<OverviewPage />);
  expect(m.host.querySelector('[aria-busy="true"]')).not.toBeNull();
  expect(m.host.querySelectorAll(".ui-skeleton").length).toBeGreaterThan(4);
  const { act } = await import("react");
  await act(async () => resolve([]));
  expect(m.host.querySelector(".ui-skeleton")).toBeNull();
  expect(text(m.host.querySelector(".ui-empty"))).toContain("No runs yet");
  expect(m.host.querySelector('.ui-empty a[href="#/new"]')).not.toBeNull();
});

test("the page leads with one line, and Answer on the first needs-you card is its one blue button", async () => {
  vi.spyOn(api, "runs").mockResolvedValue(RUNS);
  m = await mount(<OverviewPage />);
  expect(text(m.host.querySelector("h1"))).toBe("3 runs need you. 1 run is working.");
  const blue = [...m.host.querySelectorAll(".ui-btn-primary")];
  expect(blue.map((b) => text(b))).toEqual(["Answer"]);
  expect(blue[0].closest(".pg-needcard")).toBe(m.host.querySelector(".pg-needcard"));
  // The needs-you, working, recent and totals sections come in that order.
  expect([...m.host.querySelectorAll(".ui-section-title")].map((h) => text(h))).toEqual(["Needs you", "Working", "Recent", "Totals"]);
});

test("nothing waiting: the line says so and names what is working", async () => {
  vi.spyOn(api, "runs").mockResolvedValue(RUNS.map((r) => (r.status === "needs_human" ? { ...r, status: "done" } : r)));
  m = await mount(<OverviewPage />);
  expect(text(m.host.querySelector("h1"))).toBe("Nothing needs you. 1 run is working.");
  expect(m.host.querySelector(".pg-needcard")).toBeNull();
  expect(m.host.querySelector(".ui-btn-primary")).toBeNull();
});
