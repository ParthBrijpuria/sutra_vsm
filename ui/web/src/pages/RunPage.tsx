import { useEffect, useRef, useState } from "react";
import { api, type RunDetail, type TestResult, type VsmEvent } from "../api";
import { DiffView } from "../components/DiffView";
import { Timeline } from "../components/Timeline";
import { AUDIT_ONLY, runLabel, Empty, fmtCost, fmtDur, fmtNum, StatusBadge } from "../components/common";
import { go } from "../lib/router";
import { runOutcome } from "../lib/timeline";

import { Canvas } from "../components/Canvas";
import { UnitView } from "../components/UnitView";
import "../stage.css";

const TABS = ["unit", "timeline", "canvas", "diff", "tests", "raw"] as const;
type Tab = (typeof TABS)[number];

/** Loads the run, then follows it over SSE until run_closed (works for terminal-started runs too). */
function useRun(id: string) {
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<VsmEvent[]>([]);
  const [live, setLive] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const [after, setAfter] = useState<number>();
  useEffect(() => {
    let cancelled = false;
    let es: EventSource | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let refresh: ReturnType<typeof setTimeout>;
    let latest = -1;
    let endedStream = false;
    function follow(seq: number) {
      setLive(true);
      es = new EventSource(api.streamUrl(id, seq));
      es.addEventListener("event", (m) => {
        const e = JSON.parse((m as MessageEvent).data) as VsmEvent;
        latest = Math.max(latest, e.seq);
        setEvents((prev) => (prev.some((p) => p.seq === e.seq) ? prev : [...prev, e]));
        if (e.src === "ours") {
          clearTimeout(refresh);
          refresh = setTimeout(
            () =>
              api
                .run(id)
                .then((d) => {
                  if (!cancelled && !endedStream && (d.events.at(-1)?.seq ?? -1) >= latest) setDetail(d);
                })
                .catch(() => {}),
            150,
          );
        }
      });
      es.addEventListener("end", () => {
        endedStream = true;
        es?.close();
        clearTimeout(refresh);
        load(true);
      });
    }
    async function load(ended = false) {
      try {
        const d = await api.run(id);
        if (cancelled) return;
        setDetail(d);
        setEvents(d.events);
        setErr(null);
        const seq = d.events.at(-1)?.seq ?? -1;
        const waitingForResume = after != null && seq <= after;
        const running = waitingForResume || d.events.at(-1)?.type !== "run_closed";
        setLive(running);
        // Older servers stop on the first close even when it predates the cursor.
        if (running && ended) timer = setTimeout(() => load(true), 1000);
        else if (running) follow(after ?? seq);
      } catch (e) {
        if (cancelled) return;
        setErr(String(e));
        timer = setTimeout(() => load(ended), 1500);
      }
    }
    if (after != null) follow(after);
    else load();
    return () => {
      cancelled = true;
      es?.close();
      clearTimeout(timer);
      clearTimeout(refresh);
    };
  }, [id, after]);
  return { detail, events, live, err, resume: () => setAfter(events.at(-1)?.seq ?? -1) };
}

function RunContext({ detail, events }: { detail: RunDetail; events: VsmEvent[] }) {
  const h = detail.header;
  const o = runOutcome(events);
  const commits = h.commits ?? {};
  const sha = (c: any) => (c?.commit ? String(c.commit).slice(0, 7) : "uncommitted") + (c?.dirty ? "*" : "");
  return (
    <aside>
      <h2>Run summary</h2>
      <div className="stats">
        <div>
          <b>{fmtCost(o.cost)}</b>
          <span>cost (est.)</span>
        </div>
        <div>
          <b>
            {fmtNum(o.tokens?.input_tokens)} / {fmtNum(o.tokens?.output_tokens)}
          </b>
          <span>tokens in / out</span>
        </div>
        <div>
          <b>{o.turns ?? "–"}</b>
          <span>turns</span>
        </div>
        <div>
          <b>{fmtDur(o.duration)}</b>
          <span>agent time</span>
        </div>
        <div>
          <b>
            {o.diff ? (
              <>
                <span className="add">+{o.diff.add}</span> <span className="del">−{o.diff.del}</span>
              </>
            ) : (
              "–"
            )}
          </b>
          <span>{o.diff ? `${o.diff.files} files` : "diff"}</span>
        </div>
        <div>
          <b className={o.tests ? (o.tests.passed === o.tests.total ? "pass" : "fail") : ""}>
            {h.task === "goal" ? "Unit audit only" : o.tests ? `${o.tests.passed}/${o.tests.total}` : "–"}
          </b>
          <span>acceptance</span>
        </div>
      </div>
      <div className="panel-title">Details</div>
      <div className="kv">
        <div>
          <span>Run ID</span>
          <code>{detail.run_id}</code>
        </div>
        <div>
          <span>role</span>
          {h.role}
        </div>
        <div>
          <span>engine</span>
          {h.engine} <span className="muted">{h.cli_version}</span>
        </div>
        <div>
          <span>model</span>
          {o.model ?? h.model_requested ?? "–"}
        </div>
        <div>
          <span>permissions</span>
          {permissionText(h.permission)}
        </div>
        <div>
          <span>executor</span>
          {h.executor}
          {h.image_digest ? ` · ${h.image_digest}` : ""}
        </div>
        <div>
          <span>versions</span>
          <span className="mono">
            project {sha(commits.project)} · task {sha(commits.task)} · roles {sha(commits.roles)}
          </span>
        </div>
        <div>
          <span>host</span>python {h.host?.python} · {h.host?.platform}
        </div>
        {h.retry_of && (
          <div>
            <span>attempt</span>
            {h.attempt} (retry of <a href={`#/runs/${h.retry_of}`}>{String(h.retry_of).slice(0, 8)}</a>)
          </div>
        )}
      </div>
    </aside>
  );
}

function Lazy<T>({
  load,
  deps,
  render,
}: {
  load: () => Promise<T>;
  deps: unknown[];
  render: (v: T) => JSX.Element;
}) {
  const [v, setV] = useState<{ value: T } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const loader = useRef(load);
  loader.current = load;
  useEffect(() => {
    setV(null);
    loader
      .current()
      .then((x) => setV({ value: x }))
      .catch((e) => setErr(String(e)));
  }, deps); // eslint-disable-line
  if (err) return <p className="error">{err}</p>;
  if (!v) return <Empty>Loading…</Empty>;
  return render(v.value);
}

function TestsView({ t }: { t: TestResult | null }) {
  if (!t) return <Empty>No acceptance results (the check runs after the agent finishes).</Empty>;
  return (
    <div>
      <div className="tl-bar">
        <span>
          <b className={t.passed === t.total ? "pass" : "fail"}>
            {t.passed}/{t.total} passed
          </b>
          <span className="muted">
            {" "}
            · {t.failed} failed · {t.errors} errors · {t.skipped} skipped · {t.duration_s}s · run in a clean
            copy, never the agent's folder
          </span>
        </span>
      </div>
      <table className="grid">
        <thead>
          <tr>
            <th>Outcome</th>
            <th>Test</th>
            <th>Message</th>
          </tr>
        </thead>
        <tbody>
          {t.cases.map((c) => (
            <tr key={c.name}>
              <td>
                <span className={c.outcome === "passed" ? "pass" : "fail"}>{c.outcome}</span>
              </td>
              <td className="mono">{c.name}</td>
              <td className="muted">{c.message}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {t.cases.length === 0 && t.output_tail && <pre className="code">{t.output_tail}</pre>}
    </div>
  );
}

function RawView({ text }: { text: string }) {
  const [open, setOpen] = useState<number | null>(null);
  const lines = text.split("\n").filter(Boolean);
  if (!lines.length) return <Empty>No raw engine log.</Empty>;
  return (
    <div className="raw">
      <div className="tl-bar">
        <span className="muted">
          {lines.length} lines · the engine's original JSONL, untouched · click a line to pretty-print
        </span>
      </div>
      {lines.map((l, i) => {
        let pretty = l;
        if (open === i) {
          try {
            pretty = JSON.stringify(JSON.parse(l), null, 2);
          } catch {
            /* keep raw */
          }
        }
        return (
          <div
            key={i}
            className={`raw-line ${open === i ? "open" : ""}`}
            onClick={() => setOpen(open === i ? null : i)}
          >
            <span className="ln">{i + 1}</span>
            <pre>{pretty}</pre>
          </div>
        );
      })}
    </div>
  );
}

export function RunPage({ id, tab }: { id: string; tab?: string }) {
  const { detail, events, live, err, resume } = useRun(id);
  const tabs = TABS.filter((t) => t !== "unit" || detail?.unit);
  const current: Tab = tabs.find((t) => t === tab) ?? tabs[0];
  if (!detail)
    return (
      <div className="page">
        {err ? (
          <Empty>
            Waiting for the run to start… <span className="muted">{err}</span>
          </Empty>
        ) : (
          <Empty>Loading…</Empty>
        )}
      </div>
    );
  const h = detail.header;
  const o = runOutcome(events);
  const stats = [
    o.turns != null && o.turns + (o.turns === 1 ? " turn" : " turns"),
    o.cost != null ? fmtCost(o.cost) : o.tokens && fmtNum(o.tokens.output_tokens) + " tokens out",
    h.engine === "claude" ? "Claude Code" : h.engine === "codex" ? "Codex" : h.engine,
    h.task === "goal" ? AUDIT_ONLY : o.tests && o.tests.passed + "/" + o.tests.total + " tests",
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <div className={current === "canvas" ? "workspace wide" : "workspace"}>
      <section className="run">
        <header className="bar">
          <h1>{runLabel(h.task, h.title) ?? "?"}</h1>
          <StatusBadge status={detail.unit?.status ?? o.status} />
          {live && (
            <span className="live">
              <span className="pulse" />
              live
            </span>
          )}
          <div className="switch">
            {tabs.map((t) => (
              <button key={t} className={t === current ? "on" : ""} onClick={() => go(`/runs/${id}/${t}`)}>
                {t}
              </button>
            ))}
          </div>
          <span className="mono muted">{stats}</span>
        </header>
        <div className="run-content" key={current}>
          {current === "unit" && detail.unit && (
            <UnitView unit={detail.unit} events={events} id={id} resume={resume} />
          )}
          {current === "canvas" && <Canvas events={events} />}
          {current === "timeline" && <Timeline events={events} />}
          {current === "diff" && (
            <Lazy
              load={() => api.diff(id)}
              deps={[id, detail.has_diff]}
              render={(d) => <DiffView text={d} />}
            />
          )}
          {current === "tests" && (h.task === "goal" ? <Empty>{AUDIT_ONLY}</Empty> :
            <Lazy
              load={() => api.tests(id)}
              deps={[id, detail.has_tests]}
              render={(t) => <TestsView t={t} />}
            />
          )}
          {current === "raw" && (
            <Lazy load={() => api.raw(id)} deps={[id, live]} render={(r) => <RawView text={r} />} />
          )}
        </div>
      </section>
      {current !== "canvas" && <RunContext detail={detail} events={events} />}
    </div>
  );
}

/** Each adapter describes its own permission setup; show the parts that exist. */
function permissionText(p: Record<string, unknown> | undefined): string {
  if (!p) return "–";
  if (p.mode) return [p.mode, ((p.tools as string[] | undefined) ?? []).join(", ")].filter(Boolean).join(" · ");
  if (p.sandbox)
    return [
      `sandbox ${p.sandbox}`,
      p.network ? `network ${p.network}` : "",
      p.approval_policy ? `approvals ${p.approval_policy}` : "",
    ]
      .filter(Boolean)
      .join(" · ");
  return "–";
}
