import { runLabel } from "./components/common";
import { useEffect, useState } from "react";
import { api, type RunRow } from "./api";
import { NewRunDialog } from "./components/NewRunDialog";
import { useHash } from "./lib/router";
import { RunPage } from "./pages/RunPage";
import { ArchitecturePage } from "./pages/ArchitecturePage";
import { RunsPage } from "./pages/RunsPage";
import { SourcePage } from "./pages/SourcePage";
import { TasksPage } from "./pages/TasksPage";

// Left navigation. Later stages enable their section (see ui/ROADMAP.md).
export const NAV = [
  { id: "runs", label: "Runs", enabled: true },
  { id: "tasks", label: "Tasks", enabled: true },
  { id: "architecture", label: "Architecture", enabled: true },
  { id: "org", label: "Organization", stage: 3, enabled: false,
    note: "The organization tree from the VIPLAN unfold: units, roles, interfaces." },
  { id: "health", label: "Health", stage: 5, enabled: false,
    note: "Health signals per unit, alarms, and restructuring history." },
  { id: "learning", label: "Learning", stage: 6, enabled: false,
    note: "Experience records and the similar past runs behind each decision." },
] as const;

type Theme = "light" | "dark";

function initialTheme(): Theme {
  try {
    const t = localStorage.getItem("vsm-theme");
    if (t === "light" || t === "dark") return t;
  } catch { /* storage unavailable */ }
  return "dark";
}

function age(iso: string | null) {
  if (!iso) return "–";
  const m = Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / 60000));
  if (m < 60) return m ? m + "m" : "now";
  return m < 1440 ? Math.floor(m / 60) + "h" : Math.floor(m / 1440) + "d";
}

function History({ current }: { current?: string }) {
  const [rows, setRows] = useState<RunRow[]>([]);
  useEffect(() => {
    let active = true;
    const refresh = () => api.runs().then(data => { if (active) setRows(data); }).catch(() => {});
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => { active = false; clearInterval(timer); };
  }, [current]);

  const groups = [
    ["Running", rows.filter(r => r.status == null || r.status === "running")],
    ["Needs your answer", rows.filter(r=>r.status==="needs_human")],
    ["Done", rows.filter(r => r.status === "ok" || r.status === "done")],
    ["Stopped or failed", rows.filter(r => r.status != null && !["ok","done","running","needs_human"].includes(r.status))],
  ] as const;
  return <div className="history">
    {groups.map(([name, runs]) => runs.length > 0 && <section key={name}>
      <header>{name}<span className="mono">{runs.length}</span></header>
      {runs.map(r => <a key={r.run_id} href={"#/runs/" + r.run_id} className={current === r.run_id ? "on" : ""}
        title={[runLabel(r.task, r.title), r.engine, r.status ?? "running", r.run_id, r.started_at].join(" · ")}>
        <i className={"dot st-" + (r.status ?? "running")} />
        <span>{runLabel(r.task, r.title) ?? r.run_id.slice(0, 8)} · {r.engine}</span>
        <time>{age(r.started_at)}</time>
      </a>)}
    </section>)}
  </div>;
}

export function App() {
  const route = useHash();
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [menu, setMenu] = useState(false);
  useEffect(() => setMenu(false), [route.join("/")]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("vsm-theme", theme); } catch { /* ignore */ }
  }, [theme]);

  const section = route[0] ?? "runs";
  let page;
  if (section === "new") page = <NewRunDialog key={route[1]} initialTask={route[1] && decodeURIComponent(route[1])} />;
  else if (section === "runs" && route[1]) page = <RunPage key={route[1]} id={route[1]} tab={route[2]} />;
  else if (section === "tasks") page = <TasksPage onRun={(task) => window.location.hash = "/new/" + encodeURIComponent(task)} />;
  else if (section === "architecture") page = <ArchitecturePage theme={theme} />;
  else if (section === "source") page = <SourcePage path={route.slice(1).map(decodeURIComponent).join("/")} />;
  else page = <RunsPage />;

  return (
    <div className={menu ? "shell menu-open" : "shell"}>
      <button className="mobile" aria-expanded={menu} onClick={() => setMenu(!menu)}>☰　Sutra</button>
      <nav className="side" onClick={e => { if ((e.target as Element).closest("a")) setMenu(false); }}>
        <div className="brand">
          <svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6">
            <path d="M2 7q2-2 4 0t4 0t4 0t4 0M2 12q2-2 4 0t4 0t4 0t4 0" />
          </svg>
          <span title="vsm workbench">Sutra</span>
          <span className="stage">Stage 2</span>
        </div>
        <a className="new-run" href="#/new"><span>＋</span> New run</a>
        <History current={section === "runs" ? route[1] : undefined} />
        <ul>
          {NAV.map((n) => (
            <li key={n.id}>
              {n.enabled ? (
                <a href={`#/${n.id}`} className={section === n.id || (n.id === "architecture" && section === "source") ? "on" : ""}>{n.label}</a>
              ) : (
                <div className="nav-disabled" title={"note" in n ? n.note : ""}>
                  <span>{n.label} <span className="stage">Stage {"stage" in n ? n.stage : ""}</span></span>
                </div>
              )}
            </li>
          ))}
        </ul>
        <div className="side-foot"><span>Local CLI</span>
          <button className="ghost" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
            {theme === "dark" ? "☀ Light" : "☾ Dark"}
          </button>
        </div>
      </nav>
      <main key={section}>{page}</main>
    </div>
  );
}
