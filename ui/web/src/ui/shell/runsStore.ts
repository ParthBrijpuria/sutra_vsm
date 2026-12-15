// The run list the shell shows (sidebar groups and the attention bell): one shared poll of
// api.runs() while anything is subscribed. Every 5s, paused while the tab is hidden, and refreshed
// on navigation so a run you just started shows at once. No new endpoint.
import { useSyncExternalStore } from "react";
import { api, type RunRow } from "../../api";

const POLL_MS = 5_000;

let rows: RunRow[] | null = null;
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setInterval> | null = null;

function emit() {
  listeners.forEach((l) => l());
}

/** Fetch the list now (also used after navigation). Errors keep the last good list. */
export function refreshRuns() {
  if (typeof document !== "undefined" && document.hidden) return;
  api.runs().then((r) => { rows = r; emit(); }).catch(() => {});
}

function start() {
  refreshRuns();
  timer = setInterval(refreshRuns, POLL_MS);
  window.addEventListener("hashchange", refreshRuns);
}

function stop() {
  if (timer) clearInterval(timer);
  timer = null;
  window.removeEventListener("hashchange", refreshRuns);
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  if (listeners.size === 1) start();
  return () => {
    listeners.delete(cb);
    if (listeners.size === 0) stop();
  };
}

/** Every run row, newest first; null until the first load. */
export function useRunRows(): RunRow[] | null {
  return useSyncExternalStore(subscribe, () => rows, () => null);
}
