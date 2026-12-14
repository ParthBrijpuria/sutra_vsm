import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Toaster } from "../Toast";
import { CommandPalette } from "./CommandPalette";
import { SHELL_EVENTS } from "./events";
import { ShortcutsSheet, useGlobalShortcuts } from "./shortcuts";
import { TopBar, type NavItem } from "./TopBar";

/** App frame: top bar, main content, ⌘K palette, `?` shortcuts sheet and the toast stack.
 *  No left sidebar (v1's run history lives in the Runs page and the palette). */
export function AppShell({ nav, active, children }: { nav: NavItem[]; active: string | null; children: ReactNode }) {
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
      <TopBar nav={nav} active={active} onSearch={() => setPalette(true)} />
      <main id="main" className="sh-main" tabIndex={-1}>{children}</main>
      <CommandPalette open={palette} onClose={closePalette} onShortcuts={showKeys} />
      <ShortcutsSheet open={keys} onClose={() => setKeys(false)} />
      <Toaster />
    </div>
  );
}
