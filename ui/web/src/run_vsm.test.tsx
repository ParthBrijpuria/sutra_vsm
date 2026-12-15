// @vitest-environment jsdom
// Run · VSM tab (one mode, part B1), mounted: the default run tab, Beer's diagram for the root,
// select → Zoom in → ?unit= → Esc, a link that opens a level, breadcrumbs, the side sheet,
// the replay controls, a live run following its tail, the "+n more" stack and the skeleton.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, type RunDetail, type VsmEvent } from "./api";
import { RunPage } from "./run/RunPage";
import { VsmTab } from "./run/vsm/VsmTab";
import { VSM_FIXTURES } from "./fixtures/v2/vsm_fixtures";

const unfold = VSM_FIXTURES["unfold 830da318 (2 levels)"];
const contract = VSM_FIXTURES["CONTRACT SAMPLE (830da318 + unit_choice)"];

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  // Reduced motion: zooms finish at once (the animated path is measured in the screenshots).
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("reduce"), media: q, addEventListener() {}, removeEventListener() {} }));
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "#/");
});

async function mountTab(run: RunDetail, opts: { hash?: string; events?: VsmEvent[]; live?: boolean } = {}) {
  window.history.replaceState(null, "", opts.hash ?? `#/runs/${run.run_id}/vsm`);
  const el = document.createElement("div");
  document.body.appendChild(el);
  const root = createRoot(el);
  const draw = (events: VsmEvent[], live = opts.live ?? false) =>
    act(async () => root.render(<VsmTab id={run.run_id} detail={run} events={events} live={live} resume={() => {}} />));
  await draw(opts.events ?? run.events);
  return { el, draw, unmount: () => { act(() => root.unmount()); el.remove(); } };
}

const q = (el: Element, s: string) => el.querySelector(s) as HTMLElement | null;
const crumbs = (el: Element) => Array.from(el.querySelectorAll(".vsm-crumb [aria-current], .vsm-crumb-btn"), (c) => c.textContent);
const text = (el: Element | null) => (el?.textContent ?? "").replace(/\s+/g, " ").trim();
const click = (n: Element | null, init: MouseEventInit = {}) => act(() => { n!.dispatchEvent(new MouseEvent("click", { bubbles: true, ...init })); });
const dbl = (n: Element | null) => act(() => { n!.dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
const key = (k: string) => act(() => { window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })); });
const button = (el: Element, label: string) =>
  Array.from(el.querySelectorAll("button")).find((b) => text(b) === label || b.getAttribute("aria-label") === label) as HTMLButtonElement;

test("a run URL without a tab opens VSM; the old tab names still work", async () => {
  vi.spyOn(api, "run").mockResolvedValue(unfold);
  vi.spyOn(api, "deliverable").mockResolvedValue({ available: false, kind: null, entry: null, url: null, zip_url: "", files: [] });
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => root.render(<RunPage id={unfold.run_id} />));
  expect(text(q(el, '.rp-tabs [aria-current="page"] .ui-tab-label'))).toBe("VSM");
  expect(Array.from(el.querySelectorAll(".rp-tabs .ui-tab-label"), (t) => t.textContent)[0]).toBe("VSM");
  expect(q(el, '[data-testid="vsm-tab"]')).not.toBeNull();
  await act(async () => root.render(<RunPage id={unfold.run_id} tab="unit" />));
  expect(text(q(el, '.rp-tabs [aria-current="page"] .ui-tab-label'))).toBe("Overview");
  act(() => root.unmount());
});

test("the root level: Beer's boxes, 3 child units with miniatures, caption, the choice, the legend", async () => {
  const { el, unmount } = await mountTab(unfold);
  try {
    for (const label of ["S5 identity", "S4 intelligence", "S3 control", "S3* audit", "S2 coordination", "Algedonic channel"]) {
      expect(q(el, `[aria-label="${label}"]`), label).not.toBeNull();
    }
    expect(el.querySelectorAll(".vsm-s1.is-unit")).toHaveLength(3);
    expect(el.querySelectorAll(".vsm-s1.is-unit .vsm-mini")).toHaveLength(3);
    expect(text(q(el, ".vsm-env-out"))).toContain("not monitored yet");
    expect(text(q(el, '[data-testid="vsm-caption"]'))).toMatch(/^This unit chose to divide into 3 viable units because/);
    expect(text(q(el, ".vsm-level-line"))).toContain("Level 1 of 2:");
    expect(text(q(el, ".vsm-choice"))).toMatch(/Divide\s*accepted/);
    expect(Array.from(el.querySelectorAll(".vsm-legend li"), (li) => text(li))).toEqual(
      ["S1 operations", "S2 coordination", "S3 control", "S3* audit", "S4 intelligence", "S5 identity", "alarm", "environment"]);
    expect(el.textContent).not.toMatch(/\bmode\b/i);
    expect(q(el, ".vsm-minimap")).toBeNull(); // depth 1: no minimap
  } finally {
    unmount();
  }
});

test("select, Zoom in, ?unit= in the URL, breadcrumb, Esc; a link opens a level directly", async () => {
  const { el, unmount } = await mountTab(unfold);
  try {
    const zoomIn = () => button(el, "Zoom in");
    expect(zoomIn().disabled).toBe(true);
    await click(q(el, '.vsm-s1[data-key="u-830da318.c2"]'));
    expect(zoomIn().disabled).toBe(false);
    expect(q(el, ".vsm-s1.is-selected")?.getAttribute("data-key")).toBe("u-830da318.c2");
    await click(zoomIn());
    expect(window.location.hash).toContain("unit=u-830da318.c2");
    expect(text(q(el, ".vsm-level-line"))).toContain("Level 2 of 2:");
    expect(crumbs(el)).toEqual(["root", "c2"]);
    expect(el.querySelectorAll(".vsm-s1.is-task")).toHaveLength(3);
    expect(text(q(el, '[data-testid="vsm-caption"]'))).toMatch(/hand out 3 tasks/);
    await key("Escape");
    expect(window.location.hash).not.toContain("unit=");
    expect(el.querySelectorAll(".vsm-s1.is-unit")).toHaveLength(3);
    // the unit we left stays selected; Esc again clears it
    expect(q(el, ".vsm-s1.is-selected")?.getAttribute("data-key")).toBe("u-830da318.c2");
    await key("Escape");
    expect(q(el, ".vsm-s1.is-selected")).toBeNull();
    // double-click enters, the breadcrumb leaves
    await dbl(q(el, '.vsm-s1[data-key="u-830da318.c3"]'));
    expect(el.querySelectorAll(".vsm-s1.is-worker")).toHaveLength(1);
    await click(button(el, "root"));
    expect(el.querySelectorAll(".vsm-s1.is-unit")).toHaveLength(3);
  } finally {
    unmount();
  }
  const deep = await mountTab(contract, { hash: `#/runs/${contract.run_id}/vsm?unit=u-830da318.c2.t3` });
  try {
    expect(crumbs(deep.el)).toEqual(["root", "c2", "c2.t3"]);
    expect(text(q(deep.el, ".vsm-level-line"))).toContain("Level 3 of 3:");
    expect(q(deep.el, ".vsm-minimap .is-current")).not.toBeNull();
    expect(text(q(deep.el, ".vsm-level-line"))).toContain("Contract sample");
    await click(Array.from(deep.el.querySelectorAll(".vsm-mm-node")).find((n) => text(n).startsWith("root"))!);
    expect(crumbs(deep.el)).toEqual(["root"]);
  } finally {
    deep.unmount();
  }
});

test("hover shows a summary; a click opens the events behind a box; an event shows its data", async () => {
  const { el, unmount } = await mountTab(unfold);
  try {
    await act(() => { q(el, '[aria-label="S3* audit"]')!.dispatchEvent(new MouseEvent("mouseover", { bubbles: true, clientX: 50, clientY: 50 })); });
    expect(text(q(el, ".vsm-tip"))).toMatch(/S3\* Audit.*3 spot checks/);
    await click(q(el, '[aria-label="S3* audit"]'));
    const sheet = document.querySelector(".vsm-sheet") as HTMLElement;
    expect(text(sheet.querySelector(".ui-dialog-title"))).toBe("S3* Audit · root");
    const rows = Array.from(sheet.querySelectorAll(".vsm-ev-type"), (t) => t.textContent);
    expect(rows).toContain("spot_check");
    expect(rows.every((t) => ["audit_verdict", "spot_check", "report_mismatch", "review_findings", "check_result", "tests_checked"].includes(t!))).toBe(true);
    await click(sheet.querySelector(".vsm-ev"));
    expect(sheet.querySelector(".rd-ev")).not.toBeNull();
  } finally {
    act(() => { document.querySelector<HTMLButtonElement>(".vsm-sheet .ui-dialog-close")?.click(); });
    unmount();
  }
});

test("replay: Previous steps back, units disappear before they were created, Latest returns", async () => {
  const { el, unmount } = await mountTab(unfold);
  try {
    const step = () => text(q(el, ".vsm-step"));
    const K = Number(/of (\d+)/.exec(step())![1]);
    expect(step()).toBe(`Step ${K} of ${K}`);
    for (let i = 0; i < K - 5; i++) await click(button(el, "Previous"));
    expect(step()).toBe(`Step 5 of ${K}`);
    expect(el.querySelectorAll(".vsm-s1.is-unit")).toHaveLength(0);
    expect(q(el, ".vsm-step-label")).not.toBeNull();
    expect(el.querySelectorAll(".vsm-seg.is-done").length).toBeGreaterThan(0);
    await click(button(el, "Latest"));
    expect(step()).toBe(`Step ${K} of ${K}`);
    expect(el.querySelectorAll(".vsm-s1.is-unit")).toHaveLength(3);
  } finally {
    unmount();
  }
});

test("live: follows the tail as events arrive, unless the user is scrubbing", async () => {
  const events = unfold.events;
  const half = events.findIndex((e) => e.type === "unit_started" && e.unit_id === "u-830da318.c1");
  const { el, draw, unmount } = await mountTab(unfold, { events: events.slice(0, half), live: true });
  try {
    expect(text(q(el, ".vsm-step"))).toContain("following live");
    const before = el.querySelectorAll(".vsm-s1.is-unit").length;
    await draw(events.slice(0, half + 40));
    expect(text(q(el, ".vsm-step"))).toContain("following live");
    expect(el.querySelectorAll(".vsm-s1.is-unit").length).toBeGreaterThanOrEqual(before);
    await click(button(el, "Previous"));
    const held = text(q(el, ".vsm-step"));
    await draw(events);
    expect(text(q(el, ".vsm-step")).split(" of ")[0]).toBe(held.split(" of ")[0]);
  } finally {
    unmount();
  }
});

test("more than 7 parts: a '+n more' stack that expands; no events: a skeleton", async () => {
  const many = { ...unfold };
  const plan = unfold.events.find((e) => e.type === "plan_accepted")!;
  const nodes = Array.from({ length: 10 }, (_, i) => ({ id: `T${i + 1}`, title: `Task ${i + 1}`, owns: [`p${i}/`] }));
  const events = unfold.events.slice(0, unfold.events.indexOf(plan)).filter((e) => !e.unit_id?.includes(".") && !String(e.data?.unit_id ?? "").includes(".") && e.type !== "orggraph_version");
  events.push({ ...plan, unit_id: "u-830da318", data: { taskgraph: { graph: { nodes } } } });
  const { el, unmount } = await mountTab(many, { events });
  try {
    expect(el.querySelectorAll(".vsm-s1.is-task")).toHaveLength(7);
    expect(text(q(el, ".vsm-more"))).toContain("+3 more");
    await click(q(el, ".vsm-more"));
    expect(el.querySelectorAll(".vsm-s1.is-task")).toHaveLength(10);
    expect(q(el, ".vsm-more")).toBeNull();
  } finally {
    unmount();
  }
  const empty = await mountTab(unfold, { events: [] });
  try {
    expect(q(empty.el, ".vsm-skeleton")).not.toBeNull();
    expect(text(empty.el)).toContain("No events yet");
  } finally {
    empty.unmount();
  }
});
