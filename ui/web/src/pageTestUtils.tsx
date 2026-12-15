// Test helpers for the part B page tests: mount into jsdom, flush effects, typed fixtures.
import { act, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { vi } from "vitest";
import type { Meta, RunRow, TaskInfo } from "./api";
import runsJson from "./fixtures/v2/runs.json";
import tasksJson from "./fixtures/v2/tasks.json";
import metaJson from "./fixtures/v2/meta.json";

export const RUNS = runsJson as unknown as RunRow[];
export const TASKS = tasksJson as unknown as TaskInfo[];
export const META = metaJson as unknown as Meta;

/** "Now" for the fixtures: the day after the newest recorded run. */
export const NOW = new Date("2026-12-15T12:00:00Z");

export interface Mounted { host: HTMLDivElement; root: Root; unmount: () => void }

export async function mount(el: ReactElement): Promise<Mounted> {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(el));
  await flush();
  return {
    host, root,
    unmount: () => { act(() => root.unmount()); host.remove(); },
  };
}

/** Let pending promises (mocked api calls) settle and React commit. */
export async function flush(times = 3) {
  for (let i = 0; i < times; i++) await act(async () => { await Promise.resolve(); });
}

/** Navigate the hash router and let the page re-render. */
export async function navigate(hash: string) {
  await act(async () => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  await flush();
}

export function text(el: Element | null | undefined) {
  return (el?.textContent ?? "").replace(/\s+/g, " ").trim();
}
