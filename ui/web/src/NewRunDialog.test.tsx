// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api } from "./api";
import { NewRunDialog } from "./components/NewRunDialog";

let root: Root;
const host = document.createElement("div");
const post = vi.fn();
const prompt = () => host.querySelector("textarea")!;
const start = () => host.querySelector<HTMLButtonElement>(".pg-newrun-start")!;
const radio = (group: string, value: string) => host.querySelector<HTMLButtonElement>(`[role=radiogroup][aria-label="${group}"] [data-value="${value}"]`)!;

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("fetch", post.mockReset().mockResolvedValue(Response.json({ run_id: "abc" })));
  vi.spyOn(api, "meta").mockResolvedValue({
    engines: [
      { name: "claude", available: true, note: null },
      { name: "codex", available: true, note: null },
    ],
    tasks: ["demo-01"], roles: [], unit_roles: {}, active: [],
  });
  vi.spyOn(api, "tasks").mockResolvedValue([]);
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(<NewRunDialog />));
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  location.hash = "";
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function typeGoal(value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(prompt(), value);
    prompt().dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const advanced = () => host.querySelector<HTMLButtonElement>(".pg-newrun-adv-head")!;
const openAdvanced = () => { if (advanced().getAttribute("aria-expanded") !== "true") act(() => advanced().click()); };

function selectDemo() {
  openAdvanced();
  act(() => {
    const select = host.querySelector<HTMLSelectElement>('select[aria-label="Demo task"]')!;
    select.value = "demo-01";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

function typeBudget(value: string) {
  const input = host.querySelector<HTMLInputElement>(".pg-newrun-budget")!;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

test.each(["ctrlKey", "metaKey"])("%s + Enter sends the goal and engine, and no mode", async key => {
  expect(host.textContent).not.toMatch(/plain|\brole\b/i);
  expect(host.textContent).toContain("each unit decides whether to do the work itself, hand out tasks, or divide into sub-units; the kernel enforces the limits");
  expect(host.querySelectorAll("select")).toHaveLength(0); // engine, model and demo tasks wait under Advanced
  expect(host.querySelectorAll("input[name=mode], [aria-label=Mode]")).toHaveLength(0);
  typeGoal("   ");
  expect(start().disabled).toBe(true);
  typeGoal("Build a CSV reader\nInclude tests");
  await act(async () => {
    prompt().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", [key]: true, bubbles: true }));
  });
  expect(post).toHaveBeenCalledTimes(1);
  expect(post.mock.calls[0][0]).toBe("/api/runs");
  const body = JSON.parse(post.mock.calls[0][1].body);
  expect(body).toEqual({ engine: "claude", goal: "Build a CSV reader\nInclude tests" });
  expect(body).not.toHaveProperty("mode");
  expect(location.hash).toBe("#/runs/abc");
});

test("a budget is sent in dollars; a bad one blocks the start", async () => {
  typeGoal("Build a reader");
  typeBudget("abc");
  expect(start().disabled).toBe(true);
  expect(host.querySelector('[role="alert"]')?.textContent).toContain("more than 0");
  typeBudget("25");  // over the kernel's MAX_RUN_USD: said next to the field, not refused off-screen
  expect(start().disabled).toBe(true);
  expect(host.querySelector('[role="alert"]')?.textContent).toContain("at most $20");
  typeBudget("$3.5");
  expect(start().disabled).toBe(false);
  await act(async () => start().click());
  expect(JSON.parse(post.mock.calls[0][1].body)).toEqual({ engine: "claude", goal: "Build a reader", budget_usd: 3.5 });
});

test("Advanced holds engine and model; a demo task replaces the goal and enables the gap option", async () => {
  typeGoal("draft");
  expect(host.querySelector("[type=checkbox]")).toBeNull();
  openAdvanced();
  expect(host.querySelector('[role=radiogroup][aria-label="Engine"]')).not.toBeNull();
  selectDemo();
  expect(host.querySelector("textarea")).toBeNull();
  act(() => host.querySelector<HTMLInputElement>("[type=checkbox]")!.click());
  act(() => radio("Engine", "codex").click());
  await act(async () => start().click());
  expect(JSON.parse(post.mock.calls[0][1].body)).toEqual({ engine: "codex", task: "demo-01", plant_gap: true });
});

test.each([400, 404, 409])("shows backend detail for %i and preserves the draft", async status => {
  post.mockResolvedValueOnce(Response.json({ detail: "Cannot start run" }, { status }));
  typeGoal("draft");
  selectDemo();
  await act(async () => start().click());
  expect(host.querySelector('[role="alert"]')?.textContent).toBe("Cannot start run");
  act(() => [...host.querySelectorAll("button")].find((b) => b.textContent === "Use my own goal")!.click());
  expect(prompt().value).toBe("draft");
  expect(start().disabled).toBe(false);
});

test("no user-visible \"mode\" anywhere in the dialog, Advanced open or closed", () => {
  const visible = () => [host.textContent ?? "", ...[...host.querySelectorAll("[title],[aria-label],[placeholder]")]
    .flatMap((e) => [e.getAttribute("title"), e.getAttribute("aria-label"), e.getAttribute("placeholder")])].join(" ");
  expect(visible()).not.toMatch(/\bmodes?\b/i);
  openAdvanced();
  selectDemo();
  expect(visible()).not.toMatch(/\bmodes?\b/i);
});
