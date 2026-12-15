// Pure formatting + status helpers (no React). The number formats reuse src/components/common.tsx
// so v1 and v2 show the same strings.
import { fmtCost, fmtDur, fmtNum } from "../components/common";

export { fmtCost, fmtDur, fmtNum };

export type Tone = "ok" | "warn" | "err" | "live" | "neutral";

const TONES: Record<string, Tone> = {
  done: "ok", ok: "ok", passed: "ok",
  needs_human: "warn", over_budget: "warn", budget_short: "warn", out_of_turns: "warn", bad_answer: "warn", usage_limited: "warn",
  failed: "err", timed_out: "err", auth_error: "err", infra_error: "err", cancelled: "err", guard_blocked: "err",
  running: "live",
};

/** Run/unit/task status → one of the four tones (DESIGN.md §1). null/undefined = still running.
 *  Statuses outside the table (pending, absorbed, …) are "neutral". */
export function statusTone(status: string | null | undefined): Tone {
  if (status == null) return "live";
  return TONES[status] ?? "neutral";
}

const LABELS: Record<string, string> = {
  done: "Done",
  ok: "Finished",
  passed: "Passed",
  running: "Running",
  needs_human: "Needs your answer",
  over_budget: "Over budget",
  budget_short: "Budget short",
  out_of_turns: "Out of turns",
  bad_answer: "Unusable answer",
  usage_limited: "Usage limit hit",
  failed: "Failed",
  timed_out: "Timed out",
  auth_error: "Sign-in error",
  infra_error: "Infrastructure error",
  cancelled: "Cancelled",
  guard_blocked: "Blocked by guard",
  pending: "Pending",
  queued: "Queued",
  absorbed: "Absorbed",
  rolled_back: "Rolled back",
  paused: "Paused at checkpoint",
};

/** Plain-language label for a status ("needs_human" → "Needs your answer"). */
export function statusLabel(status: string | null | undefined): string {
  const s = status ?? "running";
  if (LABELS[s]) return LABELS[s];
  const t = s.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/** A tooltip for statuses whose label alone could mislead. */
const HINTS: Record<string, string> = {
  budget_short: "Not enough budget left to reserve a task's share; not an overspend.",
  over_budget: "Spent more than the budget (the ledger's total is above it).",
};
export function statusHint(status: string | null | undefined): string | undefined {
  return status ? HINTS[status] : undefined;
}

/** Every status the UI knows, for filters and the style guide. */
export const ALL_STATUSES = [
  "running", "done", "ok", "passed", "needs_human", "over_budget", "budget_short", "out_of_turns", "bad_answer", "usage_limited",
  "failed", "timed_out", "auth_error", "infra_error", "cancelled", "guard_blocked",
] as const;

/** Compact token count: 950 → "950", 12_400 → "12.4k", 1_250_000 → "1.25M". */
export function fmtTokens(n: number | null | undefined): string {
  if (n == null) return "–";
  const a = Math.abs(n);
  if (a < 1000) return String(Math.round(n));
  if (a < 1e6) return (n / 1000).toFixed(a < 10_000 ? 2 : 1).replace(/\.?0+$/, "") + "k";
  return (n / 1e6).toFixed(2).replace(/\.?0+$/, "") + "M";
}

function toMs(t: string | number | Date): number {
  return t instanceof Date ? t.getTime() : typeof t === "number" ? t : Date.parse(t);
}

/** "now", "3m ago", "2h ago", "5d ago", "in 3m". */
export function relTime(t: string | number | Date | null | undefined, now = Date.now()): string {
  if (t == null) return "–";
  const ms = toMs(t);
  if (Number.isNaN(ms)) return "–";
  const diff = now - ms;
  const future = diff < 0;
  const s = Math.abs(diff) / 1000;
  let out: string;
  if (s < 45) return "just now";
  if (s < 3600) out = `${Math.max(1, Math.round(s / 60))}m`;
  else if (s < 86400) out = `${Math.round(s / 3600)}h`;
  else if (s < 86400 * 30) out = `${Math.round(s / 86400)}d`;
  else if (s < 86400 * 365) out = `${Math.round(s / (86400 * 30))}mo`;
  else out = `${Math.round(s / (86400 * 365))}y`;
  return future ? `in ${out}` : `${out} ago`;
}

/** Exact local time, for tooltips. */
export function exactTime(t: string | number | Date | null | undefined): string {
  if (t == null) return "–";
  const ms = toMs(t);
  if (Number.isNaN(ms)) return "–";
  return new Date(ms).toLocaleString(undefined, {
    year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

/** ISO string for tooltips and <time dateTime>. */
export function isoTime(t: string | number | Date | null | undefined): string {
  if (t == null) return "";
  const ms = toMs(t);
  return Number.isNaN(ms) ? "" : new Date(ms).toISOString();
}

/** Seconds between two timestamps (null if either is missing). */
export function secondsBetween(a: string | null | undefined, b: string | number | null | undefined): number | null {
  if (!a || b == null) return null;
  const d = (toMs(b) - toMs(a)) / 1000;
  return Number.isFinite(d) ? Math.max(0, d) : null;
}
