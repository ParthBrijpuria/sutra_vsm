// Source highlighting for charters: which parts of the user's words a done check quotes.
// Pure (no React). Moved out of v1 components/UnitView.tsx so v1 and the v2 run tabs share it.
import type { SourceItem } from "../api";

export interface SourcePart {
  text: string;
  /** Ids of the checks that quote this part (empty = not quoted). */
  ids: string[];
}

/** Split `text` at every quote boundary, so overlapping quotes keep all their check ids. */
export function sourceParts(text: string, checks: SourceItem[]): SourcePart[] {
  const spans = checks.flatMap(({ source, id }) => {
    if (!source) return [];
    const matches: { start: number; end: number; id?: string }[] = [];
    for (let i = text.indexOf(source); i >= 0; i = text.indexOf(source, i + source.length))
      matches.push({ start: i, end: i + source.length, id });
    return matches;
  });
  const points = [...new Set([0, text.length, ...spans.flatMap((s) => [s.start, s.end])])].sort((a, b) => a - b);
  return points.slice(0, -1).map((p, i) => ({
    text: text.slice(p, points[i + 1]),
    ids: spans.filter((s) => s.start <= p && s.end > p).map((s) => s.id ?? ""),
  }));
}
