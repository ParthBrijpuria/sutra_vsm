import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  ArrowRight, BookOpen, Boxes, CornerDownLeft, FileText, Keyboard, LayoutDashboard, ListChecks, Monitor, Moon,
  Palette, Play, Search, Sun, type LucideIcon,
} from "lucide-react";
import { api, type RunRow } from "../../api";
import { runLabel } from "../../components/common";
import { go } from "../../lib/router";
import { useFocusTrap } from "../Dialog";
import { Dot } from "../Badge";
import { Icon } from "../Icon";
import { Kbd } from "../Kbd";
import { relTime, statusLabel, statusTone } from "../format";
import { setThemePref } from "../theme";
import { useActiveRun } from "./events";

export interface Command {
  id: string;
  group: "Run tabs" | "Pages" | "Runs" | "Actions";
  label: string;
  hint?: ReactNode;
  icon?: LucideIcon;
  leading?: ReactNode;
  keywords?: string;
  kbd?: string[];
  run: () => void;
}

const GROUP_ORDER: Command["group"][] = ["Run tabs", "Pages", "Runs", "Actions"];

function score(c: Command, q: string): number {
  if (!q) return 1;
  const label = c.label.toLowerCase();
  const hay = (label + " " + (c.keywords ?? "")).toLowerCase();
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.every((w) => hay.includes(w))) return 0;
  return label.startsWith(words[0]) ? 3 : label.includes(words[0]) ? 2 : 1;
}

/** ⌘K / Ctrl+K palette. Groups: Run tabs (on a run page), Pages, Runs (searches the runs list),
 *  Actions (New run, theme, shortcuts). ↑/↓ move, Enter runs, Esc closes. */
export function CommandPalette({ open, onClose, onShortcuts }: { open: boolean; onClose: () => void; onShortcuts: () => void }) {
  const [q, setQ] = useState("");
  const [runs, setRuns] = useState<RunRow[] | null>(null);
  const [active, setActive] = useState(0);
  const ref = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const listId = useId();
  const run = useActiveRun();
  useFocusTrap(ref, open, onClose, input);

  useEffect(() => {
    if (!open) return;
    setQ("");
    setActive(0);
    let alive = true;
    api.runs().then((r) => { if (alive) setRuns(r); }).catch(() => { if (alive) setRuns([]); });
    return () => { alive = false; };
  }, [open]);

  const commands = useMemo<Command[]>(() => {
    const close = (fn: () => void) => () => { onClose(); fn(); };
    const out: Command[] = [];
    if (run) {
      run.tabs.forEach((t, i) => out.push({
        id: `tab-${t.id}`, group: "Run tabs", label: t.label, icon: ArrowRight, keywords: `tab ${run.title}`,
        kbd: i < 7 ? [String(i + 1)] : undefined, run: close(() => { window.location.hash = t.href.slice(1); }),
      }));
    }
    const pages: [string, string, LucideIcon, string[]?][] = [
      ["Overview", "/", LayoutDashboard, ["G", "O"]],
      ["Runs", "/runs", ListChecks, ["G", "R"]],
      ["Tasks", "/tasks", Boxes, ["G", "T"]],
      ["Architecture", "/architecture", BookOpen],
      ["Style guide", "/styleguide", Palette],
    ];
    for (const [label, path, icon, kbd] of pages) out.push({ id: `page-${path}`, group: "Pages", label, icon, kbd, keywords: "page go", run: close(() => go(path)) });
    const rows = runs ?? [];
    const runCmds = rows.map<Command>((r) => ({
      id: `run-${r.run_id}`,
      group: "Runs",
      label: runLabel(r.task, r.title) ?? r.run_id.slice(0, 8),
      leading: <Dot tone={statusTone(r.status)} attention={r.status === "needs_human"} label={statusLabel(r.status)} />,
      hint: <><span className="ui-mono">{r.run_id.slice(0, 8)}</span> · {statusLabel(r.status)} · {relTime(r.started_at)}</>,
      keywords: [r.run_id, r.task, r.title, r.engine, r.model, r.status, statusLabel(r.status)].filter(Boolean).join(" "),
      run: close(() => go(`/runs/${r.run_id}`)),
    }));
    out.push(...(q ? runCmds : runCmds.slice(0, 6)));
    out.push(
      { id: "act-new", group: "Actions", label: "New run", icon: Play, kbd: ["N"], keywords: "start create", run: close(() => go("/new")) },
      { id: "act-light", group: "Actions", label: "Theme: Light", icon: Sun, keywords: "appearance", run: close(() => setThemePref("light")) },
      { id: "act-dark", group: "Actions", label: "Theme: Dark", icon: Moon, keywords: "appearance", run: close(() => setThemePref("dark")) },
      { id: "act-system", group: "Actions", label: "Theme: System", icon: Monitor, keywords: "appearance auto", run: close(() => setThemePref("system")) },
      { id: "act-keys", group: "Actions", label: "Keyboard shortcuts", icon: Keyboard, kbd: ["?"], keywords: "help keys", run: close(onShortcuts) },
      { id: "act-docs", group: "Actions", label: "Open architecture doc", icon: FileText, keywords: "docs readme", run: close(() => go("/source/docs/architecture.md")) },
    );
    return out;
  }, [run, runs, q, onClose, onShortcuts]);

  const filtered = useMemo(() => {
    const scored = commands.map((c) => ({ c, s: score(c, q) })).filter((x) => x.s > 0);
    const out: Command[] = [];
    for (const g of GROUP_ORDER) {
      const inGroup = scored.filter((x) => x.c.group === g).sort((a, b) => b.s - a.s).map((x) => x.c);
      out.push(...(g === "Runs" ? inGroup.slice(0, 20) : inGroup));
    }
    return out;
  }, [commands, q]);

  useEffect(() => { setActive(0); }, [q]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  if (!open || typeof document === "undefined") return null;
  let lastGroup = "";
  return createPortal(
    <div className="ui-overlay ui-overlay-top" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} className="sh-palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <div className="sh-palette-search">
          <Icon icon={Search} className="ui-faint" />
          <input
            ref={input}
            className="sh-palette-input"
            placeholder="Search pages, runs and actions…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={filtered[active] ? `${listId}-${active}` : undefined}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(filtered.length - 1, a + 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
              else if (e.key === "Home" && e.ctrlKey) { setActive(0); }
              else if (e.key === "Enter") { e.preventDefault(); filtered[active]?.run(); }
            }}
          />
          <Kbd>Esc</Kbd>
        </div>
        <div className="sh-palette-list" id={listId} role="listbox" ref={list} aria-label="Results">
          {filtered.length === 0 && (
            <div className="sh-palette-empty">{runs == null && q ? "Loading runs…" : `No results for “${q}”`}</div>
          )}
          {filtered.map((c, i) => {
            const header = c.group !== lastGroup ? c.group : null;
            lastGroup = c.group;
            return (
              <div key={c.id} role="presentation">
                {header && <div className="sh-palette-group" role="presentation">{header}</div>}
                <div
                  id={`${listId}-${i}`}
                  role="option"
                  aria-selected={i === active}
                  data-index={i}
                  className={"sh-palette-item" + (i === active ? " is-active" : "")}
                  onMouseMove={() => { if (i !== active) setActive(i); }}
                  onClick={() => c.run()}
                >
                  <span className="sh-palette-lead">{c.leading ?? (c.icon && <Icon icon={c.icon} />)}</span>
                  <span className="sh-palette-label">{c.label}</span>
                  {c.hint && <span className="sh-palette-hint">{c.hint}</span>}
                  {c.kbd && <Kbd keys={c.kbd} className="sh-palette-kbd" />}
                  {i === active && !c.kbd && <Icon icon={CornerDownLeft} size={14} className="ui-faint" />}
                </div>
              </div>
            );
          })}
        </div>
        <div className="sh-palette-foot">
          <span><Kbd>↑</Kbd><Kbd>↓</Kbd> navigate</span>
          <span><Kbd>↵</Kbd> open</span>
          <span><Kbd>Esc</Kbd> close</span>
        </div>
      </div>
    </div>,
    document.body,
  );
}
