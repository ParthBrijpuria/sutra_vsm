// New run (#/new, #/new/<task>), DESIGN.md §4.10. The body of the dialog App.tsx opens over
// the current page: Goal or Demo task, engine and model, mode, plant gap (demo only), Start.
import { useEffect, useState } from "react";
import { api, type Engine, type Meta, type TaskInfo, type WorkMode } from "../api";
import { go } from "../lib/router";
import { Badge, Button, Callout, Checkbox, Field, Input, Kbd, Segmented, Select, Textarea } from "../ui";
import { excerpt } from "../pages/Prose";
import { runLabel } from "./common";
import "../pages/pages.css";

// The server accepts unfold (ui/server/app.py); api.ts's WorkMode predates it.
type Mode = WorkMode | "unfold";
type Source = "goal" | "demo";

const MODES: { value: Mode; label: string; hint: string }[] = [
  { value: "auto", label: "Auto", hint: "Code picks execute, delegate or unfold from the task’s size and coupling." },
  { value: "execute", label: "Execute", hint: "One unit does the work itself, then audits it." },
  { value: "delegate", label: "Delegate", hint: "One manager plans tasks and runs parallel workers." },
  { value: "unfold", label: "Unfold", hint: "Split into child units, each with its own charter, budget and audit." },
];

const ENGINE_LABEL: Record<string, string> = { claude: "Claude Code", codex: "Codex" };

export function NewRunDialog({ initialTask, onCancel }: { initialTask?: string; onCancel?: () => void }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [source, setSource] = useState<Source>(initialTask ? "demo" : "goal");
  const [task, setTask] = useState(initialTask ?? "");
  const [goal, setGoal] = useState("");
  const [engine, setEngine] = useState<Engine>("claude");
  const [model, setModel] = useState("");
  const [mode, setMode] = useState<Mode>("auto");
  const [gap, setGap] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.tasks().then(setTasks).catch(() => {});
    api.meta().then((m) => {
      setMeta(m);
      setEngine(m.engines.find((e) => e.available)?.name ?? "claude");
      setTask((t) => (m.tasks.includes(t) ? t : ""));
    }).catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, []);

  const demo = source === "demo";
  const selected = tasks.find((t) => t.id === task);
  const provider = meta?.engines.find((e) => e.name === engine);
  const ready = !!provider?.available && (demo ? !!task && !!meta?.tasks.includes(task) : !!goal.trim()) && !busy;

  function chooseSource(s: Source) {
    setSource(s);
    setErr(null);
    if (s === "goal") setGap(false);
  }

  function chooseTask(id: string) {
    setTask(id);
    setGap(false);
    setErr(null);
  }

  async function start() {
    if (!ready) return;
    setBusy(true);
    setErr(null);
    try {
      const { run_id } = await api.startRun({
        engine,
        mode: mode as WorkMode,
        model: model.trim() || undefined,
        ...(demo ? { task, plant_gap: gap } : { goal: goal.trim() }),
      });
      go(`/runs/${run_id}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  const roleModels = Object.entries(meta?.unit_roles ?? {}).map(([name, r]) =>
    name === "worker" ? [name, `${engine} ${model.trim() || (engine === r.engine ? r.model : "default")}`] : [name, `${r.engine} ${r.model}`]);

  return (
    <div className="pg-newrun" onKeyDown={(e) => {
      if ((e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing && e.key === "Enter" && ready) { e.preventDefault(); start(); }
    }}>
      <header className="pg-newrun-head">
        <h2 className="pg-newrun-title">New run</h2>
        <p className="pg-newrun-desc">Sutra drafts a charter, does the work, audits the result and revises it before reporting back.</p>
      </header>

      <div className="pg-newrun-body">
        <Segmented<Source> label="Start from" size="md" value={source} onChange={chooseSource} className="pg-newrun-source"
          options={[{ value: "goal", label: "Goal" }, { value: "demo", label: "Demo task" }]} />

        {demo ? (
          <div className="pg-newrun-demo">
            <Select label="Demo task" aria-label="Demo task" autoFocus={!!initialTask} value={task} onChange={(e) => chooseTask(e.target.value)}>
              <option value="">Choose a task…</option>
              {meta?.tasks.map((t) => <option key={t} value={t}>{t}</option>)}
            </Select>
            {selected && (
              <div className="pg-newrun-task">
                <div className="pg-badges">
                  <Badge>{selected.size}</Badge>
                  <Badge>{selected.language}</Badge>
                  {selected.has_acceptance ? <Badge tone="ok">Hidden tests</Badge> : <Badge tone="warn">Tests TODO</Badge>}
                </div>
                <p className="pg-newrun-task-text">{excerpt(selected.prompt, 320)}</p>
              </div>
            )}
          </div>
        ) : (
          <Textarea id="goal" label="Goal" autoFocus rows={6} value={goal} onChange={(e) => setGoal(e.target.value)}
            placeholder="Describe the result you want, any constraints and how to check it."
            hint="Free text. The charter step turns it into done checks you can read before the work starts." />
        )}

        <div className="pg-newrun-row">
          <Field label="Engine" hint={provider?.note ?? undefined}>
            <Segmented<Engine> label="Engine" size="md" value={engine} onChange={setEngine}
              options={(meta?.engines ?? [{ name: "claude", available: true, note: null }]).map((en) => ({
                value: en.name, label: ENGINE_LABEL[en.name] ?? en.name, disabled: !en.available,
              }))} />
          </Field>
          <Input label="Model" value={model} onChange={(e) => setModel(e.target.value)} placeholder="Engine default"
            hint={roleModels.length ? roleModels.map(([n, m]) => `${n}: ${m}`).join(" · ") : "Worker model; other roles keep theirs."} />
        </div>

        <fieldset className="pg-modes">
          <legend className="ui-field-label">Mode</legend>
          <div className="pg-modes-grid">
            {MODES.map((m) => (
              <label key={m.value} className={"pg-mode" + (mode === m.value ? " is-on" : "")}>
                <input type="radio" name="mode" value={m.value} checked={mode === m.value} onChange={() => setMode(m.value)} />
                <span className="pg-mode-text">
                  <span className="pg-mode-label">{m.label}</span>
                  <span className="pg-mode-hint">{m.hint}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        {demo && (
          <div className="pg-newrun-gap">
            <Checkbox label="Plant a gap" checked={gap} disabled={!task} onChange={(e) => setGap(e.target.checked)} />
            <span className="ui-field-hint">Demo aid: hides the tests for the last done check after the first round, so the audit has a real gap to catch.</span>
          </div>
        )}

        {meta && meta.active.length > 0 && (
          <Callout tone="warn" title="A run is in progress">
            {runLabel(meta.active[0].task, meta.active[0].title) ?? meta.active[0].run_id}. Sutra runs one at a time.
          </Callout>
        )}
        {err && <Callout tone="err">{err}</Callout>}
      </div>

      <footer className="pg-newrun-foot">
        <span className="pg-newrun-kbd ui-faint"><Kbd keys={["Mod", "↵"]} /> to start</span>
        {onCancel && <Button variant="ghost" onClick={onCancel}>Cancel</Button>}
        <Button variant="primary" className="pg-newrun-start" disabled={!ready} loading={busy} onClick={start}>
          {busy ? "Starting…" : "Start run"}
        </Button>
      </footer>
    </div>
  );
}
