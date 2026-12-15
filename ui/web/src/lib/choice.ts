// One mode: how the UI words a unit's own choice (work_myself, hand_out, divide, ask_for_help,
// raise_alarm). Old runs only carry the kernel's structure word (execute / delegate / unfold, in
// work_mode_chosen, unfold_decision and the runs row); they map onto the same three tools, so
// every page says "worked itself / handed out / divided" and nothing says "mode". Pure, no React.
import type { RunRow } from "../api";
import type { STag } from "./stag";

export type ChoiceTool = "work_myself" | "hand_out" | "divide" | "ask_for_help" | "raise_alarm";
export const CHOICE_TOOLS: ChoiceTool[] = ["work_myself", "hand_out", "divide", "ask_for_help", "raise_alarm"];

const FROM_OLD: Record<string, ChoiceTool> = { execute: "work_myself", delegate: "hand_out", unfold: "divide" };

/** A tool name from either vocabulary: "unfold" → "divide", "hand_out" → "hand_out", unknown → null. */
export function toolOf(word: string | null | undefined): ChoiceTool | null {
  if (!word) return null;
  if ((CHOICE_TOOLS as string[]).includes(word)) return word as ChoiceTool;
  if (FROM_OLD[word]) return FROM_OLD[word];
  if (word.startsWith("unfold")) return "divide"; // candidate names: "unfold 3 (by area)"
  return null;
}

/** Short tag for trees and tables: "itself", "hands out", "divides". */
export const TOOL_TAG: Record<ChoiceTool, string> = {
  work_myself: "itself", hand_out: "hands out", divide: "divides", ask_for_help: "asks for help", raise_alarm: "alarm",
};

/** Filter / legend label: "Worked itself", "Handed out tasks", "Divided into units". */
export const TOOL_LABEL: Record<ChoiceTool, string> = {
  work_myself: "Worked itself", hand_out: "Handed out tasks", divide: "Divided into units",
  ask_for_help: "Asked for help", raise_alarm: "Raised an alarm",
};

/** The short word for a structure from either vocabulary; falls back to the word itself. */
export function choiceTag(word: string | null | undefined): string {
  const t = toolOf(word);
  return t ? TOOL_TAG[t] : word ?? "";
}

const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

/** The verb phrase after "u-xxx chose to …" / "worked itself":
 *  divide 3 → "divide into 3 viable units", hand_out 5 → "hand out 5 tasks", work_myself → "do the work itself". */
export function choicePhrase(tool: ChoiceTool | null, n?: number | null): string {
  switch (tool) {
    case "divide": return n ? `divide into ${plural(n, "viable unit")}` : "divide into viable units";
    case "hand_out": return n ? `hand out ${plural(n, "task")}` : "hand out tasks";
    case "work_myself": return "do the work itself";
    case "ask_for_help": return "ask for help";
    case "raise_alarm": return "raise an alarm";
    default: return "choose";
  }
}

/** A finished choice, past tense: "divided into 3 viable units", "handed out 5 tasks", "worked itself". */
export function choicePast(tool: ChoiceTool | null, n?: number | null): string {
  switch (tool) {
    case "divide": return n ? `divided into ${plural(n, "viable unit")}` : "divided into viable units";
    case "hand_out": return n ? `handed out ${plural(n, "task")}` : "handed out tasks";
    case "work_myself": return "worked itself";
    case "ask_for_help": return "asked for help";
    case "raise_alarm": return "raised an alarm";
    default: return "chose";
  }
}

/** The root's choice for the runs list: plain runs (Stage 0) have none. */
export function rowTool(r: Pick<RunRow, "mode" | "work_mode">): ChoiceTool | "plain" | null {
  if (r.mode === "plain") return "plain";
  return toolOf(r.work_mode) ?? (r.mode === "unit" ? "work_myself" : null);
}

/** Which VSM systems were active in a run, for the run card glyph.
 *  Exact when the row carries `systems` (a list of S-tags folded from the run's events by the index).
 *  Otherwise an estimate from the row, what every unit run does:
 *  - S5 charter, S3 budget and its choice, S1 work and S3* audit, always;
 *  - S2 (plan, contracts, interface registry) when it handed out tasks or divided;
 *  - S4 (activity model, drivers) when it divided;
 *  - the algedonic dot only from the exact list (the row has no alarm count).
 *  Plain runs (Stage 0) are one agent call: S1 only. */
export function rowSystems(r: Pick<RunRow, "mode" | "work_mode" | "units" | "tasks" | "systems">): { active: STag[]; exact: boolean } {
  if (Array.isArray(r.systems)) return { active: r.systems as STag[], exact: true };
  const tool = rowTool(r);
  if (tool === "plain" || tool == null) return { active: ["S1"], exact: false };
  const on = new Set<STag>(["S5", "S3", "S3*", "S1"]);
  const divided = tool === "divide" || (r.units ?? 0) > 1;
  if (divided || tool === "hand_out" || (r.tasks ?? 0) > 0) on.add("S2");
  if (divided) on.add("S4");
  return { active: [...on], exact: false };
}
