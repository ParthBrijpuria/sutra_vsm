import { useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import { Icon } from "./Icon";
import { copyText } from "./Atoms";
import { toast } from "./Toast";

/** Mono code on --bg-subtle with optional line numbers and a copy button. */
export function CodeBlock({ code, lineNumbers = true, maxHeight = 420, wrap, title, copy = true, className }: {
  code: string;
  lineNumbers?: boolean;
  maxHeight?: number | string;
  /** Soft-wrap long lines instead of scrolling horizontally. */
  wrap?: boolean;
  /** Small header (file name, language). */
  title?: ReactNode;
  copy?: boolean;
  className?: string;
}) {
  const lines = code.replace(/\n$/, "").split(/\r?\n/);
  return (
    <div className={"ui-code" + (className ? ` ${className}` : "")}>
      {(title != null || copy) && (
        <div className="ui-code-head">
          <span className="ui-code-title">{title}</span>
          {copy && <CopyButton text={code} />}
        </div>
      )}
      <pre className={"ui-code-pre" + (wrap ? " is-wrap" : "")} style={{ maxHeight }}>
        <code>
          {lines.map((l, i) => (
            <span className="ui-code-line" key={i}>
              {lineNumbers && <span className="ui-code-ln" aria-hidden>{i + 1}</span>}
              <span className="ui-code-text">{l || " "}</span>
            </span>
          ))}
        </code>
      </pre>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="ui-code-copy"
      aria-label={done ? "Copied" : "Copy code"}
      onClick={() => copyText(text).then(() => { setDone(true); toast({ title: "Copied to clipboard", tone: "ok" }); setTimeout(() => setDone(false), 1500); })}
    >
      <Icon icon={done ? Check : Copy} size={14} />
    </button>
  );
}

export type DiffLine = { kind: "add" | "del" | "ctx" | "hunk"; text: string; old?: number; new?: number };

/** Parse unified diff text into lines (keeps hunk headers; numbers lines from @@ headers). */
export function parseUnifiedDiff(diff: string): DiffLine[] {
  const out: DiffLine[] = [];
  let o = 0, n = 0;
  for (const raw of diff.replace(/\n$/, "").split(/\r?\n/)) {
    const h = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(raw);
    if (h) { o = +h[1]; n = +h[2]; out.push({ kind: "hunk", text: raw }); continue; }
    if (raw.startsWith("+++") || raw.startsWith("---") || raw.startsWith("diff ") || raw.startsWith("index ")) { out.push({ kind: "hunk", text: raw }); continue; }
    if (raw.startsWith("+")) out.push({ kind: "add", text: raw.slice(1), new: n++ });
    else if (raw.startsWith("-")) out.push({ kind: "del", text: raw.slice(1), old: o++ });
    else out.push({ kind: "ctx", text: raw.startsWith(" ") ? raw.slice(1) : raw, old: o++, new: n++ });
  }
  return out;
}

/** Mono diff with add/del tints and line numbers. Give a unified `diff`, or `before`/`after`
 *  strings (rendered like the v1 edit view: removed lines, then added lines). */
export function DiffView({ diff, before, after, title, maxHeight = 420, className }: {
  diff?: string;
  before?: string;
  after?: string;
  title?: ReactNode;
  maxHeight?: number | string;
  className?: string;
}) {
  const lines: DiffLine[] = diff != null
    ? parseUnifiedDiff(diff)
    : [
        ...(before ? before.replace(/\n$/, "").split(/\r?\n/).map((text, i) => ({ kind: "del" as const, text, old: i + 1 })) : []),
        ...(after ? after.replace(/\n$/, "").split(/\r?\n/).map((text, i) => ({ kind: "add" as const, text, new: i + 1 })) : []),
      ];
  const adds = lines.filter((l) => l.kind === "add").length;
  const dels = lines.filter((l) => l.kind === "del").length;
  return (
    <div className={"ui-code ui-diff" + (className ? ` ${className}` : "")}>
      <div className="ui-code-head">
        <span className="ui-code-title">{title}</span>
        <span className="ui-mono ui-diff-stat"><span className="ui-diff-plus">+{adds}</span> <span className="ui-diff-minus">−{dels}</span></span>
      </div>
      <pre className="ui-code-pre" style={{ maxHeight }}>
        <code>
          {lines.map((l, i) => (
            <span key={i} className={`ui-code-line ui-diff-${l.kind}`}>
              <span className="ui-code-ln" aria-hidden>{l.old ?? ""}</span>
              <span className="ui-code-ln" aria-hidden>{l.new ?? ""}</span>
              <span className="ui-diff-sign" aria-hidden>{l.kind === "add" ? "+" : l.kind === "del" ? "−" : " "}</span>
              <span className="ui-code-text">
                {l.kind === "add" && <span className="sr-only">added: </span>}
                {l.kind === "del" && <span className="sr-only">removed: </span>}
                {l.text || " "}
              </span>
            </span>
          ))}
        </code>
      </pre>
    </div>
  );
}
