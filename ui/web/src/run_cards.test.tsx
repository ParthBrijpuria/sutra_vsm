// @vitest-environment jsdom
// UI v3 cards: QuestionCard (one question at a time, suggested answer, next / last, decide the rest,
// keyboard), DecisionCard (suggested option is the blue one, cost lines), the run-bound decision
// situations, and the side panel's structure and plan.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunDetail } from "./api";
import { DecisionCard } from "./run/cards/DecisionCard";
import { DECIDE_FOR_ME, joinAnswers, QuestionCard } from "./run/cards/QuestionCard";
import { RunDecision } from "./run/cards/RunDecision";
import { toCardQuestion } from "./run/cards/RunQuestions";
import { partLabel, runPlan, runSituation, structureRows } from "./run/side/model";
import unfoldFixture from "./fixtures/v2/stage4_unfold_830da318.json";
import delegateFixture from "./fixtures/v2/stage2_delegate_2de459f0.json";
import answeredFixture from "./fixtures/stage1_needs_human_answered.json";

const unfold = unfoldFixture as unknown as RunDetail;
const delegate = delegateFixture as unknown as RunDetail;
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

const button = (label: string) => [...host.querySelectorAll("button, a")].find((b) => b.textContent?.trim() === label) as HTMLElement | undefined;
const field = () => host.querySelector<HTMLTextAreaElement>("textarea")!;
function type(value: string) {
  const el = field();
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
}
const QUESTIONS = [
  { question: "What is the shop called?", context: "From the goal: “a bakery site”", suggested: "Crumb & Co" },
  { question: "Which days is it open?" },
  { question: "Is there an order form?" },
];

test("question card: count label, suggested answer, next and last", async () => {
  const onSubmit = vi.fn();
  await act(async () => root.render(<QuestionCard questions={QUESTIONS} onSubmit={onSubmit} />));
  expect(host.textContent).toContain("Question 1 of 3");
  expect(host.querySelector("h2")!.textContent).toBe("What is the shop called?");
  expect(host.textContent).toContain("From the goal: “a bakery site”");
  expect(field().value).toBe("Crumb & Co");
  expect(button("Next question")!.className).toContain("ui-btn-primary");
  expect(button("Decide the rest for me")!.className).toContain("ui-btn-secondary");
  await act(async () => button("Next question")!.click());
  expect(host.textContent).toContain("Question 2 of 3");
  expect(field().value).toBe("");
  expect(field().placeholder).toBeTruthy();
  expect((button("Next question") as HTMLButtonElement).disabled).toBe(true);
  act(() => type("Tuesday to Sunday"));
  await act(async () => button("Next question")!.click());
  expect(host.textContent).toContain("Question 3 of 3");
  expect(button("Next question")).toBeUndefined();
  act(() => type("Yes, for cakes"));
  await act(async () => button("Back")!.click());
  expect(field().value).toBe("Tuesday to Sunday");
  await act(async () => button("Next question")!.click());
  expect(onSubmit).not.toHaveBeenCalled();
  await act(async () => button("Send answers")!.click());
  expect(onSubmit).toHaveBeenCalledWith(["Crumb & Co", "Tuesday to Sunday", "Yes, for cakes"]);
});

test("question card: decide the rest fills what is left and submits everything", async () => {
  const onSubmit = vi.fn();
  await act(async () => root.render(<QuestionCard questions={QUESTIONS} onSubmit={onSubmit} />));
  await act(async () => button("Next question")!.click());
  act(() => type("Weekends"));
  await act(async () => button("Decide the rest for me")!.click());
  expect(onSubmit).toHaveBeenCalledTimes(1);
  expect(onSubmit).toHaveBeenCalledWith(["Crumb & Co", "Weekends", DECIDE_FOR_ME]);
});

test("question card: keyboard reachable, Mod+Enter moves on, one question says Send answer", async () => {
  const onSubmit = vi.fn();
  await act(async () => root.render(<QuestionCard questions={[{ question: "Which number is the captain?" }]} onSubmit={onSubmit} />));
  expect(host.textContent).toContain("Question 1 of 1");
  const focusables = [...host.querySelectorAll<HTMLElement>("textarea, button")];
  expect(focusables.map((e) => e.tagName)).toEqual(["TEXTAREA", "BUTTON", "BUTTON"]);
  for (const el of focusables) expect(el.tabIndex).toBeGreaterThanOrEqual(0);
  expect(host.querySelector("label")!.textContent).toBe("Your answer");
  act(() => type("Number 10"));
  await act(async () => field().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true, bubbles: true })));
  expect(onSubmit).toHaveBeenCalledWith(["Number 10"]);
  expect(button("Send answer")).toBeTruthy();
});

test("answers join into the one text the answer API takes", () => {
  expect(joinAnswers([{ question: "Q?" }], [" A "])).toBe("A");
  expect(joinAnswers([{ question: "Q1?" }, { question: "Q2?" }], ["A1", "A2"])).toBe("1. Q1?\nA1\n\n2. Q2?\nA2");
});

test("kernel questions become card questions: context and a suggested answer when present", () => {
  const [q] = (answeredFixture as unknown as RunDetail).unit!.questions;
  const c = toCardQuestion(q as any);
  expect(c.question).toBe(q.question);
  expect(c.context).toBe(`From the goal: ${q.source}`);
  expect(c.suggested).toBeUndefined();
  expect(toCardQuestion({ question: "Go on?", source: "worker", from: "worker", suggested_answer: "Yes" } as any))
    .toMatchObject({ suggested: "Yes", context: expect.stringContaining("worker") });
});

test("decision card: suggested option is the one blue button, costs on one line under the options", async () => {
  const pick = vi.fn();
  await act(async () => root.render(
    <DecisionCard title="One check failed twice." body="The bakes list failed its check twice." options={[
      { label: "Finish as it is", cost: "Finish as it is ships with the point noted.", suggested: true, onSelect: pick },
      { label: "Keep going", cost: "Keep going costs more time and money.", onSelect: pick },
    ]} />,
  ));
  expect(host.textContent).toContain("Needs a decision");
  expect(host.querySelector("h2")!.textContent).toBe("One check failed twice.");
  expect(button("Finish as it is")!.className).toContain("ui-btn-primary");
  expect(button("Keep going")!.className).toContain("ui-btn-secondary");
  expect(host.querySelectorAll(".ui-btn-primary")).toHaveLength(1);
  const costs = host.querySelector(".dc-costs")!;
  expect(costs.textContent).toBe("Finish as it is ships with the point noted. Keep going costs more time and money.");
  expect(costs.previousElementSibling!.getAttribute("role")).toBe("group");
  await act(async () => button("Keep going")!.click());
  expect(pick).toHaveBeenCalledTimes(1);
  await act(async () => root.render(<DecisionCard kind="alarm" title="The audit failed twice." options={[]} />));
  expect(host.textContent).toContain("Alarm");
  expect(host.querySelector(".ui-dot")!.className).toContain("ui-tone-err");
});

test("run decisions use only existing actions: alarm while live, re-run when it stopped short", async () => {
  const raised = unfold.events.findIndex((e) => e.type === "alarm_raised");
  const midAlarm = unfold.events.slice(0, raised + 1);
  const running = { ...unfold, unit: { ...unfold.unit!, status: "running" } };
  const s = runSituation(running, midAlarm, true)!;
  expect(s.kind).toBe("alarm");
  expect(s.title).toBe("The unit's audit failed twice.");
  expect(runSituation(running, unfold.events, true)).toBeNull(); // resolved later
  const onRequest = vi.fn();
  await act(async () => root.render(<RunDecision detail={running} events={midAlarm} live onRequest={onRequest} />));
  await act(async () => button("Add requirement")!.click());
  await act(async () => button("Cancel run")!.click());
  expect(onRequest.mock.calls).toEqual([["require"], ["cancel"]]);
  await act(async () => button("Keep as it is")!.click());
  expect(host.textContent).toBe("");

  const broke = { ...unfold, header: { ...unfold.header, task: "demo-11" }, unit: { ...unfold.unit!, status: "over_budget" } };
  await act(async () => root.render(<RunDecision detail={broke} events={unfold.events} live={false} onRequest={onRequest} />));
  expect(host.textContent).toContain("The run ran out of budget.");
  expect(button("Re-run")!.getAttribute("href")).toBe("#/new/demo-11");
  expect(button("Re-run")!.className).toContain("ui-btn-primary");
  expect(runSituation({ ...unfold, unit: { ...unfold.unit!, status: "needs_human" } }, unfold.events, false)).toBeNull();
  expect(runSituation({ ...unfold, unit: { ...unfold.unit!, status: "done" } }, unfold.events, false)).toBeNull();
});

test("side panel model: units with what they do, the root's plan and the header's part label", () => {
  const rows = structureRows(unfold, unfold.events);
  expect(rows).toHaveLength(4);
  expect(rows[0].doing).toBe("divides · 3 units");
  expect(rows.slice(1).map((r) => r.depth)).toEqual([1, 1, 1]);
  const plan = runPlan(unfold, unfold.events);
  expect(plan.kind).toBe("units");
  expect(plan.parts).toHaveLength(3);
  const d = structureRows(delegate, delegate.events);
  expect(d[0].doing).toBe("hands out · 3 tasks");
  expect(d[0].tasks).toHaveLength(3);
  const dp = runPlan(delegate, delegate.events);
  expect(dp.kind).toBe("tasks");
  expect(partLabel({ ...dp, done: 1 })).toBe("part 2 of 3");
  expect(partLabel({ ...dp, done: 3 })).toBe("part 3 of 3");
});
