import type { ReactNode } from "react";
import { fmtCost } from "./format";

/** Spent against budget: a thin 4px bar plus mono "$0.31 / $1.00".
 *  Turns warn above 90% and err above 100%. `max` missing/0 → bar hidden, text shows value only. */
export function Meter({ value, max, format = fmtCost, label = "Spend against budget", showText = true, width, className, text }: {
  value: number | null | undefined;
  max: number | null | undefined;
  format?: (v: number | null | undefined) => string;
  label?: string;
  showText?: boolean;
  /** Bar width (default 96px; "100%" to fill). */
  width?: number | string;
  className?: string;
  /** Override the text after the bar. */
  text?: ReactNode;
}) {
  const v = value ?? 0;
  const ratio = max ? v / max : 0;
  const tone = !max ? "neutral" : ratio > 1 ? "err" : ratio > 0.9 ? "warn" : "ok";
  const pct = Math.round(ratio * 100);
  return (
    <span className={`ui-meter ui-meter-${tone}` + (width === "100%" ? " ui-meter-fluid" : "") + (className ? ` ${className}` : "")}>
      {max ? (
        <span
          className="ui-meter-track"
          role="meter"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={max}
          aria-valuenow={v}
          aria-valuetext={`${format(v)} of ${format(max)} (${pct}%)`}
          style={width === "100%" ? undefined : { width: width ?? 96 }}
        >
          <span className="ui-meter-fill" style={{ width: `${Math.min(100, Math.max(0, ratio * 100))}%` }} />
        </span>
      ) : null}
      {showText && (
        <span className="ui-meter-text ui-mono">
          {text ?? (max ? <>{format(value)} <span className="ui-faint">/ {format(max)}</span></> : format(value))}
        </span>
      )}
    </span>
  );
}
