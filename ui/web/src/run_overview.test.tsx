// @vitest-environment jsdom
// Run · Overview (part C) on the real recorded runs: unfold 830da318, delegate 2de459f0,
// execute 534ae1ab, and the Stage 1 needs-human fixture for the questions form.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { api, type Deliverable, type RunDetail } from "./api";
import { OverviewTab } from "./run/tabs/OverviewTab";
import { whatHappened } from "./run/rc/summary";
import { RunSidePanel } from "./run/side/RunSidePanel";
import { renderToStaticMarkup } from "react-dom/server";
import unfold from "./fixtures/v2/stage4_unfold_830da318.json";
import unfoldTests from "./fixtures/v2/stage4_unfold_830da318_tests.json";
import unfoldFiles from "./fixtures/v2/stage4_unfold_830da318_deliverable.json";
import delegate from "./fixtures/v2/stage2_delegate_2de459f0.json";
import execute from "./fixtures/v2/stage1_execute_534ae1ab.json";
import executeTests from "./fixtures/v2/stage1_execute_534ae1ab_tests.json";
import executeFiles from "./fixtures/v2/stage1_execute_534ae1ab_deliverable.json";
import answered from "./fixtures/stage1_needs_human_answered.json";
import restructure from "./fixtures/stage5_restructure_run.json";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function render(run: RunDetail, files: unknown, tests: unknown) {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const deliverable = vi.spyOn(api, "deliverable").mockResolvedValue(files as Deliverable);
  const fetchMock = vi.fn(async () => ({ ok: true, json: async () => tests }));
  vi.stubGlobal("fetch", fetchMock);
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => root.render(<OverviewTab id={run.run_id} detail={run} events={run.events} live={false} resume={() => {}} />));
  return { el, unmount: () => act(() => root.unmount()), deliverable, fetchMock };
}

function renderSide(run: RunDetail) {
  const el = document.createElement("div");
  el.innerHTML = renderToStaticMarkup(<RunSidePanel id={run.run_id} detail={run} events={run.events} live={false} />);
  return el;
}

test("unfold run: what happened, hidden tests, failed audit, report, charter and mini org", async () => {
  const run = unfold as unknown as RunDetail;
  const { el, unmount, deliverable, fetchMock } = await render(run, unfoldFiles, unfoldTests);
  try {
    const what = el.querySelector(".rc-what")!.textContent!;
    expect(what).toContain("The root divided into 3 viable units");
    expect(what).toContain("The best-scored split was “divide 3 (by area)” with net +2.13");
    expect(what).toContain("c1 and c2 handed out tasks to parallel workers; c3 worked itself");
    expect(what).toContain("The integration audit asked for fixes in");
    expect(what).toContain("1 alarm raised");
    expect(what).toContain("The audit failed after 2 rework rounds");
    expect(what).toContain("Outcome: Failed: the integration audit still fails after 2 fix round(s).");
    expect(fetchMock).toHaveBeenCalledWith(`/api/runs/${run.run_id}/tests`);
    expect(el.querySelector('[aria-label="Hidden tests"]')!.textContent).toContain("24/24");
    expect(deliverable).toHaveBeenCalledTimes(1);
    expect(el.querySelector('[aria-label="Deliverable summary"]')!.textContent).toMatch(/\d+ files/);
    const report = el.querySelector('[aria-label="Final report"]')!.textContent!;
    expect(report).toContain("389/397 passed");
    expect(report).toContain("2 rework rounds");
    const charter = el.querySelector('[aria-label="Charter"]')!.textContent!;
    expect(charter).toContain("Done checks60");
    expect(charter).toContain("Invented scope removed · 1");
    // v3: the mini org tree moved from this tab to the run side panel (Structure), beside it.
    const side = renderSide(run);
    expect(side.querySelectorAll('[aria-label="Units"] > li')).toHaveLength(4);
    expect(side.querySelector('a[href$="/organisation"]')).toBeTruthy();
    expect(side.querySelector('a[href$="/vsm"]')).toBeTruthy();
  } finally {
    unmount();
  }
});

test("execute run: one worker, 17/17 hidden tests, passed audit", async () => {
  const run = execute as unknown as RunDetail;
  const { el, unmount } = await render(run, executeFiles, executeTests);
  try {
    const what = el.querySelector(".rc-what")!.textContent!;
    expect(what).toContain("The root worked itself: one worker did the work directly.");
    expect(what).toContain("The audit passed");
    expect(what).toContain("Outcome: Finished");
    expect(el.querySelector('[aria-label="Hidden tests"]')!.textContent).toContain("17/17");
    expect(el.querySelector('[aria-label="Final report"]')!.textContent).toContain("split_equally");
    expect(renderSide(run).querySelectorAll('[aria-label="Units"] > li')).toHaveLength(1);
  } finally {
    unmount();
  }
});

test("delegate run without hidden tests says the audit is the only check", async () => {
  const run = delegate as unknown as RunDetail;
  const { el, unmount, fetchMock } = await render(run, { available: false, kind: null, entry: null, url: null, zip_url: "", files: [] }, null);
  try {
    expect(fetchMock).not.toHaveBeenCalled();
    expect(el.querySelector(".rc-what")!.textContent).toContain("The root handed out 3 tasks: a planner split the work (width 2), run by 2 parallel workers.");
    expect(el.querySelector('[aria-label="Hidden tests"]')!.textContent).toContain("No hidden tests");
    expect(el.textContent).toContain("The deliverable appears here when the unit finishes.");
  } finally {
    unmount();
  }
});

test("a waiting unit shows the answer form; an answered one shows the Q&A", async () => {
  const run = answered as unknown as RunDetail;
  const waiting = { ...run, unit: { ...run.unit!, status: "needs_human", answers: [] } };
  const a = await render(waiting, { available: false, kind: null, entry: null, url: null, zip_url: "", files: [] }, null);
  try {
    expect(a.el.querySelector("form textarea")).toBeTruthy();
    // v3: the QuestionCard (one question at a time) replaced the "Your answer is needed" form.
    expect(a.el.textContent).toContain("Question 1 of 2");
    expect(a.el.textContent).toContain("shirt number");
  } finally {
    a.unmount();
  }
  const b = await render(run, { available: false, kind: null, entry: null, url: null, zip_url: "", files: [] }, null);
  try {
    expect(b.el.textContent).toContain("Answered questions");
    expect(b.el.querySelector("textarea")).toBeNull();
    expect(b.el.querySelector(".rc-mark")).toBeTruthy();
    expect(b.el.querySelector(".rc-what")!.textContent).toContain("It stopped to ask you 2 questions and resumed with your answer.");
  } finally {
    b.unmount();
  }
});

test("restructure summary names the rollback", () => {
  const run = restructure as unknown as RunDetail;
  const lines = whatHappened(run, run.events);
  const r = lines.find((l) => l.key === "restructure")!;
  expect(r.text).toContain("2 restructuring decisions");
  expect(r.text).toContain("adjust rights on c2: rolled back");
  expect(r.tone).toBe("warn");
  expect(lines.at(-1)!.text).toBe("Still running.");
});
