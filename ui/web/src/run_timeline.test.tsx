// @vitest-environment jsdom
// Timeline tab (part D): real run 830da318 renders (it used to crash on integration_round without
// fix_units), filters live in the query, rows open a drawer, Canvas view mounts, and every
// summary is safe on every recorded event and on empty payloads.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { RunDetail, VsmEvent } from "./api";
import { KNOWN_TYPES } from "./lib/timeline";
import { eventKind, rawEventSummary } from "./run/lib/events";
import { filterRows, unitOptions } from "./run/lib/timelineView";
import { TimelineTab } from "./run/tabs/TimelineTab";
import unfold from "./fixtures/v2/stage4_unfold_830da318.json";
import delegate from "./fixtures/v2/stage2_delegate_2de459f0.json";
import execute from "./fixtures/v2/stage1_execute_534ae1ab.json";
import stage5 from "./fixtures/stage5_restructure_run.json";
import recursive from "./fixtures/stage4_recursive_run.json";
import stage3 from "./fixtures/stage3_unfold_run.json";
import stage3audit from "./fixtures/stage3_unfold_audit_run.json";
import stage2 from "./fixtures/stage2_delegate_run.json";
import stage1 from "./fixtures/stage1_run.json";

const run = unfold as unknown as RunDetail;
const ALL = { unfold, delegate, execute, stage5, recursive, stage3, stage3audit, stage2, stage1 } as unknown as Record<string, RunDetail>;
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("DOMMatrixReadOnly", class { m22 = 1; });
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

function at(query = "") {
  window.history.replaceState(null, "", `#/runs/${run.run_id}/timeline${query}`);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}
async function until(check: () => unknown, ms = 4000) {
  const end = Date.now() + ms;
  while (!check() && Date.now() < end) await act(async () => { await new Promise((r) => setTimeout(r, 25)); });
}
async function render(detail: RunDetail = run) {
  await act(async () => root.render(<TimelineTab id={detail.run_id} detail={detail} events={detail.events} live={false} resume={() => {}} />));
}

describe("summaries are safe", () => {
  test("every event of every fixture summarises without throwing or printing undefined", () => {
    for (const [name, r] of Object.entries(ALL)) {
      for (const e of r.events) {
        let s = "";
        expect(() => (s = rawEventSummary(e)), `${name} #${e.seq} ${e.type}`).not.toThrow();
        expect(s, `${name} #${e.seq} ${e.type}`).not.toContain("undefined");
      }
    }
  });

  test("every known type survives an empty payload", () => {
    const base = run.events[0];
    for (const type of [...KNOWN_TYPES, "integration_round", "spot_check", "parent_fix"]) {
      const e = { ...base, type, data: {} } as VsmEvent;
      expect(() => rawEventSummary(e), type).not.toThrow();
    }
  });

  test("the 830da318 integration rounds list their fix tasks", () => {
    const rounds = run.events.filter((e) => e.type === "integration_round");
    expect(rounds.length).toBeGreaterThan(0);
    expect(rounds.some((e) => !e.data.fix_units)).toBe(true);
    expect(rawEventSummary(rounds[0])).toBe("Round 1 · fix T3");
  });
});

test("830da318 renders grouped by unit without crashing", async () => {
  at("?meaningful=0");
  await render();
  const groups = host.querySelectorAll(".rd-tl-group");
  expect(groups).toHaveLength(4);
  expect([...host.querySelectorAll(".rd-tl-gunit")].map((g) => g.textContent).sort()).toEqual(["c1", "c2", "c3", "root"]);
  expect(host.querySelector(".rd-tl-count")?.textContent).toContain(`of ${filterRows(run.events, { q: "", unit: null, kind: null, meaningful: false }).total} events`);
  expect(host.querySelector("[role=alert]")).toBeNull();
  at("?kind=audit");
  await render();
  expect(host.textContent).toContain("Round 1 · fix T3");
});

test("filters (text, unit, kind, meaningful) come from the query and write back to it", async () => {
  at("?kind=alarms");
  await render();
  const rows = () => [...host.querySelectorAll(".rd-tl-row")];
  expect(rows()).toHaveLength(run.events.filter((e) => eventKind(e) === "alarms").length);
  expect(rows()[0].textContent).toContain("The unit's audit failed twice");

  const c2 = unitOptions(run.events).find((u) => u.id.endsWith(".c2"))!;
  const unit = host.querySelector<HTMLSelectElement>('select[aria-label="Unit"]')!;
  await act(async () => { unit.value = c2.id; unit.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(window.location.hash).toContain("unit=" + encodeURIComponent(c2.id));
  expect(host.textContent).toContain("No events match these filters.");

  const kind = host.querySelector<HTMLSelectElement>('select[aria-label="Kind"]')!;
  await act(async () => { kind.value = "audit"; kind.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(rows().length).toBeGreaterThan(0);
  expect(host.querySelectorAll(".rd-tl-group")).toHaveLength(1);

  await act(async () => (host.querySelector("button.ui-btn-ghost") as HTMLButtonElement).click()); // Clear
  expect(window.location.hash).not.toContain("kind=");
  const count = () => Number(host.querySelector(".rd-tl-count .ui-mono")?.textContent);
  const meaningful = count();
  expect(host.querySelector(".rd-tl-more")?.textContent).toMatch(/Show \d+ more/);
  const box = host.querySelector<HTMLInputElement>(".ui-check input")!;
  await act(async () => box.click());
  expect(window.location.hash).toContain("meaningful=0");
  expect(count()).toBeGreaterThan(meaningful);
});

test("a row opens the detail drawer with the full data and the raw call link", async () => {
  const call = run.events.find((e) => e.type === "call_finished")!;
  at(`?ev=${call.seq}`);
  await render();
  const sheet = document.body.querySelector(".ui-sheet")!;
  expect(sheet).toBeTruthy();
  expect(sheet.querySelector(".rd-ev-raw")?.getAttribute("href")).toBe(`/api/runs/${run.run_id}/raw?call_id=${call.call_id}`);
  expect(sheet.textContent).toContain(`"seq": ${call.seq}`);
  await act(async () => (sheet.querySelector('[aria-label="Next event"]') as HTMLButtonElement).click());
  expect(window.location.hash).not.toContain(`ev=${call.seq}&`);
  await act(async () => (document.body.querySelector(".ui-dialog-close") as HTMLButtonElement).click());
  expect(window.location.hash).not.toContain("ev=");

  at();
  await render();
  const first = host.querySelector<HTMLButtonElement>(".rd-tl-row")!;
  await act(async () => first.click());
  expect(window.location.hash).toMatch(/ev=\d+/);
  expect(document.body.querySelector(".ui-sheet .rd-ev")).toBeTruthy();
});

test("Canvas view mounts from the query (legacy #/canvas lands here) for unfold and delegate runs", async () => {
  at("?view=canvas");
  await render();
  await until(() => host.querySelector(".rd-cv .react-flow"));
  expect(host.querySelector(".rd-cv .react-flow")).toBeTruthy();
  expect(host.querySelectorAll(".rd-cv-unit").length).toBe(4);
  const d = ALL.delegate;
  await render(d);
  await until(() => host.querySelector(".rd-cv-task"));
  expect(host.querySelectorAll(".rd-cv-task").length).toBe(d.unit!.taskgraph!.graph.nodes.length);
});

test("v3: a finished call is one line with a tick; only the newest running line sweeps; live rows rise", async () => {
  at();
  await render();
  const charter = [...host.querySelectorAll(".rd-tl-row")].find((r) => r.textContent!.includes("Wrote down what the unit must do"))!;
  expect(charter).toBeTruthy();
  expect(charter.querySelector(".rd-tl-tick")).toBeTruthy();
  expect(host.querySelector(".mo-sweep")).toBeNull(); // not live
  expect(host.querySelector(".mo-rise")).toBeNull();
  // The inner steps of a call are one click away.
  const expand = charter.parentElement!.querySelector<HTMLButtonElement>(".rd-tl-expand")!;
  await act(async () => expand.click());
  expect(charter.closest(".rd-tl-step")!.querySelectorAll(".rd-tl-inner .rd-tl-row").length).toBeGreaterThan(1);

  // Live, cut before the first call finishes: one running line sweeps; a new row rises in.
  const cut = run.events.findIndex((e) => e.type === "call_finished");
  const head = run.events.slice(0, cut);
  await act(async () => root.unmount());
  root = createRoot(host);
  await act(async () => root.render(<TimelineTab id={run.run_id} detail={run} events={head} live={true} resume={() => {}} />));
  expect(host.querySelectorAll(".mo-sweep")).toHaveLength(1);
  expect(host.querySelector(".mo-sweep")!.textContent).toContain("Writing down what the unit must do");
  expect(host.querySelector(".mo-rise")).toBeNull();
  const more = run.events.slice(0, run.events.findIndex((e, i) => i > cut && e.meaningful && !e.call_id) + 1);
  await act(async () => root.render(<TimelineTab id={run.run_id} detail={run} events={more} live={true} resume={() => {}} />));
  expect(host.querySelectorAll(".mo-rise").length).toBeGreaterThan(0);
  expect(host.querySelectorAll(".mo-tick").length).toBeGreaterThan(0); // the charter call finished live
});
