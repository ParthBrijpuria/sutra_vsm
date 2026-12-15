// @vitest-environment jsdom
// Live bar (part D): shown only while live or waiting; Add requirement and Cancel (with a confirm
// dialog) call the API and toast; v3 moved Answer into the QuestionCard; the checkpoint pause badge follows unit_paused/resumed.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, type RunDetail } from "./api";
import { LiveBar, parseAdd, pausedUnits } from "./run/LiveBar";
import { RunQuestions } from "./run/cards/RunQuestions";
import { joinAnswers } from "./run/cards/QuestionCard";
import { Toaster } from "./ui";
import stage5Fixture from "./fixtures/stage5_restructure_run.json";
import answeredFixture from "./fixtures/stage1_needs_human_answered.json";

const stage5 = stage5Fixture as unknown as RunDetail;
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("requestAnimationFrame", (f: FrameRequestCallback) => setTimeout(() => f(0), 0));
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function render(detail: RunDetail, live: boolean, events = detail.events, resume = () => {}) {
  await act(async () => root.render(<><LiveBar id={detail.run_id} detail={detail} events={events} live={live} resume={resume} /><Toaster /></>));
}
const button = (label: string) => [...document.body.querySelectorAll("button")].find((b) => b.textContent?.trim() === label)!;
function type(el: HTMLTextAreaElement, value: string) {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
}

test("hidden when the run is neither live nor waiting", async () => {
  await render({ ...stage5, unit: { ...stage5.unit!, status: "done" } }, false);
  expect(host.innerHTML).toBe("");
});

test("paused at checkpoint follows unit_paused / unit_resumed", async () => {
  const firstResume = stage5.events.findIndex((e) => e.type === "unit_resumed");
  const midPause = stage5.events.slice(0, firstResume);
  expect(pausedUnits(midPause).map((p) => p.unit.split(".").at(-1))).toEqual(["c1", "c2"]);
  expect(pausedUnits(stage5.events)).toEqual([]);
  await render(stage5, true, midPause);
  expect(host.querySelector(".rd-live-paused")?.textContent).toContain("Paused at checkpoint · c1, c2");
  expect(host.textContent).toContain("Running");
  expect(button("Answer")).toBeUndefined();
  await render(stage5, true);
  expect(host.querySelector(".rd-live-paused")).toBeNull();
});

test("add requirement posts the text and toasts", async () => {
  const require = vi.spyOn(api, "require").mockResolvedValue(undefined);
  await render(stage5, true);
  await act(async () => button("Add requirement").click());
  const field = host.querySelector<HTMLTextAreaElement>('textarea[aria-label="New requirement"]')!;
  act(() => type(field, "Amounts round half up"));
  await act(async () => host.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  expect(require).toHaveBeenCalledWith(stage5.run_id, "Amounts round half up");
  expect(document.body.textContent).toContain("Requirement added");
  expect(host.querySelector("form")).toBeNull();
});

test("stop asks first, then posts with the reason; errors toast", async () => {
  const cancel = vi.spyOn(api, "cancel").mockRejectedValueOnce(new Error("this run isn't running in this server")).mockResolvedValue(undefined);
  await render(stage5, true);
  await act(async () => button("Stop").click());
  const dialog = document.body.querySelector('[role="dialog"]')!;
  expect(dialog.textContent).toContain("Stop this run?");
  expect(cancel).not.toHaveBeenCalled();
  act(() => type(dialog.querySelector("textarea")!, "wrong goal"));
  await act(async () => button("Stop run").click());
  expect(cancel).toHaveBeenCalledWith(stage5.run_id, "wrong goal");
  expect(document.body.textContent).toContain("Couldn’t stop the run");
  expect(document.body.textContent).toContain("isn't running in this server");
  await act(async () => button("Stop run").click());
  expect(cancel).toHaveBeenCalledTimes(2);
  expect(document.body.textContent).toContain("Stopping the run");
  expect(document.body.querySelector('[role="dialog"]')).toBeNull();
});

test("answer when the run needs a human: the bar says so, the question card posts, then follows the run again", async () => {
  const detail = answeredFixture as unknown as RunDetail;
  const waiting = { ...detail, unit: { ...detail.unit!, status: "needs_human", answers: [] } };
  const answer = vi.spyOn(api, "answer").mockResolvedValue(undefined);
  const resume = vi.fn();
  await render(waiting, false, detail.events, resume);
  expect(host.textContent).toContain("Waiting for your answer");
  // v3: answering moved from the bar into the QuestionCard (src/run/cards); the bar keeps no Answer.
  expect(button("Answer")).toBeUndefined();
  expect(button("Add requirement")).toBeUndefined();
  expect(button("Stop")).toBeUndefined();
  await act(async () => root.render(<><RunQuestions id={detail.run_id} unit={waiting.unit} resume={resume} /><Toaster /></>));
  expect(host.textContent).toContain(detail.unit!.questions[0].question.slice(0, 20));
  act(() => type(host.querySelector<HTMLTextAreaElement>("textarea")!, "Number 10"));
  await act(async () => button("Next question").click());
  act(() => type(host.querySelector<HTMLTextAreaElement>("textarea")!, "An error"));
  await act(async () => button("Send answers").click());
  expect(answer).toHaveBeenCalledWith(detail.run_id, joinAnswers(detail.unit!.questions, ["Number 10", "An error"]));
  expect(answer.mock.calls[0][1]).toContain("Number 10");
  expect(resume).toHaveBeenCalledTimes(1);
  expect(document.body.textContent).toContain("Answer sent");
});

test("a decision card opens the bar's requirement form and cancel dialog", async () => {
  await act(async () => root.render(<><LiveBar id={stage5.run_id} detail={stage5} events={stage5.events} live resume={() => {}} request={{ mode: "require", n: 1 }} /><Toaster /></>));
  expect(host.querySelector('textarea[aria-label="New requirement"]')).toBeTruthy();
  await act(async () => root.render(<><LiveBar id={stage5.run_id} detail={stage5} events={stage5.events} live resume={() => {}} request={{ mode: "cancel", n: 2 }} /><Toaster /></>));
  expect(document.body.querySelector('[role="dialog"]')!.textContent).toContain("Stop this run?");
});

test("api.require and api.cancel hit the run endpoints", async () => {
  const fetch = vi.fn(async () => new Response("{}", { status: 202 }));
  vi.stubGlobal("fetch", fetch);
  await api.require("r1", "x");
  await api.cancel("r1", "why");
  expect(fetch.mock.calls.map((c: any[]) => [c[0], c[1].method, c[1].body])).toEqual([
    ["/api/runs/r1/requirements", "POST", '{"text":"x"}'],
    ["/api/runs/r1/cancel", "POST", '{"reason":"why"}'],
  ]);
  vi.stubGlobal("fetch", vi.fn(async () => new Response('{"detail":"this run isn\'t running in this server"}', { status: 409 })));
  await expect(api.cancel("r1")).rejects.toThrow("isn't running in this server");
});

test("a stopped run shows Continue, with optional extra money", async () => {
  const go = vi.spyOn(api, "continueRun").mockResolvedValue(undefined);
  const short = { ...stage5, unit: { ...stage5.unit!, status: "budget_short" } };
  const resume = vi.fn();
  await render(short, false, stage5.events, resume);
  expect(host.textContent).toContain("Stopped · budget short");
  const field = host.querySelector<HTMLInputElement>('input[aria-label="Add money (USD)"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, "2.5");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => button("Continue").click());
  expect(go).toHaveBeenCalledWith(stage5.run_id, 2.5);
  expect(resume).toHaveBeenCalledTimes(1);  // the page follows the run again
  expect(document.body.textContent).toContain("Continuing the run");
  expect(parseAdd("")).toBe(0);
  expect(parseAdd("$3")).toBe(3);
  expect(parseAdd("abc")).toBeNull();
  expect(parseAdd("50")).toBeNull();
  await render({ ...stage5, unit: { ...stage5.unit!, status: "cancelled" } }, false);
  expect(host.textContent).toContain("Stopped · cancelled");
  await render({ ...stage5, unit: { ...stage5.unit!, status: "failed" } }, false);
  expect(host.innerHTML).toBe("");
});
