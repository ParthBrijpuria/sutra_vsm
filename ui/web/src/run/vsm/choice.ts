// The unit's own choice: work myself, hand out tasks, divide into viable units, ask for help or
// raise an alarm. New runs log `unit_choice` (S3) + `unit_choice_checked` (S5), one pair per
// attempt (docs/one_mode_plan.md). Old runs only have `unfold_decision` / `work_mode_chosen`;
// the choice is derived from those (execute → worked itself, delegate → handed out N tasks,
// unfold → divided into N units). Pure functions, no React.
import type { ChoiceAttempt, ChoiceRule, ChoiceTool, UnitChoice, VsmEvent } from "./types";

const TOOLS: ChoiceTool[] = ["work_myself", "hand_out", "divide", "ask_for_help", "raise_alarm"];
const LEGACY: Record<string, ChoiceTool> = { execute: "work_myself", delegate: "hand_out", unfold: "divide" };

const arr = (v: unknown): any[] => (Array.isArray(v) ? v : []);
const str = (v: unknown): string => (typeof v === "string" ? v : v == null ? "" : String(v));

export function asTool(v: unknown): ChoiceTool | null {
  const s = str(v);
  if ((TOOLS as string[]).includes(s)) return s as ChoiceTool;
  return LEGACY[s] ?? null;
}

function rules(v: unknown): ChoiceRule[] {
  return arr(v).map((r) => ({
    rule: str(r?.rule) || "rule",
    passed: r?.passed !== false,
    detail: str(r?.detail),
    hard: r?.hard !== false,
  }));
}

function countParts(v: unknown): number | null {
  if (Array.isArray(v)) return v.length;
  return typeof v === "number" ? v : null;
}

/** The unit an event's choice is about: data.unit_id, else the event's unit. */
export function choiceUnit(e: VsmEvent): string | null {
  return str(e.data?.unit_id) || e.unit_id;
}

/** Fold the new contract events of ONE unit (in log order) into its choices. */
export function choicesFromContract(events: VsmEvent[]): UnitChoice[] {
  const out: UnitChoice[] = [];
  let cur: UnitChoice | null = null;
  for (const e of events) {
    const d = e.data ?? {};
    if (e.type === "unit_choice") {
      const tool = asTool(d.tool);
      if (!tool) continue;
      const attempt = typeof d.attempt === "number" ? d.attempt : 1;
      const when = d.when === "mid_work" ? "mid_work" : "start";
      const by = str(d.by) || null;
      // A new decision starts at attempt 1, or when the moment or the asker changes.
      const kernelFallback = !!cur && cur.fallback && tool === "work_myself";
      if (!kernelFallback && (!cur || attempt <= 1 || cur.when !== when || cur.by !== by)) {
        cur = { when, by, attempts: [], final: null, fallback: false, parts: null, tasks: null, source: "unit_choice", seq: e.seq };
        out.push(cur);
      }
      if (kernelFallback && cur!.attempts.some((a) => a.tool === "work_myself" && a.accepted === true)) continue;
      cur!.attempts.push({
        attempt, tool, reason: str(d.reason), accepted: null, refused: null, rules: [], next: null,
        forced: d.forced === true, seq: e.seq, checkSeq: null,
      });
      if (!cur) continue;
      if (tool === "divide") cur.parts = countParts(d.parts) ?? cur.parts;
      if (tool === "hand_out") cur.tasks = countParts(d.tasks) ?? cur.tasks;
    } else if (e.type === "unit_choice_checked" && cur) {
      const attempt = typeof d.attempt === "number" ? d.attempt : cur.attempts.at(-1)?.attempt ?? 1;
      let a = [...cur.attempts].reverse().find((x) => x.attempt === attempt && x.accepted === null);
      const tool = asTool(d.tool);
      if (!a && d.next === "fallback" && tool) {
        // The kernel's fallback has no unit_choice of its own: it is logged as the kernel's.
        a = { attempt, tool, reason: "the kernel's fallback", accepted: null, refused: null, rules: [], next: null, forced: false, seq: e.seq, checkSeq: null };
        cur.attempts.push(a);
      }
      if (!a) continue;
      a.accepted = d.accepted === true;
      a.refused = d.accepted === true ? null : str(d.refused) || "refused";
      a.rules = rules(d.rules);
      a.next = d.next === "proceed" || d.next === "re_choose" || d.next === "fallback" ? d.next : null;
      a.checkSeq = e.seq;
      if (a.accepted) cur.final = a.tool;
      if (d.next === "fallback") {
        cur.fallback = true;
        if (tool && !a.accepted) cur.final = "work_myself";
      }
    }
  }
  for (const c of out) {
    if (c.final == null) {
      const last = c.attempts.at(-1);
      // Not checked yet (live): show what it chose, pending the kernel.
      if (last && last.accepted === null) c.final = null;
    }
  }
  return out;
}

/** "asked for unfold, but no unfold candidate passes its rules" → the refused tool + why. */
function legacyRefusal(reason: string): { tool: ChoiceTool; why: string } | null {
  const m = /asked for (execute|delegate|unfold),? but ([^)]+)/.exec(reason);
  if (!m) return null;
  return { tool: LEGACY[m[1]], why: m[2].trim() };
}

/** Derive a unit's start choice from the old events (no unit_choice in the log). */
export function choiceFromLegacy(events: VsmEvent[], taskCount: number | null, childCount: number | null): UnitChoice | null {
  const unfold = events.find((e) => e.type === "unfold_decision");
  const wm = events.find((e) => e.type === "work_mode_chosen");
  const src = wm ?? unfold;
  if (!src) return null;
  const chosenRaw = str(wm?.data?.mode ?? unfold?.data?.chosen);
  const tool = asTool(chosenRaw);
  if (!tool) return null;
  // The evaluator's line explains a divide; the work-mode line explains the rest more plainly.
  const reason = str(tool === "divide" || !wm ? unfold?.data?.reason ?? wm?.data?.reason : wm.data?.reason);
  const unfoldReason = str(unfold?.data?.reason);
  const candidates = arr(unfold?.data?.candidates);
  const chosen = candidates.find((c) => c?.chosen) ?? candidates.find((c) => asTool(c?.kind) === tool);
  const attempts: ChoiceAttempt[] = [];
  const refusal = legacyRefusal(unfoldReason) ?? legacyRefusal(str(wm?.data?.reason));
  const requested = asTool(wm?.data?.requested ?? unfold?.data?.requested);
  if (refusal && refusal.tool !== tool) {
    const failed = candidates.filter((c) => asTool(c?.kind) === refusal.tool).flatMap((c) => rules(c?.rules).filter((r) => !r.passed));
    attempts.push({
      attempt: 1, tool: refusal.tool, reason: "asked for it", accepted: false, refused: refusal.why,
      rules: failed, next: "re_choose", forced: true, seq: (unfold ?? src).seq, checkSeq: (unfold ?? src).seq,
    });
  }
  attempts.push({
    attempt: attempts.length + 1, tool, reason: plainReason(stripRefusal(reason)), accepted: true, refused: null,
    rules: rules(chosen?.rules), next: "proceed", forced: !refusal && requested === tool,
    seq: src.seq, checkSeq: src.seq,
  });
  const parts = tool === "divide" ? (arr(chosen?.children).length || childCount || null) : null;
  return {
    when: "start", by: null, attempts, final: tool, fallback: false, parts,
    tasks: tool === "hand_out" ? taskCount : null, source: "legacy", seq: src.seq,
  };
}

function stripRefusal(reason: string): string {
  return reason.replace(/\s*\(asked for [^)]*\)/, "").trim();
}

/** The kernel's evaluator text, said plainly. Unknown text is returned as it is. */
export function plainReason(reason: string): string {
  const r = reason.trim().replace(/[.;]\s*$/, "");
  let m = /^small job:.*?(\d+) done checks?/.exec(r);
  if (m) return `it is a small job (${m[1]} done check${m[1] === "1" ? "" : "s"})`;
  m = /^(\d+) done checks? across (\d+) files?; plan has width (\d+)/.exec(r);
  if (m) return `it has ${m[1]} done checks across ${m[2]} files and ${m[3]} can run side by side`;
  m = /^(.+?) wins with net ([+-]?[\d.]+)/.exec(r);
  if (m) return `it scored best of the options (net ${m[2]})`;
  m = /^asked for \w+; plan has width (\d+)/.exec(r);
  if (m) return `the plan lets ${m[1]} tasks run side by side`;
  return r;
}

const VERB: Record<ChoiceTool, (n: number | null) => string> = {
  work_myself: () => "worked itself",
  hand_out: (n) => (n ? `handed out ${n} task${n === 1 ? "" : "s"}` : "handed out tasks"),
  divide: (n) => (n ? `divided into ${n} viable unit${n === 1 ? "" : "s"}` : "divided into viable units"),
  ask_for_help: () => "asked for help",
  raise_alarm: () => "raised an alarm",
};

const INFINITIVE: Record<ChoiceTool, (n: number | null) => string> = {
  work_myself: () => "work itself",
  hand_out: (n) => (n ? `hand out ${n} task${n === 1 ? "" : "s"}` : "hand out tasks"),
  divide: (n) => (n ? `divide into ${n} viable unit${n === 1 ? "" : "s"}` : "divide into viable units"),
  ask_for_help: () => "ask for help",
  raise_alarm: () => "raise an alarm",
};

/** "handed out 5 tasks" */
export function toolPast(tool: ChoiceTool, n: number | null = null): string {
  return VERB[tool](n);
}

/** "hand out 5 tasks" */
export function toolVerb(tool: ChoiceTool, n: number | null = null): string {
  return INFINITIVE[tool](n);
}

/** Short tool label: "Work myself", "Hand out", "Divide". */
export const TOOL_LABEL: Record<ChoiceTool, string> = {
  work_myself: "Work myself", hand_out: "Hand out", divide: "Divide", ask_for_help: "Ask for help", raise_alarm: "Raise alarm",
};

export function choiceCount(c: UnitChoice): number | null {
  const t = c.final ?? c.attempts.at(-1)?.tool;
  return t === "divide" ? c.parts : t === "hand_out" ? c.tasks : null;
}

/** An agent's reason as a clause after "because": no leading capital (unless an acronym/id), no final stop
 *  (found live, 4c54ba5d: "because The evidence says … myself.."). */
export function clause(reason: string): string {
  const r = reason.trim().replace(/[.\s]+$/, "");
  return /^[A-Z][a-z]/.test(r) ? r[0].toLowerCase() + r.slice(1) : r;
}

/** One line: "chose to divide into 3 viable units because …" (or "worked itself because …"). */
export function choiceSentence(c: UnitChoice): string {
  const last = c.attempts.at(-1);
  if (!last) return "";
  const tool = c.final ?? last.tool;
  const n = choiceCount(c);
  const accepted = c.attempts.find((a) => a.tool === tool && a.accepted) ?? last;
  const because = accepted.reason && accepted.reason !== "the kernel's fallback" ? ` because ${clause(accepted.reason)}` : "";
  const mid = c.when === "mid_work" ? (c.by ? `mid-work, ${c.by} ` : "mid-work, it ") : "";
  if (c.fallback) return `${mid}fell back to working itself after the kernel refused ${c.attempts.length - 1} choice${c.attempts.length === 2 ? "" : "s"}`;
  if (c.final == null) return `${mid}chose to ${toolVerb(tool, n)}${because} (the kernel is checking it)`;
  if (tool === "work_myself") return `${mid}${mid ? "chose to work itself" : "worked itself"}${because}`;
  return `${mid}chose to ${toolVerb(tool, n)}${because}`;
}
