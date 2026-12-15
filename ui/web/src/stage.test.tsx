// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { api } from "./api";
import { RunPage } from "./pages/RunPage";
import { joinAnswers } from "./run/cards/QuestionCard";
import { expect, test, vi } from "vitest";
import run from "./fixtures/stage1_run.json";
import answered from "./fixtures/stage1_needs_human_answered.json";
import type { RunDetail, Unit } from "./api";
import { eventsToGraph } from "./lib/canvas";
import { Canvas } from "./components/Canvas";
import { Questions, UnitView } from "./components/UnitView";

const { events, unit, run_id } = run as unknown as RunDetail;
test("all six calls appear in order and retries return from audit to work", () => {
  const { nodes, edges, calls, reworks } = eventsToGraph(events);
  expect(calls).toHaveLength(6);
  expect(
    nodes.flatMap((n) =>
      n.data.kind === "unit" ? [] : n.data.events.filter((e) => e.type === "call_started"),
    ),
  ).toEqual(calls);
  expect(reworks).toHaveLength(2);
  expect(edges.filter((e) => e.data?.event).map((e) => e.label)).toEqual(["retry ×1", "retry ×2"]);
  expect(nodes[0].data.cost).toBe(unit!.spent_usd);
});
test("unknown events remain selectable", () => {
  const unknown = { ...events[1], type: "future_event", seq: 501 };
  expect(eventsToGraph([...events, unknown]).nodes.find((n) => n.data.kind === "generic")?.data.events).toEqual(
    [unknown],
  );
});
test("child units nest inside parent bounds", () => {
  const child = { ...events[1], seq: 505, unit_id: "child", parent_unit_id: events[1].unit_id };
  const { nodes } = eventsToGraph([...events, child]);
  const n = nodes.find((n) => n.id === "child")!;
  expect(n.parentId).toBe(events[1].unit_id);
  expect(n.position.x + n.width!).toBeLessThan(nodes[0].width!);
});
test("Canvas mounts from common events", () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.stubGlobal(
    "DOMMatrixReadOnly",
    class {
      m22 = 1;
    },
  );
  vi.stubGlobal(
    "DOMMatrix",
    class {
      m22 = 1;
    },
  );
  const el = document.createElement("div");
  const root = createRoot(el);
  try {
    act(() => root.render(<Canvas events={events} />));
    expect(el.querySelector(".react-flow")).toBeTruthy();
    expect(el.textContent).toContain("3 work calls");
    expect(el.textContent).toContain("Audit");
  } finally {
    act(() => root.unmount());
    vi.unstubAllGlobals();
  }
});
test("unit shows grounded charter, failed and successful audits and worker report", () => {
  const html = renderToStaticMarkup(<UnitView unit={unit!} events={events} id={run_id} resume={() => {}} />);
  expect(html).toMatch(/Charter[\s\S]*Audit[\s\S]*FAIL[\s\S]*PASS[\s\S]*Upward report/);
  expect(html).toContain("Review skipped");
  expect(html).toContain("<mark");
  expect(html).toContain("<s>");
  expect(html).toContain("high");
});
test("questions become highlighted clarifications on the same run", () => {
  const u = answered.unit as unknown as Unit;
  const render = (unit: Unit) =>
    renderToStaticMarkup(<Questions unit={unit} id={answered.run_id} resume={() => {}} />);
  const waiting = render({ ...u, status: "needs_human", answers: [] });
  expect(waiting).toContain("Answer and resume");
  expect(waiting).toContain("shirt number");
  expect(render(u)).toContain("Answered questions");
  expect(render(u)).toContain("<mark");
  expect(render(u)).not.toContain("textarea");
});

test("resume reconnects after the first close and recovers when SSE ends early", async () => {
  const final = answered as unknown as RunDetail;
  const first = final.events.findIndex((e) => e.type === "run_closed");
  const paused = {
    ...final,
    events: final.events.slice(0, first + 1),
    unit: { ...final.unit!, status: "needs_human", answers: [] },
  };
  const run = vi.spyOn(api, "run").mockResolvedValueOnce(paused).mockResolvedValue(final);
  const fetchOutput = vi.spyOn(api, "deliverable").mockResolvedValue({
    available: false, kind: null, entry: null, url: null, zip_url: "", files: [],
  });
  const submit = vi.spyOn(api, "answer").mockResolvedValue(undefined);
  let stream: EventTarget | undefined;
  let url = "";
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal(
    "EventSource",
    class extends EventTarget {
      constructor(path: string) {
        super();
        url = path;
        stream = this;
      }
      close() {}
    },
  );
  const el = document.createElement("div");
  const root = createRoot(el);
  try {
    await act(async () => root.render(<RunPage id={final.run_id} tab="overview" />));
    // v3: the QuestionCard asks the 2 questions one at a time and sends them as one answer text.
    const answerNext = async (text: string) => {
      const field = el.querySelector("textarea")!;
      act(() => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(field, text);
        field.dispatchEvent(new Event("input", { bubbles: true }));
      });
      await act(async () => {
        el.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      });
    };
    await answerNext(final.unit!.answers[0]);
    expect(submit).not.toHaveBeenCalled();
    await answerNext("As above.");
    expect(submit).toHaveBeenCalledWith(final.run_id, joinAnswers(final.unit!.questions, [final.unit!.answers[0], "As above."]));
    expect(url).toBe(api.streamUrl(final.run_id, paused.events.at(-1)!.seq));
    await act(async () => {
      stream!.dispatchEvent(new Event("end"));
    });
    expect(run).toHaveBeenCalledTimes(2);
    expect(fetchOutput).toHaveBeenCalledTimes(2);
    expect(el.textContent).toContain("Answered questions");
    expect(el.querySelector(".rp-header .ui-status")?.getAttribute("data-status")).toBe("done");
    expect(el.querySelector(".rp-header .ui-status")?.textContent).toBe("Done");
  } finally {
    act(() => root.unmount());
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  }
});

const output = {
  available: true, entry: null, url: null, zip_url: "/files.zip",
  files: [{ path: "main.py", size: 88, url: "/main.py", test: false }],
};

async function withOutput(data: Awaited<ReturnType<typeof api.deliverable>>, check: (el: HTMLElement) => void, tab = "deliverable") {
  const detail = answered as unknown as RunDetail;
  vi.spyOn(api, "run").mockResolvedValue(detail);
  vi.spyOn(api, "deliverable").mockResolvedValue(data);
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const el = document.createElement("div");
  const root = createRoot(el);
  try {
    await act(async () => root.render(<RunPage id={detail.run_id} tab={tab} />));
    check(el);
  } finally {
    act(() => root.unmount());
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  }
}

test("retired tab falls back to VSM (the first tab) and only current tabs remain", async () => {
  await withOutput({ ...output, kind: "files" }, (el) => {
    expect(Array.from(el.querySelectorAll(".rp-tabs .ui-tab-label"), b => b.textContent))
      .toEqual(["VSM", "Overview", "Organisation", "Timeline", "Decisions", "Regulation", "Deliverable", "Raw"]);
    expect(el.querySelector('.rp-tabs [aria-current="page"] .ui-tab-label')?.textContent).toBe("VSM");
  }, "diff");
});

test("web app opens directly and previews in an opaque sandbox", async () => {
  const url = "/deliverable/r/index.html";
  await withOutput({ ...output, kind: "web", url, entry: "index.html" }, (el) => {
    const link = el.querySelector<HTMLAnchorElement>(".rd-dl a[data-action=\"open-app\"]")!;
    expect(link.textContent).toContain("Open app");
    expect(link.href).toBe(window.location.origin + url);
    expect(link.target).toBe("_blank");
    expect(link.rel).toBe("noopener noreferrer");
    expect(el.querySelector(".rd-dl input[aria-label=\"App link\"]")?.getAttribute("readonly")).toBe("");
    expect(el.querySelector<HTMLInputElement>(".rd-dl input[aria-label=\"App link\"]")?.value).toBe(window.location.origin + url);
    expect(el.querySelector("iframe")?.getAttribute("src")).toBe(url);
    expect(el.querySelector("iframe")?.getAttribute("sandbox")).toBe("allow-scripts allow-forms allow-modals");
  });
});

test("files have individual and archive links without an app action", async () => {
  await withOutput({ ...output, kind: "files" }, (el) => {
    expect(el.textContent).not.toContain("Open app");
    expect(el.querySelector("iframe")).toBeNull();
    expect(el.querySelector('a[href="/main.py"]')?.textContent).toContain("88 B");
    expect(el.querySelector('a[href="/files.zip"]')?.textContent).toBe("Download .zip");
  });
});

test("unavailable output waits for the unit", async () => {
  await withOutput({ ...output, available: false, kind: null, files: [] }, (el) => {
    expect(el.textContent).toContain("The deliverable appears here when the unit finishes");
    expect(el.querySelector(".rd-dl a")).toBeNull();
  });
});
