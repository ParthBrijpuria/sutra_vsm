// Theme store: light / dark / system, saved in localStorage["vsm-theme"] (default: dark, the primary theme).
// The *resolved* theme is written to <html data-theme="light|dark">; tokens.css keys on it.
import { useSyncExternalStore } from "react";

export type ThemePref = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

const KEY = "vsm-theme";
const listeners = new Set<() => void>();
const hasWindow = typeof window !== "undefined";

function readPref(): ThemePref {
  try {
    const t = hasWindow ? window.localStorage.getItem(KEY) : null;
    if (t === "light" || t === "dark" || t === "system") return t;
  } catch { /* storage unavailable */ }
  return "dark";
}

function systemDark(): boolean {
  return hasWindow && typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

let pref: ThemePref = readPref();
let snapshot = { pref, resolved: resolve(pref) };

function resolve(p: ThemePref): ResolvedTheme {
  return p === "system" ? (systemDark() ? "dark" : "light") : p;
}

function apply() {
  snapshot = { pref, resolved: resolve(pref) };
  if (typeof document !== "undefined") document.documentElement.dataset.theme = snapshot.resolved;
  listeners.forEach((l) => l());
}

if (hasWindow) {
  apply();
  if (typeof window.matchMedia === "function") {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => { if (pref === "system") apply(); };
    if (mq.addEventListener) mq.addEventListener("change", onChange);
  }
}

export function setThemePref(p: ThemePref) {
  pref = p;
  try { window.localStorage.setItem(KEY, p); } catch { /* ignore */ }
  apply();
}

/** light → dark → system → light (the `T` shortcut). */
export function cycleTheme() {
  setThemePref(pref === "light" ? "dark" : pref === "dark" ? "system" : "light");
}

export function getTheme() {
  return snapshot;
}

const SERVER = { pref: "dark" as ThemePref, resolved: "dark" as ResolvedTheme };

/** `const { pref, resolved } = useTheme();` re-renders on change. */
export function useTheme() {
  return useSyncExternalStore(
    (cb) => { listeners.add(cb); return () => { listeners.delete(cb); }; },
    () => snapshot,
    () => SERVER,
  );
}
