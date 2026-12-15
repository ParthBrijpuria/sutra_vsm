// New run (#/new, #/new/<task>), DESIGN.md §4.10. The body of the dialog App.tsx opens over the
// current page. One mode: a run is just a goal and a budget. Each unit decides for itself whether to
// do the work, hand out tasks or divide, so there is nothing to pick here. Engine, model and the demo
// tasks (with the plant-a-gap aid) sit under Advanced. #/new/<task> opens with that demo task chosen.
import { useEffect, useId, useState } from "react";
import { ChevronRight } from "lucide-react";
import { api, type Engine, type Meta, type TaskInfo } from "../api";
import { go } from "../lib/router";
import { Badge, Button, Callout, Checkbox, Field, Icon, Input, Kbd, Segmented, Select, Textarea } from "../ui";
import { excerpt } from "../pages/Prose";
import { runLabel } from "./common";
import "../pages/pages.css";

const ENGINE_LABEL: Record<string, string> = { claude: "Claude Code", codex: "Codex" };
/** kernel/tasks.py Limits.max_budget_usd: what a goal gets when the field is left empty. */
export const DEFAULT_BUDGET_USD = 2;

/** "" → undefined (the default); a positive finite number → that; anything else → NaN (invalid). */
export function parseBudget(text: string): number | undefined {
  const t = text.trim().replace(/^\$/, "");
  if (!t) return undefined;
  const n = Number(t);
  return Number.isFinite(n) && n > 0 ? Math.round(n * 100) / 100 : NaN;
}

export function NewRunDialog({ initialTask, onCancel }: { initialTask?: string; onCancel?: () => void }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [task, setTask] = useState(initialTask ?? "");
  const [goal, setGoal] = useState("");
  const [budget, setBudget] = useState("");
  const [engine, setEngine] = useState<Engine>("claude");
  const [model, setModel] = useState("");
  const [gap, setGap] = useState(false);
  const [advanced, setAdvanced] = useState(!!initialTask);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const advId = useId();

  useEffect(() => {
    api.tasks().then(setTasks).catch(() => {});
    api.meta().then((m) => {
      setMeta(m);
      setEngine(m.engines.find((e) => e.available)?.name ?? "claude");
      setTask((t) => (m.tasks.includes(t) ? t : ""));
    }).catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, []);

  const demo = !!task;
  const selected = tasks.find((t) => t.id === task);
  const provider = meta?.engines.find((e) => e.name === engine);
  const usd = parseBudget(budget);
  const badBudget = Number.isNaN(usd);
  const ready = !!provider?.available && (demo ? !!meta?.tasks.includes(task) : !!goal.trim()) && !badBudget && !busy;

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
        model: model.trim() || undefined,
        ...(usd != null ? { budget_usd: usd } : {}),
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
        <p className="pg-newrun-desc">
          Give Sutra a goal. Sutra drafts a charter; each unit decides whether to do the work itself, hand out tasks,
          or divide into sub-units; the kernel enforces the limits.
        </p>
      </header>

      <div className="pg-newrun-body">
        {demo ? (
          <div className="pg-newrun-task" data-testid="newrun-demo">
            <div className="pg-newrun-task-head">
              <b className="ui-mono">{task}</b>
              {selected && (
                <span className="pg-badges">
                  <Badge>{selected.size}</Badge>
                  <Badge>{selected.language}</Badge>
                  {selected.has_acceptance ? <Badge tone="ok">Hidden tests</Badge> : <Badge tone="warn">Tests TODO</Badge>}
                </span>
              )}
              <Button size="sm" variant="ghost" className="pg-newrun-usegoal" onClick={() => chooseTask("")}>Use my own goal</Button>
            </div>
            {selected && <p className="pg-newrun-task-text">{excerpt(selected.prompt, 320)}</p>}
          </div>
        ) : (
          <Textarea id="goal" label="Goal" autoFocus rows={6} value={goal} onChange={(e) => setGoal(e.target.value)}
            placeholder="Describe the result you want, any constraints and how to check it."
            hint="Free text. The charter step turns it into done checks you can read before the work starts." />
        )}

        <Input label="Budget (USD)" inputMode="decimal" className="pg-newrun-budget" value={budget}
          onChange={(e) => setBudget(e.target.value)} placeholder={DEFAULT_BUDGET_USD.toFixed(2)}
          error={badBudget ? "Enter an amount in dollars, more than 0." : undefined}
          hint={`The whole run's money. Each unit's share is carved from it. Empty means the default ($${DEFAULT_BUDGET_USD.toFixed(2)}${demo ? " or the demo task's own" : ""}).`} />

        <div className={"pg-newrun-adv" + (advanced ? " is-open" : "")}>
          <button type="button" className="pg-newrun-adv-head" aria-expanded={advanced} aria-controls={advId} onClick={() => setAdvanced(!advanced)}>
            <Icon icon={ChevronRight} size={14} className="pg-newrun-adv-chev" />
            Advanced
            <span className="ui-faint pg-newrun-adv-meta">
              {ENGINE_LABEL[engine] ?? engine}{model.trim() ? ` · ${model.trim()}` : ""}{demo ? ` · ${task}` : ""}
            </span>
          </button>
          {advanced && (
            <div className="pg-newrun-adv-body" id={advId}>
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
              <Select label="Demo task" aria-label="Demo task" autoFocus={!!initialTask} value={task} onChange={(e) => chooseTask(e.target.value)}
                hint="Instead of a goal: a built-in task with hidden acceptance tests.">
                <option value="">None, use my goal</option>
                {meta?.tasks.map((t) => <option key={t} value={t}>{t}</option>)}
              </Select>
              {demo && (
                <div className="pg-newrun-gap">
                  <Checkbox label="Plant a gap" checked={gap} onChange={(e) => setGap(e.target.checked)} />
                  <span className="ui-field-hint">Demo aid: hides the tests for the last done check after the first round, so the audit has a real gap to catch.</span>
                </div>
              )}
            </div>
          )}
        </div>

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
