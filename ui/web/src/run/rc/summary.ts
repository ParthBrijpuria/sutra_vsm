// "What happened": a plain summary of a run, built in code from its events and report (no LLM).
// DESIGN.md §4.3. Each line is one fact: the root's choice, children, restructures, audit, outcome.
import type { RunDetail, VsmEvent } from "../../api";
import { traceChanges } from "../../lib/restructure";
import { choicePhrase, toolOf } from "../../lib/choice";
import { indexUnits, shortUnit, unitMode, unitTitle, unitTasks, type UnitIndex } from "./model";

export type Tone = "ok" | "warn" | "err" | "neutral";
export interface SummaryLine {
  key: "mode" | "children" | "restructure" | "integration" | "human" | "alarm" | "audit" | "outcome";
  text: string;
  tone?: Tone;
}

const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const listText = (xs: string[]) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
const signed = (n: number) => (n >= 0 ? "+" : "−") + Math.abs(n).toFixed(2);

export function whatHappened(detail: RunDetail, events: VsmEvent[]): SummaryLine[] {
  const u = detail.unit;
  const out: SummaryLine[] = [];
  const finished = [...events].reverse().find((e) => e.type === "run_finished");
  if (!u) {
    out.push({ key: "mode", text: "A plain run: one agent call, no unit organisation." });
    if (finished) out.push(outcome(finished));
    return out;
  }
  const idx = indexUnits(u);
  const root = u.unit_id;
  const mode = unitMode(u);
  const wm = u.work_mode;
  const asked = wm && wm.requested && wm.requested !== "auto" && wm.requested !== wm.mode ? ` (the run asked to ${choicePhrase(toolOf(wm.requested))})` : "";

  // 1. The root's choice: divide, hand out or work itself.
  if (mode === "unfold") {
    const kids = u.children ?? [];
    const titles = kids.map((c) => `${shortUnit(c.unit_id, root)} ${unitTitle(idx, c.unit_id)}`);
    const chosen = u.org?.decision?.candidates.find((c) => c.chosen);
    out.push({
      key: "mode",
      text: `The root divided into ${plural(kids.length, "viable unit")}${titles.length ? ` (${listText(titles)})` : ""}${asked}.` +
        (chosen ? ` The best-scored split was “${chosen.name.replace(/^unfold\b\s*/, "divide ")}” with net ${signed(chosen.net)}.` : ""),
    });
  } else if (mode === "delegate") {
    const tasks = unitTasks(u);
    const width = (u.taskgraph as { width?: number } | null | undefined)?.width;
    const workers = new Set((u.lanes ?? []).map((l) => l.worker)).size;
    out.push({
      key: "mode",
      text: `The root handed out ${plural(tasks.length, "task")}${asked}: a planner split the work` +
        `${width ? ` (width ${width})` : ""}${workers ? `, run by ${plural(workers, "parallel worker")}` : ""}.`,
    });
  } else {
    out.push({ key: "mode", text: `The root worked itself: one worker did the work directly${asked}.` });
  }

  // 2. What the children did (divided runs, any depth).
  if (mode === "unfold") out.push(...children(idx, events));

  // 3. Restructures (Stage 5).
  const { chains } = traceChanges(events);
  if (chains.length) {
    const parts = chains.map((c) => {
      const last = [...c.steps].reverse().find((s) => s.type.startsWith("restructure_") || s.type === "diagnosis");
      const op = String(last?.data?.op ?? last?.data?.plan?.op ?? last?.data?.operation?.op ?? "").replaceAll("_", " ");
      const unit = shortUnit(last?.data?.unit_id ?? last?.unit_id, root);
      return `${op || "a local fix"} on ${unit}: ${c.outcome.toLowerCase()}`;
    });
    const rolled = chains.some((c) => c.outcome === "Rolled back");
    out.push({ key: "restructure", text: `${plural(chains.length, "restructuring decision")}: ${parts.join("; ")}.`, tone: rolled ? "warn" : "neutral" });
  }

  // 4. Integration and parent fixes.
  const fixes = events.filter((e) => e.type === "parent_fix" && e.unit_id === root);
  const rounds = u.org?.integration?.length ?? events.filter((e) => e.type === "integration_round" && e.unit_id === root).length;
  if (rounds || fixes.length) {
    out.push({
      key: "integration",
      text: `The integration audit asked for fixes in ${plural(rounds || fixes.length, "round")}` +
        (fixes.length ? `; the root fixed files itself ${fixes.length === 1 ? "once" : `${fixes.length} times`}.` : "."),
    });
  }

  // 5. Human questions.
  const asks = events.filter((e) => e.type === "needs_human");
  const answers = events.filter((e) => e.type === "human_answer");
  if (asks.length || u.questions.length) {
    const qn = asks.reduce((n, e) => n + ((e.data.questions as unknown[])?.length ?? 1), 0) || u.questions.length;
    out.push({
      key: "human",
      text: `It stopped to ask you ${plural(qn, "question")}` + (answers.length || u.answers.length ? " and resumed with your answer." : "; waiting for your answer."),
      tone: u.status === "needs_human" ? "warn" : "neutral",
    });
  }

  // 6. Alarms.
  const alarms = events.filter((e) => e.type === "alarm_raised");
  if (alarms.length) {
    const first = alarms[0].data;
    out.push({
      key: "alarm",
      text: `${plural(alarms.length, "alarm")} raised` + (first?.text ? ` (first: ${first.type ? first.type + ", " : ""}${String(first.text).replace(/\.$/, "")} on ${shortUnit(first.unit_id, root)})` : "") + ".",
      tone: "warn",
    });
  }

  // 7. The root audit.
  const report = u.report;
  const verdicts = u.verdicts;
  if (report?.audit || verdicts.length) {
    const passed = report?.audit?.passed ?? verdicts.at(-1)?.passed ?? null;
    const rework = report?.audit?.rework_rounds ?? Math.max(0, verdicts.length - 1);
    out.push({
      key: "audit",
      text: passed == null ? "The audit is still running."
        : passed ? `The audit passed${rework ? ` after ${plural(rework, "rework round")}` : " on the first round"}.`
        : `The audit failed${rework ? ` after ${plural(rework, "rework round")}` : ""}.`,
      tone: passed == null ? "neutral" : passed ? "ok" : "err",
    });
  }

  // 8. Outcome.
  if (finished) out.push(outcome(finished));
  else out.push({ key: "outcome", text: u.status === "needs_human" ? "Paused: waiting for your answer." : "Still running.", tone: "neutral" });
  return out;
}

function outcome(e: VsmEvent): SummaryLine {
  const s = String(e.data.status ?? "");
  const detail = e.data.detail ? `: ${String(e.data.detail)}` : "";
  const tone: Tone = s === "done" || s === "ok" ? "ok" : s === "needs_human" ? "warn" : "err";
  const word = s === "done" || s === "ok" ? "Finished" : s.replaceAll("_", " ");
  return { key: "outcome", text: `Outcome: ${word.charAt(0).toUpperCase() + word.slice(1)}${detail}.`, tone };
}

function children(idx: UnitIndex, events: VsmEvent[]): SummaryLine[] {
  const root = idx.root!.unit_id;
  const kids = idx.list.filter((x) => x !== idx.root);
  if (!kids.length) return [];
  const byMode = new Map<string, string[]>();
  for (const k of kids) {
    const m = unitMode(k);
    byMode.set(m, [...(byMode.get(m) ?? []), shortUnit(k.unit_id, root)]);
  }
  const verbs: Record<string, [string, string]> = {
    delegate: ["handed out tasks to parallel workers", "handed out tasks to parallel workers"],
    execute: ["worked itself", "worked themselves"],
    unfold: ["divided again", "divided again"],
  };
  const parts = [...byMode].map(([m, ids]) => `${listText(ids)} ${verbs[m]?.[ids.length === 1 ? 0 : 1] ?? m}`);
  const failed = kids.filter((k) => !["done", "ok", "absorbed"].includes(k.status));
  const lines: SummaryLine[] = [{
    key: "children",
    text: `${parts.join("; ")}. ` + (failed.length
      ? `${listText(failed.map((k) => `${shortUnit(k.unit_id, root)} ended ${k.status.replaceAll("_", " ")}`))}.`
      : `${kids.length === 1 ? "The child" : `All ${kids.length} children`} finished.`),
    tone: failed.length ? "warn" : "neutral",
  }];
  const decisions = events.filter((e) => e.type === "child_decision");
  if (decisions.length) {
    lines.push({
      key: "children",
      text: decisions.map((e) => `${shortUnit(e.data.unit_id, root)} ${e.data.action === "retry" ? "was retried" : e.data.action === "absorb" ? "was absorbed by its parent" : "failed"}`).join("; ") + ".",
      tone: "warn",
    });
  }
  return lines;
}
