import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Toaster } from "../Toast";
import { CommandPalette } from "./CommandPalette";
import { SHELL_EVENTS } from "./events";
import { ShortcutsSheet, useGlobalShortcuts } from "./shortcuts";
import { RunSidebar } from "./RunSidebar";
import { useRunRows } from "./runsStore";
import { TopBar, type NavItem } from "./TopBar";

/** App frame (DESIGN.md §2, Shell): on wide screens the run sidebar (runs by state, page icons) on
 *  the left; the top bar (⌘K, alarms, theme) and the page on the right. Under 1024px the sidebar
 *  moves into the top bar's menu sheet. Also hosts the ⌘K palette, the `?` sheet and the toasts. */
export function AppShell({ nav, active, runId, children }: {
  nav: NavItem[];
  /** The open page's nav id (a run page counts as "runs"). */
  active: string | null;
  /** The open run, highlighted in the sidebar. */
  runId?: string | null;
  children: ReactNode;
}) {
  const runs = useRunRows();
  const [palette, setPalette] = useState(false);
  const [keys, setKeys] = useState(false);
  const togglePalette = useCallback(() => setPalette((p) => !p), []);
  const closePalette = useCallback(() => setPalette(false), []);
  const showKeys = useCallback(() => setKeys(true), []);
  useGlobalShortcuts({ onPalette: togglePalette, onShortcuts: showKeys });

  useEffect(() => {
    const p = () => setPalette(true);
    const k = () => setKeys(true);
    window.addEventListener(SHELL_EVENTS.openPalette, p);
    window.addEventListener(SHELL_EVENTS.openShortcuts, k);
    return () => { window.removeEventListener(SHELL_EVENTS.openPalette, p); window.removeEventListener(SHELL_EVENTS.openShortcuts, k); };
  }, []);

  return (
    <div className="sh-root">
      <a href="#main" className="sh-skip" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>Skip to content</a>
      <aside className="sh-sidebar" aria-label="Sidebar">
        <RunSidebar rows={runs} nav={nav} activePage={active} activeRunId={runId} />
      </aside>
      <div className="sh-col">
        <TopBar nav={nav} active={active} runId={runId} runs={runs} onSearch={() => setPalette(true)} />
        <main id="main" className="sh-main" tabIndex={-1}>{children}</main>
      </div>
      <CommandPalette open={palette} onClose={closePalette} onShortcuts={showKeys} />
      <ShortcutsSheet open={keys} onClose={() => setKeys(false)} />
      <Toaster />
    </div>
  );
}
