// @vitest-environment jsdom
// Deliverable tab (part D): file tree with tests tagged + viewer, diff per file, hidden tests,
// and the Open app / Download zip actions. (Preview and the stage.test deliverable cases cover web.)
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, type Deliverable, type RunDetail } from "./api";
import { DeliverableTab, fileTree, splitDiff } from "./run/tabs/DeliverableTab";
import runFixture from "./fixtures/v2/stage4_unfold_830da318.json";
import deliverableFixture from "./fixtures/v2/stage4_unfold_830da318_deliverable.json";
import testsFixture from "./fixtures/v2/stage4_unfold_830da318_tests.json";

const run = runFixture as unknown as RunDetail;
const deliverable = deliverableFixture as unknown as Deliverable;
const DIFF = `diff --git a/ledger/core.py b/ledger/core.py
new file mode 100644
--- /dev/null
+++ b/ledger/core.py
@@ -0,0 +1,2 @@
+class Ledger:
+    pass
diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1,2 +1,2 @@
 # Money
-old line
+new line
`;
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
let fetched: string[];

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  fetched = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    fetched.push(url);
    const body = url.endsWith("/diff") ? DIFF : url.endsWith("/tests") ? JSON.stringify(testsFixture) : "print('hello')\n";
    return new Response(body, { status: 200 });
  }));
  vi.spyOn(api, "deliverable").mockResolvedValue(deliverable);
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "#/");
});

async function render(view = "") {
  window.history.replaceState(null, "", `#/runs/${run.run_id}/deliverable${view ? "?view=" + view : ""}`);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  await act(async () => root.render(<DeliverableTab id={run.run_id} detail={run} events={run.events} live={false} resume={() => {}} />));
  await act(async () => { await new Promise((r) => setTimeout(r, 10)); });
}

test("pure helpers: a nested file tree and a diff split per file", () => {
  const tree = fileTree(deliverable.files);
  expect(tree.dirs.map((d) => d.name)).toEqual([...new Set(deliverable.files.filter((f) => f.path.includes("/")).map((f) => f.path.split("/")[0]))].sort());
  const parts = splitDiff(DIFF);
  expect(parts.map((p) => [p.path, p.add, p.del])).toEqual([["ledger/core.py", 2, 0], ["README.md", 1, 1]]);
});

test("files: a tree with test files tagged, each a real link, and a viewer on click", async () => {
  await render();
  expect(host.querySelector('[role="radio"][aria-checked="true"]')?.textContent).toBe("Files");
  expect(host.textContent).not.toContain("Open app");
  expect(host.querySelector("iframe")).toBeNull();
  const zip = host.querySelector<HTMLAnchorElement>(`a[href="${deliverable.zip_url}"]`)!;
  expect(zip.textContent).toBe("Download .zip");
  expect(zip.hasAttribute("download")).toBe(true);
  const files = host.querySelectorAll<HTMLAnchorElement>("a.rd-dl-file");
  expect(files).toHaveLength(deliverable.files.length);
  const tests = deliverable.files.filter((f) => f.test);
  expect([...files].filter((a) => a.querySelector(".ui-badge")?.textContent === "test")).toHaveLength(tests.length);
  const readme = deliverable.files.find((f) => f.path === "README.md")!;
  const link = host.querySelector<HTMLAnchorElement>(`a[href="${readme.url}"]`)!;
  expect(link.textContent).toContain(`${readme.size} B`);
  await act(async () => link.click());
  await act(async () => { await new Promise((r) => setTimeout(r, 10)); });
  expect(fetched).toContain(readme.url);
  expect(host.querySelector(".rd-dl-view .ui-code")?.textContent).toContain("print('hello')");
});

test("diff: one DiffView per changed file with a file list", async () => {
  await render("diff");
  expect(fetched).toContain(`/api/runs/${run.run_id}/diff`);
  expect(host.querySelectorAll(".rd-dl-diffitem .ui-diff")).toHaveLength(2);
  expect(host.querySelector(".rd-dl-diffnav")?.textContent).toContain("2 files");
  expect(host.querySelector(".rd-dl-diffnav")?.textContent).toContain("+3 −1");
});

test("tests: the hidden test report with every case", async () => {
  await render("tests");
  expect(fetched).toContain(`/api/runs/${run.run_id}/tests`);
  expect(host.textContent).toContain(`${testsFixture.passed}/${testsFixture.total}`);
  expect(host.textContent).toContain("all passed");
  expect(host.querySelectorAll("tbody tr")).toHaveLength(testsFixture.cases.length);
});

test("switching views writes ?view= and the default view needs no fetch", async () => {
  await render();
  expect(fetched).toHaveLength(0);
  const diff = [...host.querySelectorAll<HTMLButtonElement>('[role="radio"]')].find((b) => b.textContent === "Diff")!;
  await act(async () => diff.click());
  expect(window.location.hash).toContain("view=diff");
});
