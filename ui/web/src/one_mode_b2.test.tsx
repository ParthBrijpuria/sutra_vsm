// @vitest-environment jsdom
// One mode, part B2: each unit's own choice in the Decisions tab (new events and old runs), the
// kernel's check with refusals, re-choices, the fallback and mid-work choices; S-tags on every event
// row, decision card and Regulation panel; the run card's VSM glyph; and no "mode" wording.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { RunDetail, RunRow, VsmEvent } from "./api";
import { contractSampleB2 } from "./fixtures/v2/contract-sample-b2";
import unfold from "./fixtures/v2/stage4_unfold_830da318.json";
import delegate from "./fixtures/v2/stage2_delegate_2de459f0.json";
import execute from "./fixtures/v2/stage1_execute_534ae1ab.json";
import stage5 from "./fixtures/stage5_restructure_run.json";
import { rowSystems } from "./lib/choice";
import { stagOf, stagResolver, systemsOf, STAGS } from "./lib/stag";
import { EventDetail } from "./run/EventDetail";
import { visibleRunTabs } from "./run/model";
import { buildDecisions, choiceOutcome } from "./run/rc/decisions";
import { DecisionsTab } from "./run/tabs/DecisionsTab";
import { PANEL_TAG, RegulationTab } from "./run/tabs/RegulationTab";
import { TimelineTab } from "./run/tabs/TimelineTab";
import { RUNS } from "./pageTestUtils";
import { TreeShape } from "./pages/runInfo";
import { STag, statusHint, statusLabel, statusTone, StatusBadge, VsmGlyph } from "./ui";

const sample = contractSampleB2();
const old = unfold as unknown as RunDetail;
const OLD_RUNS = { unfold: old, delegate: delegate as unknown as RunDetail, execute: execute as unknown as RunDetail };

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "#/");
});

async function decisions(run: RunDetail, query = "") {
  window.history.replaceState(null, "", `#/runs/${run.run_id}/decisions${query ? "?" + query : ""}`);
  await act(async () => root.render(<DecisionsTab id={run.run_id} detail={run} events={run.events} live={false} resume={() => {}} />));
  return [...host.querySelectorAll<HTMLElement>('[data-testid="decision-choice"]')];
}
const sentence = (card: Element) => card.querySelector('[data-testid="choice-sentence"]')!.textContent!;
const disc = (card: Element, name: string) =>
  [...card.querySelectorAll<HTMLButtonElement>(".rc-disc-head")].find((b) => b.textContent!.startsWith(name));

/** Visible words: text plus the titles, labels and placeholders a user can read. */
function visibleText(el: Element) {
  return [el.textContent ?? "", ...[...el.querySelectorAll("[title],[aria-label],[placeholder]")]
    .flatMap((e) => [e.getAttribute("title"), e.getAttribute("aria-label"), e.getAttribute("placeholder")])].join(" ");
}

describe("Decisions: each unit's own choice (new events)", () => {
  test("the contract sample folds into one card per choice, with tries and the kernel's check", async () => {
    const cards = buildDecisions(sample.events).filter((c) => c.kind === "choice");
    expect(cards.map((c) => c.kind === "choice" && [c.unit?.split(".").pop(), c.when, c.by, c.attempts.length, choiceOutcome(c).state, choiceOutcome(c).tool]))
      .toEqual([
        ["u-830da318", "start", "u-830da318", 2, "accepted", "divide"],
        ["c3", "start", "u-830da318.c3", 1, "accepted", "work_myself"],
        ["c1", "start", "u-830da318.c1", 1, "accepted", "hand_out"],
        ["c2", "start", "u-830da318.c2", 1, "accepted", "hand_out"],
        ["c2", "mid_work", "T3", 2, "accepted", "work_myself"],
      ]);
    // The old events of the same decision join the card (evidence, plan), they don't add cards.
    const root = cards[0];
    expect(root.kind === "choice" && [!!root.unfold, !!root.chosen]).toEqual([true, true]);
    const c1 = cards[2];
    expect(c1.kind === "choice" && c1.plan?.type).toBe("plan_accepted");
  });

  test("cards say who chose what and why; a refusal shows the hard limit that failed, then the re-choice", async () => {
    const cards = await decisions(sample);
    expect(cards).toHaveLength(5);
    expect(sentence(cards[0])).toBe("root chose to divide into 3 viable units because keeping both importers in one unit removes the shared file the kernel refused. " +
      "The kernel refused the first try and accepted try 2.");
    expect(sentence(cards[1])).toBe("c3 worked itself because a small job: 3 done checks in one package, nothing worth handing out.");
    expect(sentence(cards[2])).toBe("c1 chose to hand out 5 tasks because 26 done checks over 4 activities that can run 2 at a time; a plan pays for itself.");
    expect(cards[0].querySelector(".rc-dcard-head")!.textContent).toContain("Accepted on try 2");

    const tries = [...cards[0].querySelectorAll('[data-testid="choice-attempts"] > li')];
    expect(tries.map((t) => t.getAttribute("data-state"))).toEqual(["err", "ok"]);
    expect(tries[0].textContent).toContain("divide into 4 viable units");
    expect(tries[0].textContent).toContain("Kernel refused: disjoint ownership: parts p3 and p4 both own importers/__init__.py; asked to choose again");
    // The failed hard rule is listed open; the soft rules are marked as advice.
    const failed = [...tries[0].querySelectorAll(".rc-rules li")].find((li) => li.textContent!.includes("disjoint ownership"))!;
    expect(failed.textContent).toContain("hard");
    expect(tries[0].querySelector(".rc-rules")!.textContent).toContain("advice");
    expect(tries[1].textContent).toContain("Kernel accepted");
    // Each try carries S3 (the unit's call) and S5 (the kernel's check).
    expect([...tries[0].querySelectorAll(".ui-stag")].map((t) => t.getAttribute("data-stag"))).toEqual(["S3", "S5"]);
  });

  test("evidence (inputs, candidates, net, breaking point, coupling) is collapsed until asked for", async () => {
    const [rootCard] = await decisions(sample);
    expect(rootCard.querySelector('[data-testid="choice-evidence"]')).toBeNull();
    const head = disc(rootCard, "Evidence")!;
    expect(head.textContent).toContain("net +2.13");
    expect(head.textContent).toContain("breaking point 14");
    expect(head.textContent).toMatch(/coupling/);
    await act(async () => head.click());
    const ev = rootCard.querySelector('[data-testid="choice-evidence"]')!;
    expect(ev.querySelectorAll('[data-testid="candidate"]')).toHaveLength(3);
    expect(ev.textContent).toContain("breaking decisions14");
    expect(ev.textContent).toContain("projected delegate decisions18");
  });

  test("a mid-work choice: the task found its job bigger, chose to divide, was refused and worked itself", async () => {
    const cards = await decisions(sample);
    const mid = cards[4];
    expect(mid.querySelector(".rc-dcard-kind")!.textContent).toBe("Mid-work choice");
    expect(sentence(mid)).toBe("T3 (in c2) found its job bigger than planned and chose to divide into 2 viable units because the receipt grammar alone " +
      "has 13 done checks; the parser and the CLI can be built apart. The kernel refused (min budget per child: $0.30 < $0.40), so it chose again " +
      "to do the work itself, which the kernel accepted.");
  });

  test("the kernel's fallback after every try is refused", () => {
    const ev = (seq: number, type: string, data: Record<string, unknown>): VsmEvent => ({
      seq, run_id: "r", engine: "fake", src: "ours", type, time: "2026-12-15T10:00:00Z", unit_id: "u-r", parent_unit_id: null,
      turn: 0, summary: type, data: { unit_id: "u-r", ...data }, meaningful: true,
    });
    const refuse = (n: number, next: string) => ev(2 * n, "unit_choice_checked", {
      s: "S5", tool: "divide", accepted: false, attempt: n, next, refused: "max depth 3",
      rules: [{ rule: "max depth 3", passed: false, hard: true, detail: "depth 4 > 3" }],
    });
    const choose = (n: number) => ev(2 * n - 1, "unit_choice", { s: "S3", tool: "divide", when: "start", attempt: n, by: "u-r", parts: [{}, {}], reason: "big" });
    const events = [choose(1), refuse(1, "re_choose"), choose(2), refuse(2, "re_choose"), choose(3), refuse(3, "fallback")];
    const cards = buildDecisions(events);
    expect(cards).toHaveLength(1);
    const c = cards[0];
    expect(c.kind === "choice" && choiceOutcome(c)).toEqual({ state: "fallback", tool: "work_myself", attempts: 3 });
    const html = renderToStaticMarkup(<DecisionsTab id="r" detail={{ run_id: "r", header: {}, events, closed: true, has_diff: false, has_tests: false }}
      events={events} live={false} resume={() => {}} />);
    expect(html).toContain("the kernel refused every try and fell back to working itself");
    expect(html).toContain("Kernel fell back");
    expect(html).toContain("Fallback · the unit works itself");
  });

  test("the Decisions count matches the cards shown, for new and old runs", async () => {
    for (const run of [sample, old, OLD_RUNS.delegate, stage5 as unknown as RunDetail]) {
      await decisions(run);
      const shown = host.querySelectorAll(".rc-dcard").length;
      expect(buildDecisions(run.events)).toHaveLength(shown);
      expect(visibleRunTabs(run, run.events).find((t) => t.id === "decisions")?.count ?? 0).toBe(shown);
    }
  });
});

describe("Decisions: old runs derive the same card without 'mode'", () => {
  test("830da318: the root divided, c1 and c2 handed out, c3 worked itself, decided by code", async () => {
    const cards = await decisions(old);
    expect(cards.map(sentence)).toEqual([
      "root chose to divide into 3 viable units because unfold 3 (by area) wins with net +2.13; execute: net -7.00; delegate: net +0.70.",
      "c3 worked itself because small job: size unknown, 3 done checks (< 8), 7 files named.",
      "c1 chose to hand out 5 tasks because 26 done checks across 7 files; plan has width 2.",
      "c2 chose to hand out 3 tasks because 26 done checks across 10 files; plan has width 2.",
    ]);
    expect(cards.every((c) => c.querySelector(".rc-by")!.textContent === "decided by code")).toBe(true);
    expect(cards[0].querySelector('[data-testid="choice-attempts"]')).toBeNull();
  });

  test("2de459f0: a root that handed out 3 tasks", async () => {
    const cards = await decisions(OLD_RUNS.delegate);
    expect(cards.map(sentence)).toEqual(["root chose to hand out 3 tasks because asked for delegate; plan has width 2."]);
  });

  test("no user-visible 'mode' in the Decisions tab, every disclosure open, new and old runs", async () => {
    for (const run of [sample, old, OLD_RUNS.delegate, OLD_RUNS.execute]) {
      await decisions(run);
      for (let i = 0; i < 4; i++) {
        const closed = [...host.querySelectorAll<HTMLButtonElement>('.rc-disc-head[aria-expanded="false"]')];
        if (!closed.length) break;
        await act(async () => closed.forEach((b) => b.click()));
      }
      expect(visibleText(host)).not.toMatch(/\bmodes?\b/i);
    }
  });
});

describe("S-tags: one mapping, on every row, card and panel", () => {
  test("stagOf takes the event's own tag, then its type; agent events take their call's purpose", () => {
    const resolve = stagResolver(sample.events);
    const find = (pred: (e: VsmEvent) => boolean) => sample.events.find(pred)!;
    expect(stagOf(find((e) => e.type === "unit_choice"))).toBe("S3");
    expect(stagOf(find((e) => e.type === "unit_choice_checked"))).toBe("S5");
    expect(stagOf(find((e) => e.type === "alarm_raised"))).toBe("alarm");
    const reviewCall = find((e) => e.type === "call_started" && e.data?.purpose === "review").call_id;
    expect(resolve(find((e) => e.type === "tool_call" && e.call_id === reviewCall && !e.task_id))).toBe("S3*");
    const charterCall = find((e) => e.type === "call_started" && e.data?.purpose === "charter").call_id;
    expect(resolve(find((e) => e.call_id === charterCall && e.type === "thinking"))).toBe("S5");
    expect(resolve(find((e) => e.type === "tool_call" && !!e.task_id))).toBe("S1");
  });

  test("every Timeline row carries its tag; the drawer header too", async () => {
    window.history.replaceState(null, "", `#/runs/${sample.run_id}/timeline?meaningful=0&unit=u-830da318.c2`);
    await act(async () => root.render(<TimelineTab id={sample.run_id} detail={sample} events={sample.events} live={false} resume={() => {}} />));
    const rows = [...host.querySelectorAll(".rd-tl-row")];
    expect(rows.length).toBeGreaterThan(50);
    expect(rows.every((r) => r.querySelectorAll(".ui-stag").length === 1)).toBe(true);
    const tagOf = (label: string) => rows.find((r) => r.querySelector(".rd-tl-act")!.textContent === label)!.querySelector(".ui-stag")!.getAttribute("data-stag");
    expect(tagOf("unit choice")).toBe("S3");
    expect(tagOf("choice checked")).toBe("S5");
    expect(tagOf("plan accepted")).toBe("S2");
    const choice = rows.find((r) => r.querySelector(".rd-tl-act")!.textContent === "choice checked" && r.textContent!.includes("refused"))!;
    expect(choice.className).toContain("is-err");
    const ev = sample.events.find((e) => e.type === "unit_choice_checked")!;
    const html = renderToStaticMarkup(<EventDetail ev={ev} runId={sample.run_id} />);
    expect(html).toMatch(/rd-ev-head"><span class="ui-stag" data-stag="S5"/);
    expect(html).toContain("Policy");
  });

  test("every decision card carries a tag", async () => {
    await decisions(stage5 as unknown as RunDetail);
    const cards = [...host.querySelectorAll(".rc-dcard")];
    expect(cards.length).toBeGreaterThan(3);
    expect(cards.every((c) => c.querySelector(".rc-dcard-title > .ui-stag"))).toBe(true);
    await decisions(sample);
    expect([...host.querySelectorAll(".rc-dcard")].map((c) => c.getAttribute("data-stag"))).toContain("S3");
  });

  test("every Regulation panel carries its system's tag", async () => {
    window.history.replaceState(null, "", `#/runs/${old.run_id}/regulation`);
    await act(async () => root.render(<RegulationTab id={old.run_id} detail={old} events={old.events} live={false} resume={() => {}} />));
    const titles = [...host.querySelectorAll(".ui-section-title")];
    expect(titles).toHaveLength(7);
    expect(titles.map((t) => [t.textContent!.replace(/^(S\d\*?|alarm)/, ""), t.querySelector(".ui-stag")!.getAttribute("data-stag")])).toEqual([
      ["Alarms", "alarm"], ["Health", "S3"], ["Load", "S3"], ["Commitments", "S3"], ["Spot checks and integration", "S3*"],
      ["Functions table", "S5"], ["Org-graph versions", "S3"],
    ]);
    expect(PANEL_TAG.functions).toBe(stagOf({ type: "functions_table", data: {} }));
  });

  test("STag colours come from the --sys-* tokens (v3: text colour only, on the neutral chip)", () => {
    const html = renderToStaticMarkup(<>{STAGS.map((t) => <STag key={t} tag={t} />)}</>);
    expect(html).toContain('style="color:var(--sys-s3x)"');
    expect(html).toContain('style="color:var(--sys-alarm)"');
    expect(html).not.toContain("-bg)"); // the chip is --chip (components.css), never a system tint
  });
});

describe("Run card: tree shape and the mini VSM glyph", () => {
  const row = (id: string) => RUNS.find((r) => r.run_id.startsWith(id))!;
  test("active systems, estimated from the run row (a subset of what the events show)", () => {
    expect(rowSystems(row("830da318"))).toEqual({ active: ["S5", "S3", "S3*", "S1", "S2", "S4"], exact: false });
    expect(rowSystems(row("2de459f0")).active.sort()).toEqual(["S1", "S2", "S3", "S3*", "S5"]);
    expect(rowSystems(row("534ae1ab")).active.sort()).toEqual(["S1", "S3", "S3*", "S5"]);
    expect(rowSystems(RUNS.find((r) => r.mode === "plain")!)).toEqual({ active: ["S1"], exact: false });
    for (const [id, run] of [["830da318", old], ["2de459f0", OLD_RUNS.delegate], ["534ae1ab", OLD_RUNS.execute]] as const) {
      const actual = systemsOf(run.events);
      expect(rowSystems(row(id)).active.every((t) => actual.has(t))).toBe(true);
    }
  });

  test("a `systems` list on the row makes the glyph exact; lit systems use their colour, the rest are grey", () => {
    const r: RunRow = { ...row("830da318"), systems: ["S5", "S3", "S1", "alarm"] };
    expect(rowSystems(r)).toEqual({ active: ["S5", "S3", "S1", "alarm"], exact: true });
    const html = renderToStaticMarkup(<TreeShape row={r} />);
    expect(html).toContain('data-active="S5 S3 S1 alarm"');
    expect(html).toContain('data-exact="1"');
    expect(html).toContain('data-sys="alarm" cx="17" cy="3" r="2" fill="var(--sys-alarm)"');
    expect(html).toContain('data-sys="S4" x="3" y="5" width="9" height="3" rx="1" fill="var(--border-strong)"');
    const glyph = renderToStaticMarkup(<VsmGlyph active={[]} />);
    expect(glyph).toContain('aria-label="Systems active: none"');
  });

  test("the shape shows units, depth and tasks, '–' when unknown", () => {
    const text = (r: RunRow, compact?: boolean) => {
      const el = document.createElement("div");
      el.innerHTML = renderToStaticMarkup(<TreeShape row={r} compact={compact} />);
      return el.textContent;
    };
    expect(text(row("830da318"))).toBe("divides·4 units·depth 1·– tasks");
    expect(text(row("2de459f0"), true)).toBe("1u·d0·3t");
    expect(text({ ...row("2de459f0"), work_mode: null })).toBe("–");
  });
});

describe("budget_short status", () => {
  test("warning tone, plain label, and a tooltip that says it isn't an overspend", () => {
    expect(statusTone("budget_short")).toBe("warn");
    expect(statusLabel("budget_short")).toBe("Budget short");
    expect(statusHint("budget_short")).toBe("Not enough budget left to reserve a task's share; not an overspend.");
    const html = renderToStaticMarkup(<StatusBadge status="budget_short" />);
    expect(html).toContain("ui-tone-warn");
    expect(html).toContain('title="Not enough budget left to reserve a task&#x27;s share; not an overspend."');
  });
});
