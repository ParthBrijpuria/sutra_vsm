// @vitest-environment jsdom
// Raw tab (part D): every call of every unit, a row opens its raw engine log, the run header,
// guard blocks and the paged event JSON. Real run 830da318.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunDetail } from "./api";
import { callRows } from "./run/lib/calls";
import { RawTab } from "./run/tabs/RawTab";
import runFixture from "./fixtures/v2/stage4_unfold_830da318.json";
import executeFixture from "./fixtures/v2/stage1_execute_534ae1ab.json";

const run = runFixture as unknown as RunDetail;
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
let fetched: string[];

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  fetched = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    fetched.push(url);
    return new Response('{"type":"system","subtype":"init"}\n{"type":"result","is_error":false}\n', { status: 200 });
  }));
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

async function render(detail: RunDetail = run) {
  await act(async () => root.render(<RawTab id={detail.run_id} detail={detail} events={detail.events} live={false} resume={() => {}} />));
}
const section = (title: string) =>
  [...host.querySelectorAll("section.ui-section")].find((s) => s.querySelector(".ui-section-title")?.textContent === title)!;

test("calls come from every unit, with purpose, VSM role, model, turns, cost, time and status", async () => {
  const rows = callRows(run, run.events);
  expect(rows).toHaveLength(run.events.filter((e) => e.type === "call_started").length);
  expect(new Set(rows.map((r) => r.unit_id)).size).toBe(4);
  expect(rows[0]).toMatchObject({ purpose: "charter", vsm: "S5", vsmInferred: false, status: "ok", turns: 2 });
  expect(rows.find((r) => r.purpose === "registry")).toMatchObject({ vsm: "S2", vsmInferred: true });
  await render();
  const table = section("Calls").querySelector("table")!;
  expect([...table.querySelectorAll("thead th")].map((th) => th.textContent)).toEqual(
    ["#", "Unit", "Purpose", "VSM", "Engine · model", "Turns", "Cost", "Time", "Status"]);
  expect(table.querySelectorAll("tbody tr")).toHaveLength(rows.length);
  expect(table.querySelector("tbody tr")?.textContent).toContain("claude-haiku-5-5");
});

test("a call row opens its raw engine log", async () => {
  await render();
  const first = section("Calls").querySelector<HTMLTableRowElement>("tbody tr")!;
  await act(async () => first.click());
  await act(async () => { await new Promise((r) => setTimeout(r, 10)); });
  const call = callRows(run, run.events)[0];
  const url = `/api/runs/${run.run_id}/raw?call_id=${call.call_id}`;
  expect(fetched).toContain(url);
  const sheet = document.body.querySelector(".ui-sheet")!;
  expect(sheet.querySelector(`a[href="${url}"]`)?.textContent).toContain("Open raw log");
  expect(sheet.textContent).toContain('"subtype":"init"');
  expect(sheet.textContent).toContain("2 lines");
});

test("the run header, guard blocks and paged event JSON", async () => {
  await render();
  const header = section("Run header");
  expect(header.textContent).toContain("2.1.346");
  expect(header.textContent).toContain("dontAsk");
  expect(header.textContent).toMatch(/\d+ denied rules/);
  const denied = run.events.filter((e) => e.type === "permission_denied");
  expect(section("Guard blocks").querySelectorAll("tbody tr")).toHaveLength(denied.length);
  const events = section("Events");
  expect(events.textContent).toContain(`1–50 of ${run.events.length}`);
  expect(events.querySelectorAll(".rd-raw-ev")).toHaveLength(50);
  await act(async () => (events.querySelector('[aria-label="Next page"]') as HTMLButtonElement).click());
  expect(events.textContent).toContain(`51–100 of ${run.events.length}`);
  const type = events.querySelector<HTMLSelectElement>('select[aria-label="Event type"]')!;
  await act(async () => { type.value = "alarm_raised"; type.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(events.querySelectorAll(".rd-raw-ev")).toHaveLength(1);
  await act(async () => (events.querySelector(".rd-raw-open") as HTMLButtonElement).click());
  expect(document.body.querySelector(".ui-sheet")?.textContent).toContain('"type": "alarm_raised"');
});

test("a run with nothing blocked says so", async () => {
  await render(executeFixture as unknown as RunDetail);
  expect(section("Guard blocks").textContent).toContain("Nothing was blocked.");
  expect(section("Calls").querySelectorAll("tbody tr")).toHaveLength(3);
});
