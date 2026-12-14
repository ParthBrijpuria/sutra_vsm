import { useEffect, useState } from "react";
import { api, type Engine, type Meta, type TaskInfo, type WorkMode } from "../api";
import { go } from "../lib/router";
import { runLabel } from "./common";

export function NewRunDialog({ initialTask }: { initialTask?: string }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [task, setTask] = useState(initialTask ?? "");
  const [engine, setEngine] = useState<Engine>("claude");
  const [model, setModel] = useState("");
  const [mode, setMode] = useState<WorkMode>("auto");
  const [goal, setGoal] = useState("");
  const [gap, setGap] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [options, setOptions] = useState(false);
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const selected = tasks.find(t => t.id === task);
  const provider = meta?.engines.find(e => e.name === engine);
  const ready = provider?.available && (task ? meta?.tasks.includes(task) : goal.trim()) && !busy;
  useEffect(() => {
    api.tasks().then(setTasks).catch(() => {});
    api.meta().then((m) => {
      setMeta(m);
      setEngine(m.engines.find(e => e.available)?.name ?? "claude");
      setTask(t => m.tasks.includes(t) ? t : "");
    }).catch((e) => setErr(String(e)));
  }, []);

  function chooseTask(id: string) {
    setTask(id);
    setGap(false);
    setErr(null);
  }

  async function start() {
    if (!ready) return;
    setBusy(true); setErr(null);
    try {
      const { run_id } = await api.startRun({
        engine,
        mode,
        model: model.trim() || undefined,
        ...(task ? { task, plant_gap: gap } : { goal: goal.trim() }),
      });
      go(`/runs/${run_id}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <div className={selected ? "workspace" : "workspace wide"}>
      <section className="compose">
        <header className="bar"><h1>New run</h1><a href={initialTask ? "#/tasks" : "#/runs"}>Cancel</a></header>
        <div className="composer" onKeyDown={e => {
          if ((e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing && e.key === "Enter" && ready) { e.preventDefault(); start(); }
        }}>
          <h2><label htmlFor="goal">What should the unit build?</label></h2>
          <p>Sutra drafts a charter, does the work, audits the result and revises it if needed before reporting back.</p>
          <div className="composer-card">
            <textarea id="goal" autoFocus={!initialTask} rows={7} readOnly={!!task}
              value={task ? selected?.prompt ?? task : goal}
              placeholder="Describe the result you want, any constraints and how to check it."
              onChange={e => setGoal(e.target.value)} />
            <select autoFocus={!!initialTask} aria-label="Demo task" value={task} onChange={e => chooseTask(e.target.value)}>
              <option value="">{task ? "Use my own prompt" : "Or choose a demo task"}</option>
              {meta?.tasks.map(t => <option key={t}>{t}</option>)}
            </select>
            {task && <button onClick={() => chooseTask("")}>Use my own prompt</button>}
            <label className="mode-select">Mode
              <select value={mode} onChange={e => setMode(e.target.value as WorkMode)}>
                <option value="auto">Auto</option>
                <option value="execute">Execute</option>
                <option value="delegate">Delegate</option>
              </select>
            </label>
            {options && <div className="options">
              {task && <label className="gap-option">
                <input type="checkbox" checked={gap} onChange={e => setGap(e.target.checked)} />
                Plant a gap (demo)
              </label>}
              <label>Model (optional)
                <input value={model} onChange={(e) => setModel(e.target.value)} placeholder="Engine default" />
              </label>
            </div>}
            {provider?.note && <p className="muted">{provider.note}</p>}
            {meta && meta.active.length > 0 && (
              <p className="warn">A run is in progress ({runLabel(meta.active[0].task, meta.active[0].title) ?? meta.active[0].run_id}). Sutra runs one at a time.</p>
            )}
            {err && <p className="error" role="alert">{err}</p>}
            <div className="actions">
              <div className="switch" aria-label="Engine" role="group">
                {meta?.engines.map(en => <button key={en.name} disabled={!en.available} title={en.note ?? ""}
                  aria-pressed={engine === en.name} onClick={() => setEngine(en.name)}>
                  {en.name === "claude" ? "Claude Code" : "Codex (optional)"}
                </button>)}
              </div>
              <button aria-expanded={options} onClick={() => setOptions(!options)}>
                <svg width="14" height="14" viewBox="0 0 16 16" stroke="currentColor" fill="none">
                  <path d="M1 5h8m3 0h3M1 11h3m3 0h8"/><circle cx="10.5" cy="5" r="1.5"/><circle cx="5.5" cy="11" r="1.5"/>
                </svg> Options
              </button>
              <kbd>Ctrl / ⌘ ↵</kbd>
              <button className="primary" disabled={!ready} onClick={start}>{busy ? "Starting…" : "Start run　↑"}</button>
            </div>
          </div>
        </div>
      </section>
      {selected && <aside>
        <div className="kv">
          <h2>Task details</h2>
          <div><span>Language</span>{selected.language}</div>
          <div><span>Size</span>{selected.size}</div>
          {Object.entries(meta?.unit_roles ?? {}).map(([name,r]) => <div key={name}><span>{name}</span>{name === "worker" ? [engine, model.trim() || (engine === r.engine ? r.model : "")].join(" ") : [r.engine, r.model].join(" ")}</div>)}
          <div><span>Acceptance tests</span>{selected.has_acceptance ? "Yes" : "No"}</div>
        </div>
      </aside>}
    </div>
  );
}
