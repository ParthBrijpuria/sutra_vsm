import type { ReactNode } from "react";

export const STATUSES = ["done", "needs_human", "failed", "guard_blocked", "ok", "bad_answer", "over_budget", "budget_short", "out_of_turns", "timed_out",
  "usage_limited", "auth_error", "infra_error"] as const;

/** One colour per status (CSS var --st-<status>); null = running. */
export function StatusBadge({ status }: { status: string | null | undefined }) {
  const s = status ?? "running";
  return (
    <span className={`badge st-${s}`} title={s}>
      <span className="dot" />
      {s.replace(/_/g, " ")}
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function fmtCost(v: number | null | undefined) {
  return v == null ? "–" : `$${v.toFixed(v < 1 ? 3 : 2)}`;
}

export function fmtNum(v: number | null | undefined) {
  return v == null ? "–" : v.toLocaleString();
}

export function fmtDur(s: number | null | undefined) {
  if (s == null) return "–";
  return s < 60 ? `${s.toFixed(1)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}

export function fmtTime(iso: string | null | undefined) {
  if (!iso) return "–";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function short(id: string) {
  return id.slice(0, 8);
}

export function runLabel(task?: string | null, title?: string | null) {
  return task === "goal" ? title || "Untitled goal" : task;
}

export const AUDIT_ONLY = "No hidden tests — unit audit only";
