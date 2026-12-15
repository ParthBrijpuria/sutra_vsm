// @vitest-environment jsdom
// Architecture (#/architecture): S1–S5 map card with source links, the doc at reading width,
// inline repo paths linked to the source viewer, mermaid diagrams redrawn per theme.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api } from "./api";
import { ArchitecturePage, VSM_MAP } from "./pages/ArchitecturePage";
import { flush, mount, text, type Mounted } from "./pageTestUtils";

const mermaid = vi.hoisted(() => ({
  initialize: vi.fn(),
  render: vi.fn(async (id: string, _code: string) => ({ svg: `<svg data-diagram="${id}"></svg>`, bindFunctions: undefined })),
}));
vi.mock("mermaid", () => ({ default: mermaid }));

const DOC = [
  "# Architecture (Stage 1)",
  "",
  "The runner lives in `kernel/runner.py`; `not a path` stays code.",
  "",
  "```mermaid",
  "flowchart LR",
  '  A --> B',
  '  click A href "../kernel/runner.py"',
  "```",
  "",
  "## 4. Folders",
].join("\n");

let m: Mounted | null = null;

beforeEach(() => {
  mermaid.initialize.mockClear();
  mermaid.render.mockClear();
  vi.spyOn(api, "architecture").mockResolvedValue({ path: "docs/architecture.md", markdown: DOC });
  vi.spyOn(api, "source").mockResolvedValue({ path: "", kind: "dir", entries: [{ name: "kernel", dir: true }, { name: "docs", dir: true }] });
});

afterEach(() => {
  m?.unmount();
  m = null;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("S1–S5 map card on top, every system with links to its source", async () => {
  m = await mount(<ArchitecturePage theme="light" />);
  const rows = [...m.host.querySelectorAll(".pg-vsm-row")];
  expect(rows.map((r) => text(r.querySelector(".pg-vsm-id")))).toEqual(["S1", "S2", "S3", "S3*", "S4", "S5"]);
  expect(rows.map((r) => text(r.querySelector(".pg-vsm-name")))).toEqual(VSM_MAP.map((s) => s.name));
  expect(rows[0].querySelector('a[href="#/source/kernel/unit_runner.py"]')).not.toBeNull();
  // The map comes before the doc.
  const card = m.host.querySelector(".pg-vsm")!, doc = m.host.querySelector(".pg-arch-doc")!;
  expect(card.compareDocumentPosition(doc) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("doc renders at reading width with repo paths linked, and diagrams redraw per theme", async () => {
  m = await mount(<ArchitecturePage theme="light" />);
  await flush(5);
  const md = m.host.querySelector(".pg-arch-md.pg-read")!;
  expect(text(md.querySelector("h1"))).toBe("Architecture (Stage 1)");
  expect(md.querySelector('a[href="#/source/kernel/runner.py"] code')?.textContent).toBe("kernel/runner.py");
  expect([...md.querySelectorAll("code")].find((c) => c.textContent === "not a path")?.closest("a")).toBeNull();
  expect(m.host.querySelector('.pg-arch-src a[href="#/source/docs/architecture.md"]')).not.toBeNull();

  expect(mermaid.initialize).toHaveBeenLastCalledWith(expect.objectContaining({ theme: "neutral", securityLevel: "loose" }));
  expect(mermaid.render.mock.calls[0][1]).toContain('href "#/source/kernel/runner.py"'); // ../path → source viewer
  expect(m.host.querySelector(".pg-diagram svg[data-diagram]")).not.toBeNull();

  await act(async () => m!.root.render(<ArchitecturePage theme="dark" />));
  await flush(5);
  expect(mermaid.initialize).toHaveBeenLastCalledWith(expect.objectContaining({ theme: "dark" }));
  expect(mermaid.render).toHaveBeenCalledTimes(2);
  expect(m.host.querySelector(".pg-diagram svg[data-diagram]")).not.toBeNull();
});

test("a load error shows a Retry callout", async () => {
  vi.mocked(api.architecture).mockRejectedValueOnce(new Error("500 boom"));
  m = await mount(<ArchitecturePage theme="light" />);
  expect(text(m.host.querySelector(".ui-callout-err"))).toContain("500 boom");
  const retry = [...m.host.querySelectorAll("button")].find((b) => b.textContent === "Retry")!;
  await act(async () => retry.click());
  await flush();
  expect(m.host.querySelector(".ui-callout-err")).toBeNull();
  expect(m.host.querySelector(".pg-arch-md h1")).not.toBeNull();
});
