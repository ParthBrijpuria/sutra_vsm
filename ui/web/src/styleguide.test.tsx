// @vitest-environment jsdom
// The style guide renders every shared component; this keeps src/ui importable and render-safe.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test, vi } from "vitest";
import { StyleguidePage } from "./pages/StyleguidePage";
import { statusLabel, statusTone } from "./ui";
import { parseHash, href, runHref } from "./lib/router";

test("style guide renders tokens, every status and the core components", () => {
  const html = renderToStaticMarkup(<StyleguidePage />);
  for (const text of ["--bg", "--accent", "Needs your answer", "Over budget", "Timed out", "Running", "ui-table", "ui-tab", "ui-tree", "ui-diff-add", "ui-meter-warn", "ui-meter-err", "ui-skeleton"]) {
    expect(html).toContain(text);
  }
});

test("style guide mounts and opens the dialog with focus inside", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const el = document.createElement("div");
  document.body.appendChild(el);
  const root = createRoot(el);
  try {
    await act(async () => root.render(<StyleguidePage />));
    const open = Array.from(el.querySelectorAll("button")).find((b) => b.textContent === "Open dialog")!;
    await act(async () => open.click());
    const dialog = document.querySelector('[role="dialog"]')!;
    expect(dialog.textContent).toContain("Cancel this run?");
    await act(async () => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
    expect(document.querySelector('[role="dialog"]')).toBeNull();
  } finally {
    act(() => root.unmount());
    el.remove();
    vi.unstubAllGlobals();
  }
});

test("status tones and plain labels", () => {
  expect(statusTone("done")).toBe("ok");
  expect(statusTone("needs_human")).toBe("warn");
  expect(statusTone("cancelled")).toBe("err");
  expect(statusTone(null)).toBe("live");
  expect(statusTone("pending")).toBe("neutral");
  expect(statusLabel("needs_human")).toBe("Needs your answer");
  expect(statusLabel(undefined)).toBe("Running");
});

test("router: v1 URLs, legacy tabs and hash query params", () => {
  expect(parseHash("#/").route).toEqual({ name: "overview" });
  expect(parseHash("").route).toEqual({ name: "overview" });
  expect(parseHash("#/runs?status=done&mode=unfold").query.get("mode")).toBe("unfold");
  expect(parseHash("#/runs/abc/unit").route).toMatchObject({ name: "run", id: "abc", tab: "overview" });
  const canvas = parseHash("#/runs/abc/canvas");
  expect(canvas.route).toMatchObject({ name: "run", tab: "timeline" });
  expect(canvas.query.get("view")).toBe("canvas");
  expect(parseHash("#/runs/abc/diff").route).toMatchObject({ name: "run", tab: null });
  expect(parseHash("#/new/demo-01").route).toEqual({ name: "new", task: "demo-01" });
  expect(parseHash("#/source/kernel/runner.py").route).toEqual({ name: "source", path: "kernel/runner.py" });
  expect(href("/runs", { status: "done", q: "" })).toBe("#/runs?status=done");
  expect(runHref("abc", "timeline", { view: "canvas" })).toBe("#/runs/abc/timeline?view=canvas");
});
