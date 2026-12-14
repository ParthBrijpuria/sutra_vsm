import { useEffect, useRef } from "react";
import { go } from "../../lib/router";
import { Kbd } from "../Kbd";
import { Sheet } from "../Dialog";
import { cycleTheme, getTheme } from "../theme";
import { toast } from "../Toast";
import { getActiveRun, SHELL_EVENTS } from "./events";

/** The keyboard map (DESIGN.md §5). The `?` sheet renders this list. */
export const SHORTCUTS: { keys: string[][]; label: string; group: string }[] = [
  { group: "General", keys: [["Mod", "K"]], label: "Open command palette" },
  { group: "General", keys: [["N"]], label: "New run" },
  { group: "General", keys: [["T"]], label: "Switch theme (light → dark → system)" },
  { group: "General", keys: [["?"]], label: "Show keyboard shortcuts" },
  { group: "General", keys: [["Esc"]], label: "Close dialog, sheet or palette" },
  { group: "Go to", keys: [["G", "O"]], label: "Overview" },
  { group: "Go to", keys: [["G", "R"]], label: "Runs" },
  { group: "Go to", keys: [["G", "T"]], label: "Tasks" },
  { group: "Run page", keys: [["1"], ["7"]], label: "Switch run tab (1–7)" },
  { group: "Run page", keys: [["["], ["]"]], label: "Previous / next unit in the inspector" },
];

function isEditable(el: EventTarget | null): boolean {
  const t = el as HTMLElement | null;
  if (!t || !t.tagName) return false;
  const tag = t.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || t.isContentEditable;
}

/** Global shortcuts. Plain keys are ignored while typing or while a dialog/sheet is open;
 *  Mod+K always works. */
export function useGlobalShortcuts({ onPalette, onShortcuts }: { onPalette: () => void; onShortcuts: () => void }) {
  const gAt = useRef(0);
  const cb = useRef({ onPalette, onShortcuts });
  cb.current = { onPalette, onShortcuts };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        cb.current.onPalette();
        return;
      }
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || isEditable(e.target)) return;
      if (document.querySelector(".ui-overlay")) return;
      const k = e.key;
      const now = Date.now();
      if (now - gAt.current < 1200) {
        gAt.current = 0;
        const dest = { o: "/", r: "/runs", t: "/tasks" }[k.toLowerCase()];
        if (dest) { e.preventDefault(); go(dest); }
        return;
      }
      if (k === "g" || k === "G") { gAt.current = now; return; }
      if (k === "n" || k === "N") { e.preventDefault(); go("/new"); return; }
      if (k === "t" || k === "T") {
        e.preventDefault();
        cycleTheme();
        const p = getTheme().pref;
        toast(`Theme: ${p === "system" ? "System" : p === "dark" ? "Dark" : "Light"}`);
        return;
      }
      if (k === "?") { e.preventDefault(); cb.current.onShortcuts(); return; }
      if (/^[1-7]$/.test(k)) {
        const run = getActiveRun();
        const tab = run?.tabs[Number(k) - 1];
        if (tab) { e.preventDefault(); window.location.hash = tab.href.slice(1); }
        return;
      }
      if (k === "[" || k === "]") {
        if (!getActiveRun()) return;
        e.preventDefault();
        window.dispatchEvent(new CustomEvent(SHELL_EVENTS.unitStep, { detail: { delta: k === "[" ? -1 : 1 } }));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

/** The `?` sheet listing every shortcut. */
export function ShortcutsSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const groups = [...new Set(SHORTCUTS.map((s) => s.group))];
  return (
    <Sheet open={open} onClose={onClose} title="Keyboard shortcuts" width={380}>
      <div className="sh-shortcuts">
        {groups.map((g) => (
          <section key={g}>
            <h3 className="sh-shortcuts-group">{g}</h3>
            <ul>
              {SHORTCUTS.filter((s) => s.group === g).map((s) => (
                <li key={s.label}>
                  <span>{s.label}</span>
                  <span className="sh-shortcuts-keys">
                    {s.keys.map((combo, i) => (
                      <span key={i} className="sh-shortcuts-combo">
                        {i > 0 && <span className="ui-faint">{combo[0] === "7" ? "–" : "/"}</span>}
                        <Kbd keys={combo} />
                      </span>
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </Sheet>
  );
}
