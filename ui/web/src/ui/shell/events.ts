// Small shell-wide stores and events (no React context needed).
import { useSyncExternalStore } from "react";
import type { RunTab } from "../../lib/router";

/** The run page currently shown, so the palette ("Run tabs") and the 1–7 shortcuts know its tabs.
 *  src/run/RunPage.tsx sets it; it is cleared on unmount. */
export interface ActiveRun {
  id: string;
  title: string;
  tabs: { id: RunTab; label: string; href: string }[];
}

let active: ActiveRun | null = null;
const listeners = new Set<() => void>();

export function setActiveRun(r: ActiveRun | null) {
  active = r;
  listeners.forEach((l) => l());
}

export function getActiveRun() {
  return active;
}

export function useActiveRun(): ActiveRun | null {
  return useSyncExternalStore(
    (cb) => { listeners.add(cb); return () => { listeners.delete(cb); }; },
    () => active,
    () => null,
  );
}

/** Window events the shell emits / listens to. */
export const SHELL_EVENTS = {
  /** Open the ⌘K palette: window.dispatchEvent(new Event(SHELL_EVENTS.openPalette)). */
  openPalette: "vsm:open-palette",
  /** Open the "?" shortcuts sheet. */
  openShortcuts: "vsm:open-shortcuts",
  /** `[` / `]` pressed: CustomEvent<{ delta: -1 | 1 }>. The unit inspector (part C) listens and
   *  selects the previous / next unit. */
  unitStep: "vsm:unit-step",
} as const;

export function openCommandPalette() {
  window.dispatchEvent(new Event(SHELL_EVENTS.openPalette));
}

export function openShortcuts() {
  window.dispatchEvent(new Event(SHELL_EVENTS.openShortcuts));
}

/** Subscribe to `[` / `]` from the inspector: `useEffect(() => onUnitStep(d => …), [])`. */
export function onUnitStep(fn: (delta: -1 | 1) => void): () => void {
  const h = (e: Event) => fn((e as CustomEvent<{ delta: -1 | 1 }>).detail.delta);
  window.addEventListener(SHELL_EVENTS.unitStep, h);
  return () => window.removeEventListener(SHELL_EVENTS.unitStep, h);
}
