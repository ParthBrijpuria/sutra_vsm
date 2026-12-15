// Lazy views that survive a UI rebuild. `vsm ui` rebuilds dist/ when sources change; a tab opened before
// that asked for chunk/CSS files that were briefly missing, React.lazy cached the failed import, and the
// Timeline canvas / Organisation graph stayed broken ("Unable to preload CSS for /assets/RunCanvas-….css").
// Now: a failed chunk load is retried once, then the page reloads once (never in a loop).
import { lazy, type ComponentType } from "react";

const RELOAD_KEY = "sutra-chunk-reload-at";
const RELOAD_GAP_MS = 30_000;

export function isChunkError(e: unknown): boolean {
  const msg = String((e as { message?: string })?.message ?? e);
  return /preload CSS|Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|ChunkLoadError|Loading chunk/i.test(msg);
}

/** Reload the page at most once per 30 s, so a real outage shows the error instead of looping. */
export function reloadOnce(store: Pick<Storage, "getItem" | "setItem"> = sessionStorage, now = Date.now(),
                           reload: () => void = () => window.location.reload()): boolean {
  const last = Number(store.getItem(RELOAD_KEY) || 0);
  if (now - last < RELOAD_GAP_MS) return false;
  store.setItem(RELOAD_KEY, String(now));
  reload();
  return true;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Like React.lazy, but a chunk that failed to load (a rebuild, a restart) is fetched again, then the page reloads. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- the same bound React.lazy uses
export function lazyRetry<T extends ComponentType<any>>(load: () => Promise<{ default: T }>, retryMs = 800) {
  return lazy<T>(async () => {
    try {
      return await load();
    } catch (e) {
      if (!isChunkError(e)) throw e;
      await sleep(retryMs);
      try {
        return await load();
      } catch (e2) {
        if (isChunkError(e2)) reloadOnce();
        throw e2;
      }
    }
  });
}

/** Vite's own signal for a failed preload (CSS or JS) of a lazy chunk: reload once instead of rendering broken. */
export function installPreloadRecovery(target: Pick<Window, "addEventListener"> = window): void {
  target.addEventListener("vite:preloadError", (ev: Event) => {
    if (reloadOnce()) ev.preventDefault();
  });
}
