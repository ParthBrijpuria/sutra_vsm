// Architecture (#/architecture), DESIGN.md §4.10: an S1–S5 map card on top (a VSM view, so its
// S-tags keep their system colours; nothing else on the page is coloured), then
// docs/architecture.md at a readable width. ```mermaid blocks render as diagrams whose boxes
// link to their source files (opened in the read-only source viewer).
import { useEffect, useMemo, useRef, useState } from "react";
import { FileCode2 } from "lucide-react";
import { api, type SourceEntry } from "../api";
import { linkablePath, sourceHref, splitDoc, toUiLinks } from "../lib/architecture";
import type { STag as Tag } from "../lib/stag";
import { Button, Callout, Card, Icon, Loading, Page, PageHeader, Skeleton, SkeletonText, STag } from "../ui";
import { Prose } from "./Prose";
import "./pages.css";

/** The viable system model as Sutra implements it, one line per system, each with its code. */
export const VSM_MAP: { id: string; name: string; what: string; files: string[] }[] = [
  { id: "S1", name: "Operations", what: "Does the work: one unit, parallel task workers (delegate) or child units (unfold).",
    files: ["kernel/unit_runner.py", "kernel/delegate.py", "kernel/child.py"] },
  { id: "S2", name: "Coordination", what: "Keeps parallel work apart: owned files, the interface registry, the scheduler and merges.",
    files: ["kernel/s2.py", "kernel/scheduler.py"] },
  { id: "S3", name: "Control", what: "Budgets and rights: the ledger and guard around every call, carves, the functions table.",
    files: ["kernel/ledger.py", "kernel/guard.py", "kernel/functions.py"] },
  { id: "S3*", name: "Audit", what: "Code checks and a fresh reviewer on a clean copy; spot checks of what children claim.",
    files: ["kernel/audit.py"] },
  { id: "S4", name: "Intelligence", what: "Looks ahead: rework, proposals on events, health signals and diagnosis.",
    files: ["kernel/s4.py", "kernel/health.py", "kernel/diagnosis.py"] },
  { id: "S5", name: "Policy", what: "Holds the goal: the charter, and every proposal and child charter checked against it.",
    files: ["kernel/charter.py", "kernel/s5.py", "kernel/decide.py"] },
];

export function VsmMapCard() {
  return (
    <Card className="pg-vsm" aria-labelledby="pg-vsm-title">
      <div className="pg-vsm-head">
        <h2 id="pg-vsm-title" className="pg-vsm-title">How Sutra works</h2>
        <p className="pg-vsm-desc">
          A task runs as a viable system: a unit that works, coordinates, controls and audits itself, adapts, and keeps to its goal.
          A big task unfolds into child units, each its own viable system.
        </p>
      </div>
      <ol className="pg-vsm-list">
        {VSM_MAP.map((s) => (
          <li key={s.id} className="pg-vsm-row">
            <span className="pg-vsm-id"><STag tag={s.id as Tag} /></span>
            <span className="pg-vsm-body">
              <span className="pg-vsm-name">{s.name}</span>
              <span className="pg-vsm-what">{s.what}</span>
            </span>
            <span className="pg-vsm-files">
              {s.files.map((f) => <a key={f} href={sourceHref(f)} className="ui-mono">{f.replace(/^kernel\//, "")}</a>)}
            </span>
          </li>
        ))}
      </ol>
      <p className="pg-vsm-foot">
        Alarms skip the levels when something is badly wrong (<a href={sourceHref("kernel/alarms.py")} className="ui-mono">alarms.py</a>).
        Every step is an event in one log, which this workbench reads.
      </p>
    </Card>
  );
}

export function ArchitecturePage({ theme }: { theme: string }) {
  const [md, setMd] = useState<string | null>(null);
  const [top, setTop] = useState<Set<string>>(new Set());
  const [err, setErr] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    api.architecture().then((d) => { if (alive) { setMd(d.markdown); setErr(null); } })
      .catch((e) => { if (alive) setErr(e instanceof Error ? e.message : String(e)); });
    api.source("").then((r: SourceEntry) => { if (alive) setTop(new Set((r.entries ?? []).map((e) => e.name))); }).catch(() => {});
    return () => { alive = false; };
  }, [attempt]);

  const segments = useMemo(() => (md ? splitDoc(md) : []), [md]);

  return (
    <Page className="pg-arch">
      <div className="pg-read">
        <PageHeader title="Architecture" description="What runs when you start a run, and which file owns each part."
          actions={<Button size="sm" variant="ghost" href={sourceHref("")} icon={<Icon icon={FileCode2} size={14} />}>Browse source</Button>} />
      </div>
      <div className="pg-read"><VsmMapCard /></div>
      {err && (
        <div className="pg-read">
          <Callout tone="err" title="Couldn’t load docs/architecture.md"
            action={<Button size="sm" onClick={() => { setErr(null); setAttempt(attempt + 1); }}>Retry</Button>}>{err}</Callout>
        </div>
      )}
      {md == null && !err && (
        <div className="pg-read">
          <Loading label="Loading the architecture doc…">
            <div className="pg-arch-skel"><Skeleton width="40%" height={20} /><SkeletonText lines={4} /><Skeleton height={220} /><SkeletonText lines={3} /></div>
          </Loading>
        </div>
      )}
      {md != null && (
        <article className="pg-arch-doc">
          <p className="pg-read pg-arch-src ui-faint">
            Rendered from <a href={sourceHref("docs/architecture.md")} className="ui-mono">docs/architecture.md</a>. Click a box in a diagram to open its source file.
          </p>
          {segments.map((s, i) =>
            s.kind === "mermaid"
              ? <Diagram key={`${i}-${theme}`} id={`arch-${i}`} code={toUiLinks(s.code)} theme={theme} />
              : <DocText key={i} text={s.text} topLevel={top} />,
          )}
        </article>
      )}
    </Page>
  );
}

function DocText({ text, topLevel }: { text: string; topLevel: Set<string> }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Turn inline code that names a repo path (e.g. `kernel/runner.py`) into a source link.
    ref.current?.querySelectorAll("code").forEach((c) => {
      if (c.closest("pre") || c.closest("a")) return;
      const path = linkablePath(c.textContent ?? "", topLevel);
      if (!path) return;
      const a = document.createElement("a");
      a.href = sourceHref(path);
      c.replaceWith(a);
      a.appendChild(c);
    });
  }, [text, topLevel]);
  return <Prose ref={ref} text={text} className="pg-read pg-arch-md" />;
}

function Diagram({ id, code, theme }: { id: string; code: string; theme: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [err, setErr] = useState<string | null>(null);
  const [drawn, setDrawn] = useState(false);
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const mermaid = (await import("mermaid")).default; // loaded only on this page
        // "loose" is needed for click/link hrefs; the diagrams come from our own doc.
        mermaid.initialize({
          startOnLoad: false, securityLevel: "loose", theme: theme === "light" ? "neutral" : "dark",
          // SVG text labels: measured and drawn with the same font, so our page CSS can't clip them.
          htmlLabels: false, flowchart: { htmlLabels: false },
        });
        const { svg, bindFunctions } = await mermaid.render(`${id}-${Date.now()}`, code);
        if (cancelled || !ref.current) return;
        ref.current.innerHTML = svg;
        bindFunctions?.(ref.current);
        setDrawn(true);
      } catch (e) {
        if (!cancelled) setErr(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => { cancelled = true; };
  }, [id, code, theme]);
  return (
    <figure className="pg-diagram">
      {err ? <Callout tone="err" title="Couldn’t draw this diagram">{err}</Callout> : (
        <>
          {!drawn && <Skeleton height={200} />}
          <div ref={ref} className="pg-diagram-svg" />
        </>
      )}
    </figure>
  );
}
