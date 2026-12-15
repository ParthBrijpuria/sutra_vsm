import { useEffect, useState } from "react";
import { Bell, Menu as MenuIcon, Monitor, Moon, Search, Sun } from "lucide-react";
import type { RunRow } from "../../api";
import { runLabel } from "../../components/common";
import { IconButton } from "../Button";
import { Dot } from "../Badge";
import { Sheet } from "../Dialog";
import { Icon } from "../Icon";
import { Kbd } from "../Kbd";
import { Menu, MenuItem, MenuLabel, MenuSeparator } from "../Menu";
import { Segmented } from "../Tabs";
import { relTime, statusLabel, statusTone } from "../format";
import { setThemePref, useTheme, type ThemePref } from "../theme";
import { Mark, RunSidebar, type NavItem } from "./RunSidebar";

export { Mark, type NavItem };

/** Runs that need you (needs_human) or are running (status null / "running"). */
export function needsAttention(r: Pick<RunRow, "status">) {
  return r.status == null || r.status === "running" || r.status === "needs_human";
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

/** The alarm bell: how many runs need you or are running, and a menu of them (needs_human first). */
function AttentionBell({ runs }: { runs: RunRow[] | null }) {
  const rows = [...(runs ?? []).filter(needsAttention)]
    .sort((a, b) => Number(b.status === "needs_human") - Number(a.status === "needs_human"));
  const waiting = rows.filter((r) => r.status === "needs_human").length;
  return (
    <Menu
      label="Runs that need attention"
      width={320}
      trigger={(p) => <IconButton {...p} label="Needs attention" icon={<Icon icon={Bell} />} badge={rows.length || undefined}
        className={waiting ? "sh-bell is-waiting" : "sh-bell"} />}
    >
      <MenuLabel>{rows.length ? `${waiting} waiting for you · ${rows.length - waiting} running` : "Nothing needs you right now."}</MenuLabel>
      {rows.slice(0, 8).map((r) => (
        <MenuItem key={r.run_id} href={`#/runs/${r.run_id}`}
          icon={<Dot tone={statusTone(r.status)} attention={r.status === "needs_human"} label={statusLabel(r.status)} />}>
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

/** 56px top bar above the page: ⌘K search, the alarm bell and the theme toggle. The page links and
 *  New run live in the sidebar; under 1024px a menu button opens them in a sheet (with the mark). */
export function TopBar({ nav, active, runId, runs, onSearch }: {
  nav: NavItem[];
  active: string | null;
  runId?: string | null;
  runs: RunRow[] | null;
  onSearch: () => void;
}) {
  const [menu, setMenu] = useState(false);
  useEffect(() => {
    const close = () => setMenu(false);
    window.addEventListener("hashchange", close);
    return () => window.removeEventListener("hashchange", close);
  }, []);
  return (
    <header className="sh-topbar">
      <div className="sh-topbar-inner">
        <IconButton className="sh-narrow" label="Menu" icon={<Icon icon={MenuIcon} />} onClick={() => setMenu(true)} aria-expanded={menu} />
        <a href="#/" className="sh-brand sh-narrow" aria-label="Sutra, overview">
          <Mark />
          <span>Sutra</span>
        </a>
        <button type="button" className="sh-search sh-only-desktop" onClick={onSearch} aria-label="Search (Ctrl+K)">
          <Icon icon={Search} size={14} />
          <span>Search…</span>
          <Kbd keys={["Mod", "K"]} />
        </button>
        <div className="sh-actions">
          <IconButton className="sh-only-mobile" label="Search" icon={<Icon icon={Search} />} onClick={onSearch} />
          <AttentionBell runs={runs} />
          <ThemeToggle className="sh-only-desktop" />
        </div>
      </div>
      <Sheet open={menu} onClose={() => setMenu(false)} title="Menu" side="left" width={300} className="sh-menu-sheet">
        <RunSidebar rows={runs} nav={nav} activePage={active} activeRunId={runId} inSheet />
        <div className="sh-mobile-foot">
          <span className="ui-muted">Theme</span>
          <ThemeToggle />
        </div>
      </Sheet>
    </header>
  );
}
