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

function selectDemo() {
  act(() => radio("Start from", "demo").click());
  act(() => {
    const select = host.querySelector("select")!;
    select.value = "demo-01";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

test.each(["ctrlKey", "metaKey"])("%s + Enter sends the goal, engine and default mode", async key => {
  expect(host.textContent).not.toMatch(/plain|\brole\b/i);
  expect(host.querySelectorAll("select")).toHaveLength(0); // demo task picker only in Demo mode
  expect(host.querySelectorAll("input[name=mode]")).toHaveLength(4);
  typeGoal("   ");
  expect(start().disabled).toBe(true);
  typeGoal("Build a CSV reader\nInclude tests");
  await act(async () => {
    prompt().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", [key]: true, bubbles: true }));
  });
  expect(post).toHaveBeenCalledTimes(1);
  expect(post.mock.calls[0][0]).toBe("/api/runs");
  expect(JSON.parse(post.mock.calls[0][1].body)).toEqual({ engine: "claude", mode: "auto", goal: "Build a CSV reader\nInclude tests" });
  expect(location.hash).toBe("#/runs/abc");
});

test("demo replaces the draft and enables the gap option", async () => {
  typeGoal("draft");
  expect(host.querySelector("[type=checkbox]")).toBeNull();
  selectDemo();
  act(() => host.querySelector<HTMLInputElement>("[type=checkbox]")!.click());
  act(() => radio("Engine", "codex").click());
  await act(async () => start().click());
  expect(JSON.parse(post.mock.calls[0][1].body)).toEqual({ engine: "codex", mode: "auto", task: "demo-01", plant_gap: true });
});

test.each(["execute", "delegate", "unfold"])("posts selected mode %s", async mode => {
  typeGoal("Build a reader");
  act(() => host.querySelector<HTMLInputElement>(`input[name=mode][value=${mode}]`)!.click());
  await act(async () => start().click());
  expect(JSON.parse(post.mock.calls[0][1].body).mode).toBe(mode);
});

test.each([400, 404, 409])("shows backend detail for %i and preserves the draft", async status => {
  post.mockResolvedValueOnce(Response.json({ detail: "Cannot start run" }, { status }));
  typeGoal("draft");
  selectDemo();
  await act(async () => start().click());
  expect(host.querySelector('[role="alert"]')?.textContent).toBe("Cannot start run");
  act(() => radio("Start from", "goal").click());
  expect(prompt().value).toBe("draft");
  expect(start().disabled).toBe(false);
});
