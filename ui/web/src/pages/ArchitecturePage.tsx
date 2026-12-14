import { marked } from "marked";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type SourceEntry } from "../api";
import { linkablePath, sourceHref, splitDoc, toUiLinks } from "../lib/architecture";

/** Renders docs/architecture.md: markdown as text, ```mermaid blocks as diagrams.
 *  Every diagram box links to its source file (opened in the read-only source viewer). */
export function ArchitecturePage({ theme }: { theme: string }) {
  const [md, setMd] = useState<string | null>(null);
  const [top, setTop] = useState<Set<string>>(new Set());
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.architecture().then((d) => setMd(d.markdown)).catch((e) => setErr(String(e)));
    api.source("").then((r: SourceEntry) => setTop(new Set((r.entries ?? []).map((e) => e.name)))).catch(() => {});
  }, []);

  const segments = useMemo(() => (md ? splitDoc(md) : []), [md]);

  if (err) return <div className="page"><p className="error">{err}</p></div>;
  if (!md) return <div className="page muted">Loading…</div>;
  return (
    <div className="page arch">
      <p className="muted arch-src">
        Rendered from <a href={sourceHref("docs/architecture.md")}>docs/architecture.md</a>. Click a box to open its source file.
      </p>
      {segments.map((s, i) =>
        s.kind === "mermaid"
          ? <Diagram key={`${i}-${theme}`} id={`arch-${i}`} code={toUiLinks(s.code)} theme={theme} />
          : <Markdown key={i} text={s.text} topLevel={top} />,
      )}
    </div>
  );
}

function Markdown({ text, topLevel }: { text: string; topLevel: Set<string> }) {
  const ref = useRef<HTMLDivElement>(null);
  const html = useMemo(() => marked.parse(text, { async: false }) as string, [text]);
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
  }, [html, topLevel]);
  // The markdown is our own repo file (docs/architecture.md), not user input.
  return <div ref={ref} className="md" dangerouslySetInnerHTML={{ __html: html }} />;
}

function Diagram({ id, code, theme }: { id: string; code: string; theme: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const mermaid = (await import("mermaid")).default; // loaded only on this page
        // "loose" is needed for click/link hrefs; the diagrams come from our own doc.
        mermaid.initialize({
          startOnLoad: false, securityLevel: "loose", theme: theme === "light" ? "default" : "dark",
          // SVG text labels: measured and drawn with the same font, so our page CSS can't clip them.
          htmlLabels: false, flowchart: { htmlLabels: false },
        });
        const { svg, bindFunctions } = await mermaid.render(`${id}-${Date.now()}`, code);
        if (cancelled || !ref.current) return;
        ref.current.innerHTML = svg;
        bindFunctions?.(ref.current);
      } catch (e) {
        if (!cancelled) setErr(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => { cancelled = true; };
  }, [id, code, theme]);
  return (
    <div className="diagram">
      {err ? <pre className="error">{err}</pre> : <div ref={ref} className="muted">Drawing diagram…</div>}
    </div>
  );
}
