// @vitest-environment jsdom
// Tasks (#/tasks): card grid from the real tasks list; ?task=<id> opens the sheet with the
// rendered prompt, notes, follow-up, limits, latest runs and "Run this task".
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api } from "./api";
import { TasksPage } from "./pages/TasksPage";
import { mount, navigate, TASKS, text, type Mounted } from "./pageTestUtils";

let m: Mounted | null = null;
const onRun = vi.fn();

beforeEach(() => {
  onRun.mockReset();
  vi.spyOn(api, "tasks").mockResolvedValue(TASKS);
});

afterEach(() => {
  m?.unmount();
  m = null;
  window.history.replaceState(null, "", "#/");
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const sheet = () => document.querySelector<HTMLElement>(".pg-tasksheet");

test("a card per task: id, size, language, acceptance badge, latest runs as dots, prompt excerpt", async () => {
  await navigate("#/tasks");
  m = await mount(<TasksPage onRun={onRun} />);
  const cards = [...m.host.querySelectorAll<HTMLAnchorElement>("a.pg-taskcard")];
  expect(cards).toHaveLength(11);
  const c1 = cards[0];
  expect(c1.getAttribute("href")).toBe("#/tasks?task=demo-01");
  expect(text(c1.querySelector(".pg-taskcard-id"))).toBe("demo-01");
  expect([...c1.querySelectorAll(".ui-badge")].map((b) => text(b))).toEqual([TASKS[0].size, TASKS[0].language, "Hidden tests"]);
  expect(c1.querySelectorAll(".pg-dots .ui-dot")).toHaveLength(5);
  expect(text(c1.querySelector(".pg-taskcard-excerpt"))).toMatch(/^Hi! We need a way to split a bill equally/);
  expect(text(c1.querySelector(".pg-taskcard-excerpt"))).not.toContain("`");
  // no acceptance tests yet, a follow-up, no runs
  const d6 = cards.find((c) => c.textContent?.includes("demo-06"))!;
  expect(text(d6)).toContain("Tests TODO");
  expect(text(d6)).toContain("Follow-up");
  expect(text(cards.find((c) => c.textContent?.includes("demo-07")))).toContain("No runs yet");
});

test("?task= opens the sheet with prompt, notes, limits and latest runs; Run this task starts it", async () => {
  await navigate("#/tasks?task=demo-01");
  m = await mount(<TasksPage onRun={onRun} />);
  const s = sheet()!;
  expect(s).not.toBeNull();
  expect(text(s.querySelector(".ui-dialog-title"))).toBe("demo-01");
  // The prompt is rendered markdown: inline code becomes <code>.
  expect(s.querySelector(".pg-prose code")?.textContent).toBe("split_equally(total, people)");
  expect(text(s)).toContain("Limits");
  expect(text(s)).toContain("max budget usd");
  const latest = [...s.querySelectorAll<HTMLAnchorElement>(".pg-latest-row")];
  expect(latest).toHaveLength(5);
  expect(latest[0].getAttribute("href")).toBe(`#/runs/${TASKS[0].latest_runs[0].run_id}`);
  expect(text(latest[0])).toContain("17/17");

  // v3: "Run this task" is the sheet's one blue button.
  expect([...s.querySelectorAll(".ui-btn-primary")].map((b) => text(b))).toEqual(["Run this task"]);
  const run = [...s.querySelectorAll("button")].find((b) => b.textContent === "Run this task")!;
  await act(async () => run.click());
  expect(onRun).toHaveBeenCalledWith("demo-01");
});

test("the follow-up shows in the sheet, and closing clears the query", async () => {
  await navigate("#/tasks?task=demo-06");
  m = await mount(<TasksPage onRun={onRun} />);
  expect(text(sheet())).toContain("Follow-up");
  const close = [...sheet()!.querySelectorAll("button")].find((b) => b.textContent === "Close")!;
  await act(async () => close.click());
  expect(window.location.hash).toBe("#/tasks");
  expect(sheet()).toBeNull();
});

test("an unknown task id keeps the sheet closed", async () => {
  await navigate("#/tasks?task=nope");
  m = await mount(<TasksPage onRun={onRun} />);
  expect(sheet()).toBeNull();
  expect(m.host.querySelectorAll("a.pg-taskcard")).toHaveLength(11);
});
