// Helpers for the Architecture page. The page renders docs/architecture.md itself, so the
// doc stays the single source of truth for the diagrams.

export type Segment = { kind: "md"; text: string } | { kind: "mermaid"; code: string };

/** Split markdown into plain-markdown parts and ```mermaid blocks, in order. */
export function splitDoc(md: string): Segment[] {
  const out: Segment[] = [];
  const re = /^```mermaid[^\n]*\n([\s\S]*?)^```[ \t]*$/gm;
  let last = 0;
  for (let m = re.exec(md); m; m = re.exec(md)) {
    if (m.index > last) out.push({ kind: "md", text: md.slice(last, m.index) });
    out.push({ kind: "mermaid", code: m[1] });
    last = m.index + m[0].length;
  }
  if (last < md.length) out.push({ kind: "md", text: md.slice(last) });
  return out.filter((s) => s.kind === "mermaid" || s.text.trim());
}

/** The doc links boxes to repo files as "../path" (relative to docs/). In the UI they open
 *  the read-only source viewer instead. */
export function toUiLinks(code: string): string {
  return code
    .replace(/(\bhref\s+")\.\.\/([^"]*)"/g, (_m, pre, path) => `${pre}${sourceHref(path)}"`)
    .replace(/(@\s*)\.\.\/(\S+)/g, (_m, pre, path) => `${pre}${sourceHref(path)}`);
}

export function sourceHref(path: string): string {
  return `#/source/${path.replace(/^\/+/, "")}`;
}

/** If inline code like `kernel/runner.py` or `tasks/` names a repo path, return it. */
export function linkablePath(text: string, topLevel: Set<string>): string | null {
  const t = text.trim();
  if (!t || /[\s<>%\\*]/.test(t)) return null;
  const first = t.replace(/^\.\//, "").split("/")[0];
  if (!topLevel.has(first)) return null;
  return t.replace(/^\.\//, "").replace(/\/+$/, "");
}
