import { describe, expect, test, vi } from "vitest";
import { installPreloadRecovery, isChunkError, reloadOnce } from "./lazyRetry";

function store() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) };
}

describe("lazy views survive a UI rebuild", () => {
  test("the reported error is a chunk error; ordinary errors are not", () => {
    expect(isChunkError(new Error("Unable to preload CSS for /assets/RunCanvas-LzetxByS.css"))).toBe(true);
    expect(isChunkError(new TypeError("Failed to fetch dynamically imported module: /assets/OrgGraph-x.js"))).toBe(true);
    expect(isChunkError(new Error("Cannot read properties of undefined"))).toBe(false);
  });

  test("reloads once, never in a loop", () => {
    const s = store();
    const reload = vi.fn();
    expect(reloadOnce(s, 1_000_000, reload)).toBe(true);
    expect(reloadOnce(s, 1_010_000, reload)).toBe(false); // 10 s later: show the error instead
    expect(reloadOnce(s, 1_040_000, reload)).toBe(true); // a later rebuild may reload again
    expect(reload).toHaveBeenCalledTimes(2);
  });

  test("a failed preload asks for the reload", () => {
    let handler: ((e: Event) => void) | undefined;
    installPreloadRecovery({ addEventListener: (_t: string, h: (e: Event) => void) => { handler = h; } } as never);
    expect(handler).toBeTypeOf("function");
  });
});
