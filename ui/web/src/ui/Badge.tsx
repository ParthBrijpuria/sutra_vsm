import type { ReactNode } from "react";
import { statusHint, statusLabel, statusTone, type Tone } from "./format";

/** 8px status dot. Tone "live" pulses (stops under reduced motion). */
export function Dot({ tone = "neutral", label, className }: { tone?: Tone; label?: string; className?: string }) {
  return (
    <span
      className={`ui-dot ui-tone-${tone}` + (className ? ` ${className}` : "")}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    />
  );
}

/** Small 20px pill. Neutral, ok, warn, err or live. */
export function Badge({ tone = "neutral", children, dot, className, title }: {
  tone?: Tone; children: ReactNode; dot?: boolean; className?: string; title?: string;
}) {
  return (
    <span className={`ui-badge ui-tone-${tone}` + (className ? ` ${className}` : "")} title={title}>
      {dot && <Dot tone={tone} />}
      {children}
    </span>
  );
}

/** Run / unit / task status → tone + plain label ("Needs your answer") with a dot.
 *  `status` null/undefined means still running. Carries data-status for tests and styling. */
export function StatusBadge({ status, label, className }: {
  status: string | null | undefined; label?: string; className?: string;
}) {
  const tone = statusTone(status);
  return (
    <span
      className={`ui-badge ui-status ui-tone-${tone}` + (className ? ` ${className}` : "")}
      data-status={status ?? "running"}
      title={statusHint(status) ?? status ?? "running"}
    >
      <Dot tone={tone} />
      {label ?? statusLabel(status)}
    </span>
  );
}
