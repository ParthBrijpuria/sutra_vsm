// @vitest-environment jsdom
// Run · Decisions (part C): unfold candidates (830da318), restructure chains with a rollback and
// a local fix (Stage 5), S4 → S5, S2 interface proposals, child decisions, renegotiations, human Q&A.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunDetail } from "./api";
import { DecisionsTab } from "./run/tabs/DecisionsTab";
import { buildDecisions } from "./run/rc/decisions";
import unfold from "./fixtures/v2/stage4_unfold_830da318.json";
import restructure from "./fixtures/stage5_restructure_run.json";
import delegateOld from "./fixtures/stage2_delegate_run.json";
import unfoldAudit from "./fixtures/stage3_unfold_audit_run.json";
import unfoldRun from "./fixtures/stage3_unfold_run.json";
import answered from "./fixtures/stage1_needs_human_answered.json";

beforeEach(() => vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true));
afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

async function render(run: RunDetail, query = "") {
  window.location.hash = `#/runs/${run.run_id}/decisions${query ? "?" + query : ""}`;
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => root.render(<DecisionsTab id={run.run_id} detail={run} events={run.events} live={false} resume={() => {}} />));
  return { el, unmount: () => act(() => root.unmount()) };
}

const chip = (el: HTMLElement, name: string) =>
  Array.from(el.querySelectorAll<HTMLButtonElement>(".rc-chip")).find((b) => b.textContent!.startsWith(name))!;

test("unfold run: a choice card per unit, the root's candidates (evidence) with terms, nets and rules", async () => {
  const run = unfold as unknown as RunDetail;
  const { el, unmount } = await render(run);
  try {
    const choices = el.querySelectorAll('[data-testid="decision-choice"]');
    expect(choices).toHaveLength(4);
    const rootCard = choices[0];
    expect(rootCard.textContent).toContain("root chose to divide into 3 viable units");
    expect(rootCard.textContent).toContain("unfold 3 (by area) wins with net +2.13");
    // The evidence is collapsed until asked for.
    expect(rootCard.querySelector('[data-testid="candidate"]')).toBeNull();
    const evidence = Array.from(rootCard.querySelectorAll<HTMLButtonElement>(".rc-disc-head")).find((b) => b.textContent!.startsWith("Evidence"))!;
    expect(evidence.textContent).toContain("net +2.13");
    expect(evidence.textContent).toContain("decisions 18 vs breaking point 14");
    await act(async () => evidence.click());
    const cands = Array.from(rootCard.querySelectorAll('[data-testid="candidate"]'));
    expect(cands.map((c) => c.querySelector("b")!.textContent)).toEqual(["work itself", "hand out", "divide 3 (by area)"]);
    expect(cands[2].className).toContain("is-chosen");
    expect(cands[2].textContent).toContain("net +2.13");
    expect(cands[0].textContent).toContain("overload −7.00");
    // Rules expand to pass/fail rows with hard flags.
    const rules = Array.from(cands[2].querySelectorAll<HTMLButtonElement>(".rc-disc-head")).find((b) => b.textContent!.includes("Rules"))!;
    await act(async () => rules.click());
    expect(cands[2].querySelectorAll(".rc-rules li").length).toBeGreaterThan(5);
    expect(cands[2].querySelector(".rc-rules")!.textContent).toContain("hard");
    // S5 accepted each child charter.
    expect(el.textContent).toContain("Ruling · charter");
    expect(chip(el, "Child units").textContent).toMatch(/Child units\d+/);
  } finally {
    unmount();
  }
});

test("filter chips narrow the list via ?kind=", async () => {
  const run = unfold as unknown as RunDetail;
  const { el, unmount } = await render(run, "kind=s45");
  try {
    expect(el.querySelectorAll('[data-testid="decision-choice"]')).toHaveLength(0);
    expect(el.querySelectorAll(".rc-dcard").length).toBe(3);
    expect(chip(el, "S4/S5").getAttribute("aria-pressed")).toBe("true");
    expect(chip(el, "Restructure").disabled).toBe(true);
    await act(async () => chip(el, "All").click());
    expect(window.location.hash).not.toContain("kind=");
  } finally {
    unmount();
  }
});

test("Stage 5: the restructure chain from signal to rollback, keyed by plan id, with both version diffs", async () => {
  const run = restructure as unknown as RunDetail;
  const { el, unmount } = await render(run, "kind=restructure");
  try {
    const chains = Array.from(el.querySelectorAll('[data-testid="restructure-chain"]'));
    expect(chains).toHaveLength(2);
    const [local, rolled] = chains;
    expect(local.textContent).toContain("local fix");
    expect(local.querySelector(".ui-badge")!.textContent).toBe("Local fix");
    expect(rolled.textContent).toContain("adjust rights");
    expect(rolled.textContent).toContain("Rolled back");
    expect(rolled.textContent).toContain("a4972eb2");
    const steps = Array.from(rolled.querySelectorAll(".rc-chain li b"), (b) => b.textContent);
    expect(steps).toEqual(["Signal", "Diagnosis", "Proposed", "Checked", "Checked", "Applied", "Rolled back"]);
    expect(rolled.querySelector(".rc-chain")!.textContent).toContain("interface_changes");
    expect(rolled.querySelector(".rc-chain")!.textContent).toContain("anti_oscillation");
    expect(rolled.querySelector(".rc-chain")!.textContent).toContain("score 0 → 1");
    const diffs = Array.from(rolled.querySelectorAll('[data-testid="version-diff"]'));
    expect(diffs.map((d) => d.querySelector("b")!.textContent)).toEqual(["Org graph v1 → v7", "Org graph v7 → v11"]);
    expect(diffs[0].querySelector("ins")!.textContent).toBe('{"interface_changes":"never"}');
    expect(diffs[1].querySelector("del")!.textContent).toBe('{"interface_changes":"never"}');
  } finally {
    unmount();
  }
});

test("Stage 5: the S4 proposal is paired with its S5 ruling and trigger", () => {
  const cards = buildDecisions((restructure as unknown as RunDetail).events);
  const s4 = cards.find((c) => c.kind === "s4")!;
  expect(s4.kind === "s4" && s4.ruling?.data.decision).toBe("accept");
  expect(s4.kind === "s4" && s4.trigger?.data.trigger).toBe("audit_failures");
  expect(cards.filter((c) => c.kind === "restructure").map((c) => c.kind === "restructure" && c.chain.outcome)).toEqual(["Local fix", "Rolled back"]);
});

test("S2 interface proposals, child decisions, renegotiations and human answers", async () => {
  const s2 = await render(delegateOld as unknown as RunDetail, "kind=s2");
  try {
    const card = s2.el.querySelector(".rc-dcard")!;
    expect(card.textContent).toContain("to_money");
    expect(card.textContent).toContain("Accepted");
    expect(card.textContent).toContain("report needs whole rupees too");
    expect(card.textContent).toContain("requeued T1, T3");
  } finally {
    s2.unmount();
  }
  const child = buildDecisions((unfoldAudit as unknown as RunDetail).events).filter((c) => c.kind === "child");
  expect(child.map((c) => c.kind === "child" && c.event.data.action)).toEqual(["retry", "absorb"]);
  const reneg = buildDecisions((unfoldRun as unknown as RunDetail).events).filter((c) => c.kind === "renegotiation");
  expect(reneg).toHaveLength(2);
  const human = await render(answered as unknown as RunDetail, "kind=human");
  try {
    const card = human.el.querySelector(".rc-dcard")!;
    expect(card.textContent).toContain("2 questions");
    expect(card.textContent).toContain("Answered");
    expect(card.textContent).toContain("The captain is always listed first");
  } finally {
    human.unmount();
  }
});
