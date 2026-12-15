import { marked } from "marked";
import { forwardRef, useMemo } from "react";

/** Renders repo markdown (task prompts, notes, docs/architecture.md) as readable prose.
 *  Only our own repo files go through here, never user input. */
export const Prose = forwardRef<HTMLDivElement, { text: string; className?: string }>(function Prose({ text, className }, ref) {
  const html = useMemo(() => marked.parse(text, { async: false }) as string, [text]);
  return <div ref={ref} className={"pg-prose" + (className ? ` ${className}` : "")} dangerouslySetInnerHTML={{ __html: html }} />;
});

/** Plain-text excerpt of markdown: no headings, code fences or emphasis marks. */
export function excerpt(md: string, max = 180): string {
  const text = md
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^#+\s.*$/gm, " ")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[`*_>#|]/g, "")
    .replace(/\s+/g, " ")
    .trim();
  return text.length > max ? text.slice(0, max).replace(/\s+\S*$/, "") + "…" : text;
}
