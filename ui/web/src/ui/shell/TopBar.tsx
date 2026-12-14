import { useEffect, useState } from "react";
import { Bell, Menu as MenuIcon, Monitor, Moon, Plus, Search, Sun } from "lucide-react";
import { api, type RunRow } from "../../api";
import { runLabel } from "../../components/common";
import { Button, IconButton } from "../Button";
import { Dot } from "../Badge";
import { Sheet } from "../Dialog";
import { Icon } from "../Icon";
import { Kbd } from "../Kbd";
import { Menu, MenuItem, MenuLabel, MenuSeparator } from "../Menu";
import { Segmented } from "../Tabs";
import { relTime, statusLabel, statusTone } from "../format";
import { setThemePref, useTheme, type ThemePref } from "../theme";

export interface NavItem { id: string; label: string; href: string }

/** The project's mark (two woven threads, "sutra"). Not a third-party logo. */
export function Mark({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
      <path d="M2 7q2-2 4 0t4 0t4 0t4 0M2 12q2-2 4 0t4 0t4 0t4 0" />
    </svg>
  );
}

/** Runs that need you (needs_human) or are running (status null / "running"). */
export function needsAttention(r: Pick<RunRow, "status">) {
  return r.status == null || r.status === "running" || r.status === "needs_human";
}

/** Polls api.runs() for the attention bell (every 10s, paused while the tab is hidden). */
function useAttention() {
  const [rows, setRows] = useState<RunRow[]>([]);
  useEffect(() => {
    let alive = true;
    const load = () => {
      if (typeof document !== "undefined" && document.hidden) return;
      api.runs().then((r) => { if (alive) setRows(r.filter(needsAttention)); }).catch(() => {});
    };
    load();
    const t = setInterval(load, 10_000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  // needs_human first, then running.
  return [...rows].sort((a, b) => Number(b.status === "needs_human") - Number(a.status === "needs_human"));
}

const THEME_OPTIONS = [
  { value: "light" as ThemePref, label: "", icon: <Icon icon={Sun} size={14} />, ariaLabel: "Light theme" },
  { value: "system" as ThemePref, label: "", icon: <Icon icon={Monitor} size={14} />, ariaLabel: "System theme" },
  { value: "dark" as ThemePref, label: "", icon: <Icon icon={Moon} size={14} />, ariaLabel: "Dark theme" },
];

export function ThemeToggle({ className }: { className?: string }) {
  const { pref } = useTheme();
  return <Segmented label="Theme" options={THEME_OPTIONS} value={pref} onChange={setThemePref} className={"sh-theme" + (className ? ` ${className}` : "")} />;
}

function AttentionBell() {
  const rows = useAttention();
  const waiting = rows.filter((r) => r.status === "needs_human").length;
  return (
    <Menu
      label="Runs that need attention"
      width={320}
      trigger={(p) => <IconButton {...p} label="Needs attention" icon={<Icon icon={Bell} />} badge={rows.length || undefined}
        className={waiting ? "sh-bell is-waiting" : "sh-bell"} />}
    >
      <MenuLabel>{rows.length ? `${waiting} waiting for you · ${rows.length - waiting} running` : "Nothing needs you right now"}</MenuLabel>
      {rows.slice(0, 8).map((r) => (
        <MenuItem key={r.run_id} href={`#/runs/${r.run_id}`} icon={<Dot tone={statusTone(r.status)} label={statusLabel(r.status)} />}>
          <span className="sh-bell-row">
            <span className="sh-bell-title">{runLabel(r.task, r.title) ?? r.run_id.slice(0, 8)}</span>
            <span className="sh-bell-meta">{statusLabel(r.status)} · {relTime(r.started_at)}</span>
          </span>
        </MenuItem>
      ))}
      <MenuSeparator />
      <MenuItem href="#/runs">View all runs</MenuItem>
    </Menu>
  );
}

/** 56px top bar: mark + nav on the left; ⌘K search, attention bell, theme toggle and the primary
 *  New run button on the right. Under 720px the nav moves into a menu sheet. */
export function TopBar({ nav, active, onSearch }: { nav: NavItem[]; active: string | null; onSearch: () => void }) {
  const [menu, setMenu] = useState(false);
  useEffect(() => {
    const close = () => setMenu(false);
    window.addEventListener("hashchange", close);
    return () => window.removeEventListener("hashchange", close);
  }, []);
  return (
    <header className="sh-topbar">
      <div className="sh-topbar-inner">
        <IconButton className="sh-only-mobile" label="Menu" icon={<Icon icon={MenuIcon} />} onClick={() => setMenu(true)} aria-expanded={menu} />
        <a href="#/" className="sh-brand" aria-label="Sutra, overview">
          <Mark />
          <span>Sutra</span>
        </a>
        <nav className="sh-nav sh-only-desktop" aria-label="Main">
          {nav.map((n) => (
            <a key={n.id} href={n.href} className={"sh-nav-link" + (active === n.id ? " is-active" : "")} aria-current={active === n.id ? "page" : undefined}>
              {n.label}
            </a>
          ))}
        </nav>
        <div className="sh-actions">
          <button type="button" className="sh-search sh-only-desktop" onClick={onSearch} aria-label="Search (Ctrl+K)">
            <Icon icon={Search} size={14} />
            <span>Search…</span>
            <Kbd keys={["Mod", "K"]} />
          </button>
          <IconButton className="sh-only-mobile" label="Search" icon={<Icon icon={Search} />} onClick={onSearch} />
          <AttentionBell />
          <ThemeToggle className="sh-only-desktop" />
          <Button variant="primary" size="sm" href="#/new" icon={<Icon icon={Plus} size={14} />} className="sh-newrun">
            <span className="sh-newrun-label">New run</span>
          </Button>
        </div>
      </div>
      <Sheet open={menu} onClose={() => setMenu(false)} title="Menu" side="left" width={300}>
        <nav className="sh-mobile-nav" aria-label="Main">
          {nav.map((n) => (
            <a key={n.id} href={n.href} className={"sh-mobile-link" + (active === n.id ? " is-active" : "")} aria-current={active === n.id ? "page" : undefined}
              onClick={() => setMenu(false)}>
              {n.label}
            </a>
          ))}
        </nav>
        <div className="sh-mobile-foot">
          <span className="ui-muted">Theme</span>
          <ThemeToggle />
        </div>
      </Sheet>
    </header>
  );
}
