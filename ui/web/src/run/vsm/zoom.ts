// The zoom state machine (pure). The view shows one level = one unit; `path` is the root→current
// chain. A single click selects an S1; a double click, the "Zoom in" button or wheel/pinch past a
// threshold enters a child unit; the button, Esc or a breadcrumb leaves. The current unit lives in
// the URL query (?unit=<unit_id>, nothing for the root) so a link opens that level.
import { pathTo } from "./model";
import type { VsmModel } from "./types";

export interface ZoomState {
  /** Root first; the last id is the level on screen. */
  path: string[];
  /** The selected S1 item key on the current level. */
  selected: string | null;
  /** The level change being animated, if any. */
  anim: null | { kind: "in" | "out"; from: string; to: string };
}

export type ZoomAction =
  | { type: "select"; key: string | null }
  | { type: "enter"; unit?: string }
  | { type: "exit" }
  | { type: "esc" }
  | { type: "jump"; unit: string }
  | { type: "sync"; unit: string | null }
  | { type: "done" };

export const initialZoom = (rootId: string | null): ZoomState => ({ path: rootId ? [rootId] : [], selected: null, anim: null });

export const current = (s: ZoomState): string | null => s.path[s.path.length - 1] ?? null;

/** Child units of the current level that can be entered (selected item key = child unit id). */
function enterable(model: VsmModel, s: ZoomState, unit: string | null | undefined): string | null {
  const cur = current(s);
  if (!cur || !unit) return null;
  const u = model.units.get(cur);
  const item = u?.s1.find((i) => i.key === unit || i.unitId === unit);
  return item?.kind === "unit" && item.unitId ? item.unitId : null;
}

export function zoomReducer(model: VsmModel) {
  return (s: ZoomState, a: ZoomAction): ZoomState => {
    // Before the root appears (an empty run), everything waits for it.
    if (!s.path.length && model.rootId) s = initialZoom(model.rootId);
    switch (a.type) {
      case "select":
        return { ...s, selected: a.key };
      case "enter": {
        if (s.anim) return s;
        const id = enterable(model, s, a.unit ?? s.selected);
        if (!id) return s;
        return { path: [...s.path, id], selected: null, anim: { kind: "in", from: current(s)!, to: id } };
      }
      case "exit": {
        if (s.anim || s.path.length <= 1) return s;
        const from = current(s)!;
        const path = s.path.slice(0, -1);
        return { path, selected: from, anim: { kind: "out", from, to: path[path.length - 1] } };
      }
      case "esc":
        // Esc clears a selection first, then zooms out one level.
        if (s.selected && !s.anim) return { ...s, selected: null };
        return zoomReducer(model)(s, { type: "exit" });
      case "jump": {
        const path = pathTo(model, a.unit);
        if (!path.length || path.join() === s.path.join()) return s;
        const from = current(s);
        // One level up or down animates; a longer jump just switches.
        const anim = from && path.length === s.path.length - 1 && s.path.slice(0, -1).join() === path.join()
          ? { kind: "out" as const, from, to: a.unit }
          : from && path.length === s.path.length + 1 && path.slice(0, -1).join() === s.path.join()
            ? { kind: "in" as const, from, to: a.unit }
            : null;
        return { path, selected: anim?.kind === "out" ? from : null, anim };
      }
      case "sync": {
        // The URL changed (a link, back/forward): follow it without animating.
        const target = a.unit ?? model.rootId;
        const path = pathTo(model, target);
        if (!path.length) return s.path.length ? s : initialZoom(model.rootId);
        if (path.join() === s.path.join()) return s;
        return { path, selected: null, anim: null };
      }
      case "done":
        return s.anim ? { ...s, anim: null } : s;
    }
  };
}

/** The ?unit= value for a state: nothing at the root. */
export function unitParam(s: ZoomState, model: VsmModel): string | null {
  const cur = current(s);
  return !cur || cur === model.rootId ? null : cur;
}

/** "Run › root › c2 › c2.1": one crumb per level; ids are shown relative to the root. */
export function breadcrumbs(model: VsmModel, s: ZoomState): { id: string; label: string; title: string }[] {
  const root = model.rootId;
  return s.path.map((id) => {
    const u = model.units.get(id);
    const label = id === root ? "root" : root && id.startsWith(root + ".") ? id.slice(root.length + 1) : id;
    return { id, label, title: u?.title ?? label };
  });
}
