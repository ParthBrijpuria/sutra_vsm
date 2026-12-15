// Tiny hash router (no dependency). ui/DESIGN.md §3.
//
//   #/                         Overview
//   #/runs?status=done         Runs (filters live in the hash query)
//   #/runs/<id>[/<tab>]        Run page; tab ∈ RUN_TABS (no tab = VSM, the first). Legacy v1 tabs still work:
//                              unit → overview, canvas → timeline with ?view=canvas
//   #/tasks  #/architecture  #/source/<path>  #/styleguide
//   #/new[/<task>]             New run page (a fresh start, like a new chat)
//
// Query params live inside the hash, after the path: `#/runs?status=done&mode=unfold`.
// Read them with useQuery() / getQuery(), write them with setQuery() (keeps the path).
import { useEffect, useState } from "react";

export const RUN_TABS = ["vsm", "overview", "organisation", "timeline", "decisions", "regulation", "deliverable", "raw"] as const;
export type RunTab = (typeof RUN_TABS)[number];

export const RUN_TAB_LABELS: Record<RunTab, string> = {
  vsm: "VSM",
  overview: "Overview",
  organisation: "Organisation",
  timeline: "Timeline",
  decisions: "Decisions",
  regulation: "Regulation",
  deliverable: "Deliverable",
  raw: "Raw",
};

/** v1 tab names → v2 tab (+ query params to add). */
export const LEGACY_RUN_TABS: Record<string, { tab: RunTab; query?: Record<string, string> }> = {
  unit: { tab: "overview" },
  canvas: { tab: "timeline", query: { view: "canvas" } },
  organization: { tab: "organisation" },
};

export type Route =
  | { name: "overview" }
  | { name: "runs" }
  | { name: "run"; id: string; tab: RunTab | null; rawTab?: string }
  | { name: "tasks" }
  | { name: "architecture" }
  | { name: "source"; path: string }
  | { name: "styleguide" }
  | { name: "new"; task?: string }
  | { name: "notfound"; path: string };

export interface Location {
  /** Path segments, without the query: "#/runs/abc/timeline?x=1" → ["runs","abc","timeline"]. */
  segments: string[];
  /** Hash query params (legacy tabs add theirs, e.g. canvas → view=canvas). */
  query: URLSearchParams;
  route: Route;
  /** The raw hash, e.g. "#/runs?status=done". */
  hash: string;
}

export function currentHash(): string {
  return typeof window === "undefined" ? "#/" : window.location.hash || "#/";
}

/** Resolve a tab segment (v2 name, legacy v1 name, or unknown → null = default tab). */
export function resolveRunTab(tab: string | undefined | null): { tab: RunTab | null; query?: Record<string, string> } {
  if (!tab) return { tab: null };
  if ((RUN_TABS as readonly string[]).includes(tab)) return { tab: tab as RunTab };
  return LEGACY_RUN_TABS[tab] ?? { tab: null };
}

export function parseHash(hash: string): Location {
  const raw = hash.replace(/^#\/?/, "");
  const qi = raw.indexOf("?");
  const pathPart = qi >= 0 ? raw.slice(0, qi) : raw;
  const query = new URLSearchParams(qi >= 0 ? raw.slice(qi + 1) : "");
  const segments = pathPart.split("/").filter(Boolean);
  const [s0, s1, s2] = segments;
  let route: Route;
  if (!s0 || s0 === "overview") route = { name: "overview" };
  else if (s0 === "runs" && s1) {
    const r = resolveRunTab(s2);
    for (const [k, v] of Object.entries(r.query ?? {})) if (!query.has(k)) query.set(k, v);
    route = { name: "run", id: decodeURIComponent(s1), tab: r.tab, rawTab: s2 };
  } else if (s0 === "runs") route = { name: "runs" };
  else if (s0 === "tasks") route = { name: "tasks" };
  else if (s0 === "architecture") route = { name: "architecture" };
  else if (s0 === "source") route = { name: "source", path: segments.slice(1).map(decodeURIComponent).join("/") };
  else if (s0 === "styleguide") route = { name: "styleguide" };
  else if (s0 === "new") route = { name: "new", task: s1 ? decodeURIComponent(s1) : undefined };
  else route = { name: "notfound", path: pathPart };
  return { segments, query, route, hash: hash || "#/" };
}

// Fired after setQuery(..., {replace:true}) since history.replaceState doesn't fire hashchange.
const CHANGE = "vsm:hashchange";

function subscribe(on: () => void) {
  window.addEventListener("hashchange", on);
  window.addEventListener(CHANGE, on);
  return () => { window.removeEventListener("hashchange", on); window.removeEventListener(CHANGE, on); };
}

function useCurrentHash(): string {
  const [hash, setHash] = useState(currentHash());
  useEffect(() => {
    const on = () => setHash(currentHash());
    on();
    return subscribe(on);
  }, []);
  return hash;
}

/** Parsed location; re-renders on navigation. */
export function useRoute(): Location {
  return parseHash(useCurrentHash());
}

/** v1 API, kept: the path segments of the hash (query stripped). */
export function useHash(): string[] {
  return parseHash(useCurrentHash()).segments;
}

/** Navigate. `go("/runs/abc/timeline")`, `go("/runs", { status: "done" })`. */
export function go(path: string, query?: Record<string, string | number | null | undefined>) {
  window.location.hash = href(path, query).slice(1);
}

/** Build a hash href: href("/runs", { status: "done" }) → "#/runs?status=done". Empty values are dropped. */
export function href(path: string, query?: Record<string, string | number | null | undefined>): string {
  const p = path.replace(/^#/, "");
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) if (v != null && v !== "") qs.set(k, String(v));
  const s = qs.toString();
  return "#" + (p.startsWith("/") ? p : "/" + p) + (s ? "?" + s : "");
}

/** href for a run page tab: runHref("abc", "timeline", { view: "canvas" }). */
export function runHref(id: string, tab?: RunTab | null, query?: Record<string, string | number | null | undefined>) {
  return href(`/runs/${encodeURIComponent(id)}${tab ? "/" + tab : ""}`, query);
}

/** Current hash query params. */
export function getQuery(): URLSearchParams {
  return parseHash(currentHash()).query;
}

/** Merge `updates` into the hash query, keeping the path. null/"" removes a key.
 *  `replace: true` (default) doesn't add a history entry (good for typing in a filter). */
export function setQuery(updates: Record<string, string | number | null | undefined>, opts: { replace?: boolean } = {}) {
  const loc = parseHash(currentHash());
  const raw = currentHash().replace(/^#\/?/, "");
  const path = "/" + (raw.includes("?") ? raw.slice(0, raw.indexOf("?")) : raw);
  const merged: Record<string, string | null | undefined> = Object.fromEntries(loc.query.entries());
  for (const [k, v] of Object.entries(updates)) merged[k] = v == null || v === "" ? null : String(v);
  const next = href(path, merged);
  if (next === currentHash()) return;
  if (opts.replace ?? true) {
    window.history.replaceState(window.history.state, "", next);
    window.dispatchEvent(new Event(CHANGE));
  } else {
    window.location.hash = next.slice(1);
  }
}

/** `const [query, set] = useQuery();  query.get("status");  set({ status: "done" })`. */
export function useQuery(): [URLSearchParams, typeof setQuery] {
  return [useRoute().query, setQuery];
}
