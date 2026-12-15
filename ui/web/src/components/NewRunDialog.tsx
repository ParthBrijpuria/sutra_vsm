// New run (#/new, #/new/<task>): a fresh page, like a new chat. One question, one composer box with
// the goal, and the budget / engine as chips riding on it; Start is the page's one blue action. One mode: a run is just a goal and a budget. Each unit decides for itself whether to
// do the work, hand out tasks or divide, so there is nothing to pick here. Engine, model and the demo
// tasks (with the plant-a-gap aid) sit under Advanced. #/new/<task> opens with that demo task chosen.
import { useEffect, useId, useState } from "react";
import { ArrowUp, SlidersHorizontal } from "lucide-react";
import { api, type Engine, type Meta, type TaskInfo } from "../api";
import { go } from "../lib/router";
import { Badge, Button, Callout, Checkbox, Field, Icon, Input, Kbd, Segmented, Select, Textarea } from "../ui";
import "./newrun.css";
import { excerpt } from "../pages/Prose";
import { runLabel } from "./common";
import "../pages/pages.css";

const ENGINE_LABEL: Record<string, string> = { claude: "Claude Code", codex: "Codex" };
/** kernel/tasks.py Limits.max_budget_usd: what a goal gets when the field is left empty. */
export const DEFAULT_BUDGET_USD = 2;
/** kernel/unit_runner.py MAX_RUN_USD: the server refuses a bigger run budget. */
export const MAX_BUDGET_USD = 20;

/** "" → undefined (the default); a positive finite number → that; anything else → NaN (invalid). */
export function parseBudget(text: string): number | undefined {
  const t = text.trim().replace(/^\$/, "");
  if (!t) return undefined;
  const n = Number(t);
  return Number.isFinite(n) && n > 0 ? Math.round(n * 100) / 100 : NaN;
}

/** The New run page. (Named NewRunDialog for older imports; `NewRunPage` is the same component.) */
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
  const tooBig = usd != null && usd > MAX_BUDGET_USD;
  const ready = !!provider?.available && (demo ? !!meta?.tasks.includes(task) : !!goal.trim()) && !badBudget && !tooBig && !busy;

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
  const demos = (meta?.tasks ?? []).slice(0, 6);

  return (
    <div className="pg-newrun" onKeyDown={(e) => {
      if ((e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing && e.key === "Enter" && ready) { e.preventDefault(); start(); }
    }}>
      <div className="pg-nr-center">
        <h1 className="pg-nr-title">What should Sutra build?</h1>

        <div className="pg-nr-composer">
          {demo ? (
            <div className="pg-newrun-task" data-testid="newrun-demo">
              <div className="pg-newrun-task-head">
                <b>{task}</b>
                {selected && (
                  <span className="pg-badges">
                    <Badge>{selected.size}</Badge>
                    <Badge>{selected.language}</Badge>
                    {selected.has_acceptance ? <Badge>Hidden tests</Badge> : <Badge>Tests TODO</Badge>}
                  </span>
                )}
                <Button size="sm" variant="ghost" className="pg-newrun-usegoal" onClick={() => chooseTask("")}>Use my own goal</Button>
              </div>
              {selected && <p className="pg-newrun-task-text">{excerpt(selected.prompt, 320)}</p>}
            </div>
          ) : (
            <Textarea id="goal" aria-label="Goal" autoFocus rows={3} value={goal} onChange={(e) => setGoal(e.target.value)}
              className="pg-nr-goal" placeholder="Describe the result you want, any constraints and how to check it." />
          )}

          <div className="pg-nr-bar">
            <label className="pg-nr-chip pg-nr-budget" title="The whole run's money. Each unit's share is carved from it.">
              <span aria-hidden>$</span>
              <Input aria-label="Budget (USD)" inputMode="decimal" size="sm" className="pg-newrun-budget" value={budget}
                onChange={(e) => setBudget(e.target.value)} placeholder={DEFAULT_BUDGET_USD.toFixed(2)} aria-invalid={badBudget || undefined} />
              <span>budget</span>
            </label>
            <button type="button" className={"pg-nr-chip pg-newrun-adv-head" + (advanced ? " is-open" : "")} aria-expanded={advanced} aria-controls={advId}
              onClick={() => setAdvanced(!advanced)}>
              <Icon icon={SlidersHorizontal} size={14} />
              <span>Advanced</span>
              <span className="pg-newrun-adv-meta">{ENGINE_LABEL[engine] ?? engine}{model.trim() ? ` · ${model.trim()}` : ""}</span>
            </button>
            <span className="pg-nr-spacer" />
            <span className="pg-newrun-kbd ui-faint"><Kbd keys={["Mod", "↵"]} /></span>
            <Button variant="primary" className="pg-newrun-start" disabled={!ready} loading={busy} onClick={start}
              iconRight={busy ? undefined : <Icon icon={ArrowUp} size={14} />}>
              {busy ? "Starting…" : "Start"}
            </Button>
          </div>
        </div>

        {badBudget && <div className="ui-field-error pg-nr-error" role="alert">Enter an amount in dollars, more than 0.</div>}
        {tooBig && <div className="ui-field-error pg-nr-error" role="alert">A run can have at most ${MAX_BUDGET_USD}.</div>}
        {err && <Callout tone="err">{err}</Callout>}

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

        <p className="pg-newrun-desc">
          Sutra drafts a charter first; each unit decides whether to do the work itself, hand out tasks, or divide into
          sub-units; the kernel enforces the limits. Empty budget means ${DEFAULT_BUDGET_USD.toFixed(2)}{demo ? " or the demo task's own" : ""}.
        </p>

        {!demo && demos.length > 0 && (
          <div className="pg-nr-demos">
            <span className="ui-faint">Or try a demo task</span>
            {demos.map((t) => <button key={t} type="button" className="pg-nr-chip pg-nr-demo" onClick={() => chooseTask(t)}>{t}</button>)}
          </div>
        )}

        {meta && meta.active.length > 0 && (
          <Callout tone="warn" title="A run is in progress">
            {runLabel(meta.active[0].task, meta.active[0].title) ?? meta.active[0].run_id}. Sutra runs one at a time.
          </Callout>
        )}
        {onCancel && <Button variant="ghost" size="sm" onClick={onCancel}>Cancel</Button>}
      </div>
    </div>
  );
}

export { NewRunDialog as NewRunPage };
