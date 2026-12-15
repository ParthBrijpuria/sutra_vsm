// Pure Timeline-tab logic: filters (all kept in the URL query) and unit labels. No React.
import type { VsmEvent } from "../../api";
import { buildRows, type Row } from "../../lib/timeline";
import { eventKind, eventSummary, type EventKind } from "./events";

export interface TimelineFilters {
  q: string;
  unit: string | null;
  kind: EventKind | null;
  meaningful: boolean;
}

export function filtersFromQuery(query: URLSearchParams): TimelineFilters {
  return {
    q: query.get("q") ?? "",
    unit: query.get("unit") || null,
    kind: (query.get("kind") as EventKind | null) || null,
    meaningful: query.get("meaningful") !== "0",
  };
}

export function searchText(row: Row): string {
  const ev = row.ev;
  const cmd = ev.type === "tool_call" ? String(ev.data?.input?.command ?? ev.data?.input?.file_path ?? "") : "";
  return [ev.type, ev.unit_id, ev.task_id, ev.summary, eventSummary(ev), cmd].filter(Boolean).join(" ").toLowerCase();
}

/** Rows after filters, plus how many more the "meaningful only" switch hides. */
export function filterRows(events: VsmEvent[], f: TimelineFilters): { rows: Row[]; hidden: number; total: number } {
  const match = (r: Row) =>
    (!f.unit || r.ev.unit_id === f.unit) &&
    (!f.kind || eventKind(r.ev) === f.kind) &&
    (!f.q || searchText(r).includes(f.q.toLowerCase()));
  const all = buildRows(events, true);
  const shown = f.meaningful ? buildRows(events, false) : all;
  const rows = shown.filter(match);
  const hidden = f.meaningful ? all.filter(match).length - rows.length : 0;
  return { rows, hidden, total: all.length };
}

export interface UnitOption { id: string; label: string; depth: number }

/** Units in first-appearance order, labelled with their title (from unit_created) when known. */
export function unitOptions(events: VsmEvent[]): UnitOption[] {
  const titles = new Map<string, string>();
  const depth = new Map<string, number>();
  for (const e of events) {
    if (e.type === "unit_created" && e.data?.unit_id) {
      titles.set(e.data.unit_id, String(e.data.title ?? ""));
      if (typeof e.data.depth === "number") depth.set(e.data.unit_id, e.data.depth);
    }
  }
  const seen: UnitOption[] = [];
  const ids = new Set<string>();
  for (const e of events) {
    const u = e.unit_id;
    if (!u || ids.has(u)) continue;
    ids.add(u);
    const parts = u.split(".");
    const short = parts.length > 1 ? parts.slice(1).join(".") : "root";
    const title = titles.get(u);
    seen.push({ id: u, label: title ? `${short} · ${title.length > 48 ? title.slice(0, 47) + "…" : title}` : short, depth: depth.get(u) ?? parts.length - 1 });
  }
  return seen;
}
