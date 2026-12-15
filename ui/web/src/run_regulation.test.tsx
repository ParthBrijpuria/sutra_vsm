// @vitest-environment jsdom
// Regulation tab (part D): Stage 5 health signals with evidence and thresholds, org-graph versions
// with diffs and the rollback; real run 830da318: alarms, load, commitments, spot checks, rights.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunDetail } from "./api";
import { computeLoad, foldAlarms, healthMatrix, orgVersions } from "./run/lib/regulation";
import { RegulationTab } from "./run/tabs/RegulationTab";
import stage5Fixture from "./fixtures/stage5_restructure_run.json";
import unfoldFixture from "./fixtures/v2/stage4_unfold_830da318.json";
import executeFixture from "./fixtures/v2/stage1_execute_534ae1ab.json";

const stage5 = stage5Fixture as unknown as RunDetail;
const unfold = unfoldFixture as unknown as RunDetail;
const execute = executeFixture as unknown as RunDetail;
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

async function render(run: RunDetail, events = run.events) {
  await act(async () => root.render(<RegulationTab id={run.run_id} detail={run} events={events} live={false} resume={() => {}} />));
}
const section = (title: string) =>
  [...host.querySelectorAll("section.ui-section")].find((s) => {
    const h = s.querySelector(".ui-section-title");
    return h && (h.textContent ?? "").slice((h.querySelector(".ui-stag")?.textContent ?? "").length) === title; // after its S-tag
  })!;
const stat = (label: string) =>
  [...host.querySelectorAll(".ui-stat")].find((s) => s.querySelector(".ui-stat-label")?.textContent === label)!;

test("Stage 5: health signals per unit, with evidence events, threshold and the diagnosis they triggered", async () => {
  const signals = stage5.events.filter((e) => e.type === "health_signal");
  expect(signals.length).toBeGreaterThan(0);
  await render(stage5);
  expect(stat("Health signals").querySelector(".ui-stat-value")?.textContent).toBe(String(signals.length));
  const grid = host.querySelector('table[aria-label="Health signals per unit"]')!;
  expect([...grid.querySelectorAll("thead th")].map((th) => th.textContent)).toEqual(
    ["Unit", "Budget ahead", "Audit failures", "Escalations", "Messaging", "Few decisions", "Report mismatch"]);
  const row = [...grid.querySelectorAll("tbody tr")].find((r) => r.querySelector("th")?.textContent === "c2")!;
  const cell = row.querySelector<HTMLButtonElement>(".rd-hm-cell")!;
  expect(cell.textContent).toBe("2");
  expect(cell.getAttribute("aria-label")).toContain("Report mismatch");

  await act(async () => cell.click());
  const sheet = document.body.querySelector(".ui-sheet")!;
  expect(sheet.querySelector(".ui-dialog-title")?.textContent).toBe("Report mismatch · c2");
  const samples = sheet.querySelectorAll(".rd-reg-sample");
  expect(samples).toHaveLength(2);
  const first = signals[0];
  expect(samples[0].textContent).toContain(`${first.data.value} ≥ ${first.data.threshold} threshold`);
  for (const seq of first.data.evidence as number[]) expect(samples[0].textContent).toContain("#" + seq);
  const diagnoses = stage5.events.filter((e) => e.type === "diagnosis");
  expect(samples[0].textContent).toContain(`#${diagnoses[0].seq}`);
  expect(samples[0].textContent).toContain("Try a local fix first.");
  expect(samples[1].textContent).toContain(`#${diagnoses[1].seq}`);

  // an evidence event opens the event detail
  await act(async () => (samples[0].querySelector<HTMLButtonElement>(".rd-reg-evrow"))!.click());
  expect(document.body.textContent).toContain(`"seq": ${(first.data.evidence as number[])[0]}`);
});

test("Stage 5: org-graph versions show the diff and mark only the reverted version", async () => {
  await render(stage5);
  const v = orgVersions(stage5.events);
  expect(v.rollbacks).toBe(1);
  expect(stat("Org versions").textContent).toContain(`v${v.latest}`);
  expect(stat("Org versions").textContent).toContain("1 rollback");
  const items = section("Org-graph versions").querySelectorAll(".rd-ver-item");
  expect(items).toHaveLength(2); // structural only by default
  expect(items[0].textContent).toContain("adjust rights");
  expect(items[0].textContent).toContain("Rolled back");
  expect(items[1].textContent).toContain("rollback");
  expect(items[1].textContent).not.toContain("Rolled back");
  expect(items[0].querySelector("ins")?.textContent).toBe('{"interface_changes":"never"}');
  await act(async () => (section("Org-graph versions").querySelector(".rd-ver-toggle") as HTMLButtonElement).click());
  expect(section("Org-graph versions").querySelectorAll(".rd-ver-item")).toHaveLength(v.versions.length);
});

test("Stage 5: alarms and the functions table across versions", async () => {
  await render(stage5);
  const alarms = foldAlarms(stage5.events);
  expect(section("Alarms").querySelectorAll("tbody tr")).toHaveLength(alarms.length);
  const tables = stage5.events.filter((e) => e.type === "functions_table");
  // v3: the long table sits behind a disclosure under a one-line lead
  expect(section("Functions table").textContent).toContain("units have rights in the latest table");
  await act(async () => section("Functions table").querySelector<HTMLButtonElement>(".rc-disc-head")!.click());
  const picker = host.querySelector<HTMLSelectElement>('[aria-label="Functions table version"]')!;
  const rows = () => section("Functions table").querySelectorAll("tbody tr").length;
  expect(rows()).toBe(tables.at(-1)!.data.rows.length);
  await act(async () => { picker.value = String(tables[0].data.version); picker.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(rows()).toBe(tables[0].data.rows.length);
  expect(section("Functions table").textContent).toContain("decide");
  expect(section("Functions table").textContent).toContain("never");
});

test("830da318: KPIs, the resolved alarm, load per unit, commitments and spot checks", async () => {
  await render(unfold);
  expect(stat("Management : work").querySelector(".ui-stat-value")?.textContent).toBe(
    unfold.unit!.report!.structure!.load!.management_to_work!.toFixed(2));
  expect(stat("Alarms").querySelector(".ui-stat-value")?.textContent).toBe("0");
  const alarm = section("Alarms").querySelector("tbody tr")!;
  expect(alarm.textContent).toContain("The unit's audit failed twice");
  expect(alarm.textContent).toContain("Resolved");
  expect(alarm.textContent).toContain("level 0");
  expect(section("Load").querySelectorAll(".rd-load-row")).toHaveLength(4);
  expect(section("Load").querySelectorAll('svg[aria-label$="decisions over time"]')).toHaveLength(2);
  expect(section("Load").querySelectorAll('svg[aria-label$="input tokens by event"]')).toHaveLength(1);
  const figures = section("Commitments").querySelectorAll(".rd-mult");
  expect(figures).toHaveLength(3);
  expect(figures[0].querySelectorAll("polyline")).toHaveLength(2);
  expect(section("Spot checks and integration").querySelectorAll("tbody tr")).toHaveLength(3);
  expect(section("Spot checks and integration").textContent).toContain("Integration round 1");
  expect(section("Spot checks and integration").textContent).toContain("task T3");
  expect(section("Health").querySelectorAll(".rd-hm-cell")).toHaveLength(0);
});

test("load folded from events matches the kernel's report", () => {
  const folded = computeLoad(unfold.events, unfold.unit!.unit_id);
  const reported = unfold.unit!.report!.structure!.load!;
  expect(folded.ratio).toBe(reported.management_to_work);
  for (const [id, u] of Object.entries(reported.units)) {
    expect(folded.units[id].management_tokens).toBe(u.management_tokens);
    expect(folded.units[id].work_tokens).toBe(u.work_tokens);
  }
  expect(healthMatrix(unfold.events).rows.map((r) => r.unit)).toHaveLength(4);
});

test("an execute run shows one-line empty states, never a crash", async () => {
  await render(execute);
  for (const t of ["No alarms raised.", "No commitments", "No spot checks", "No functions table", "No org graph"])
    expect(host.textContent).toContain(t);
});
