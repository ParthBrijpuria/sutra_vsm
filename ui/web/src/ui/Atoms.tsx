// Formatting atoms: mono, tabular numbers, exact values in tooltips.
import { useEffect, useState } from "react";
import { exactTime, fmtCost, fmtDur, fmtNum, fmtTokens, isoTime, relTime } from "./format";
import { toast } from "./Toast";
import { Tooltip } from "./Tooltip";

/** "$0.315" (3 decimals under $1). Tooltip shows more precision. */
export function Money({ value, className }: { value: number | null | undefined; className?: string }) {
  const text = fmtCost(value);
  return value == null ? <span className={cls("ui-mono ui-faint", className)}>–</span> : (
    <Tooltip content={`$${value.toFixed(4)}`} mono>
      <span className={cls("ui-mono", className)}>{text}</span>
    </Tooltip>
  );
}

/** "6m 12s" / "41.3s". Input in seconds. */
export function Duration({ seconds, className }: { seconds: number | null | undefined; className?: string }) {
  return <span className={cls("ui-mono", className)}>{fmtDur(seconds)}</span>;
}

/** Compact token count ("12.4k") with the exact number in the tooltip. */
export function Tokens({ value, className, suffix }: { value: number | null | undefined; className?: string; suffix?: string }) {
  if (value == null) return <span className={cls("ui-mono ui-faint", className)}>–</span>;
  return (
    <Tooltip content={`${fmtNum(value)} tokens`} mono>
      <span className={cls("ui-mono", className)}>{fmtTokens(value)}{suffix ? ` ${suffix}` : ""}</span>
    </Tooltip>
  );
}

/** Mono id truncated to 8 characters; click copies the full id and shows a toast. */
export function Id({ value, length = 8, copy = true, className }: { value: string; length?: number; copy?: boolean; className?: string }) {
  const shown = value.length > length ? value.slice(0, length) : value;
  if (!copy) return <span className={cls("ui-mono ui-id", className)} title={value}>{shown}</span>;
  return (
    <Tooltip content={<>{value}<br /><span className="ui-faint">Click to copy</span></>} mono>
      <button
        type="button"
        className={cls("ui-id ui-id-copy ui-mono", className)}
        aria-label={`Copy id ${value}`}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          copyText(value).then(
            () => toast({ title: "Copied to clipboard", description: value, tone: "ok" }),
            () => toast({ title: "Couldn’t copy", description: value, tone: "err" }),
          );
        }}
      >
        {shown}
      </button>
    </Tooltip>
  );
}

/** Copy text to the clipboard (falls back to a hidden textarea). */
export async function copyText(text: string): Promise<void> {
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  if (!ok) throw new Error("copy failed");
}

/** Re-render every `ms` (default 30s) while mounted. Returns Date.now(). */
export function useNow(ms = 30_000, enabled = true): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms, enabled]);
  return now;
}

/** "3m ago", with the exact local time and ISO string in the tooltip. Updates every 30s. */
export function RelTime({ value, className }: { value: string | number | Date | null | undefined; className?: string }) {
  const now = useNow(30_000, value != null);
  if (value == null) return <span className={cls("ui-faint", className)}>–</span>;
  const iso = isoTime(value);
  return (
    <Tooltip content={<>{exactTime(value)}<br /><span className="ui-faint">{iso}</span></>} mono>
      <time className={cls("ui-reltime", className)} dateTime={iso} tabIndex={0}>{relTime(value, now)}</time>
    </Tooltip>
  );
}

function cls(base: string, extra?: string) {
  return extra ? `${base} ${extra}` : base;
}
