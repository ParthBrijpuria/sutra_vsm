// @vitest-environment jsdom
// The v3 sidebar: runs grouped by state with counts, the open run highlighted, page icons with names.
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunRow } from "../../api";
import { mount, NOW, RUNS, text, type Mounted } from "../../pageTestUtils";
import { statusTone } from "../format";
import { groupRuns, runGroup, RunSidebar } from "./RunSidebar";

const NAV = [
  { id: "overview", label: "Overview", href: "#/" },
  { id: "runs", label: "Runs", href: "#/runs" },
  { id: "tasks", label: "Tasks", href: "#/tasks" },
  { id: "architecture", label: "Architecture", href: "#/architecture" },
];

let m: Mounted | null = null;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});

afterEach(() => {
  m?.unmount();
  m = null;
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const group = (id: string) => m!.host.querySelector(`.sh-side-group[data-group="${id}"]`);
const count = (id: string) => text(group(id)?.querySelector(".sh-side-count"));

test("statuses land in the right group", () => {
  expect(runGroup("needs_human")).toBe("needs");
  expect(runGroup(null)).toBe("working");
  expect(runGroup("running")).toBe("working");
  expect(runGroup("done")).toBe("done");
  expect(runGroup("passed")).toBe("done");
  expect(runGroup("failed")).toBe("failed");
  expect(runGroup("over_budget")).toBe("failed");
  expect(runGroup("cancelled")).toBe("failed");
});

test("runs are grouped by state with counts; long groups stay short", async () => {
  const g = groupRuns(RUNS);
  const done = RUNS.filter((r) => r.status != null && ["ok", "neutral"].includes(statusTone(r.status)));
  const failed = RUNS.filter((r) => r.status != null && r.status !== "needs_human" && ["err", "warn"].includes(statusTone(r.status)));
  expect(g.needs).toHaveLength(3);
  expect(g.working).toHaveLength(1);
  expect(g.done).toHaveLength(done.length);
  expect(g.failed).toHaveLength(failed.length);
  expect(g.needs.length + g.working.length + g.done.length + g.failed.length).toBe(RUNS.length);

  m = await mount(<RunSidebar rows={RUNS} nav={NAV} activePage="overview" />);
  expect([...m.host.querySelectorAll(".sh-side-label")].map((h) => h.firstElementChild?.textContent))
    .toEqual(["Needs you", "Working", "Done", "Failed"]);
  expect(count("needs")).toBe("3");
  expect(count("working")).toBe("1");
  expect(count("done")).toBe(String(done.length));
  expect(count("failed")).toBe(String(failed.length));
  // Every needs-you run is listed with a pulsing amber dot; the working one pings.
  const needs = [...group("needs")!.querySelectorAll<HTMLAnchorElement>("a.sh-side-run")];
  expect(needs.map((a) => a.getAttribute("href"))).toEqual(g.needs.map((r) => `#/runs/${r.run_id}`));
  expect(needs.every((a) => a.querySelector(".ui-dot.mo-pulse.ui-tone-warn"))).toBe(true);
  expect(group("working")!.querySelector(".ui-dot.mo-ping")).not.toBeNull();
  // Done and Failed show only their latest few; "All runs" links to the full list.
  expect(group("done")!.querySelectorAll("a.sh-side-run")).toHaveLength(4);
  expect(group("failed")!.querySelectorAll("a.sh-side-run")).toHaveLength(3);
  expect(m.host.querySelector('a.sh-side-more[href="#/runs"]')).not.toBeNull();
  // The New run button opens the dialog and is outlined, not the blue primary.
  const newRun = m.host.querySelector<HTMLAnchorElement>('a.sh-side-new[href="#/new"]')!;
  expect(newRun.className).toContain("ui-btn-secondary");
  // A row: title and a short relative age.
  expect(text(needs[0].querySelector(".sh-side-age"))).toMatch(/^(now|\d+(m|h|d|mo|y))$/);
});

test("the open run is highlighted, even when it is older than its group's first few", async () => {
  const old = groupRuns(RUNS).done.at(-1)!;
  m = await mount(<RunSidebar rows={RUNS} nav={NAV} activePage="runs" activeRunId={old.run_id} />);
  const active = m.host.querySelectorAll<HTMLAnchorElement>("a.sh-side-run.is-active");
  expect(active).toHaveLength(1);
  expect(active[0].getAttribute("href")).toBe(`#/runs/${old.run_id}`);
  expect(active[0].getAttribute("aria-current")).toBe("page");
  expect(group("done")!.querySelectorAll("a.sh-side-run")).toHaveLength(5);
});

test("page icons have accessible names and the open page is marked", async () => {
  m = await mount(<RunSidebar rows={[] as RunRow[]} nav={NAV} activePage="tasks" />);
  const pages = [...m.host.querySelectorAll<HTMLAnchorElement>(".sh-side-pages a")];
  expect(pages.map((a) => a.getAttribute("aria-label"))).toEqual(["Overview", "Runs", "Tasks", "Architecture"]);
  expect(pages.map((a) => a.getAttribute("href"))).toEqual(["#/", "#/runs", "#/tasks", "#/architecture"]);
  expect(pages.map((a) => a.getAttribute("aria-current"))).toEqual([null, null, "page", null]);
  expect(pages[2].className).toContain("is-active");
  // No runs: one sentence, no groups.
  expect(text(m.host.querySelector(".sh-side-empty"))).toBe("No runs yet.");
  expect(m.host.querySelector(".sh-side-group")).toBeNull();
});

test("in the narrow-screen sheet the page links carry their names", async () => {
  m = await mount(<RunSidebar rows={RUNS} nav={NAV} activePage="overview" inSheet />);
  const links = [...m.host.querySelectorAll<HTMLAnchorElement>(".sh-side-pagelink")];
  expect(links.map((a) => text(a))).toEqual(["Overview", "Runs", "Tasks", "Architecture"]);
  expect(links[0].getAttribute("aria-current")).toBe("page");
  expect(m.host.querySelector(".sh-side-brand")).toBeNull();
});
