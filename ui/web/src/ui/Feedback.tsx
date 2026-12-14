import type { CSSProperties, ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, XCircle, type LucideIcon } from "lucide-react";
import { Icon } from "./Icon";

export type CalloutTone = "info" | "ok" | "warn" | "err";
const CALLOUT_ICON: Record<CalloutTone, LucideIcon> = { info: Info, ok: CheckCircle2, warn: AlertTriangle, err: XCircle };

/** Info / warn / err strip with an icon, for questions, refusals and errors.
 *  err uses role="alert"; the others role="status". Put a Retry button in `action`. */
export function Callout({ tone = "info", title, children, action, icon, className }: {
  tone?: CalloutTone; title?: ReactNode; children?: ReactNode; action?: ReactNode; icon?: LucideIcon; className?: string;
}) {
  return (
    <div className={`ui-callout ui-callout-${tone}` + (className ? ` ${className}` : "")} role={tone === "err" ? "alert" : "status"}>
      <Icon icon={icon ?? CALLOUT_ICON[tone]} className="ui-callout-icon" />
      <div className="ui-callout-body">
        {title != null && <div className="ui-callout-title">{title}</div>}
        {children != null && <div className="ui-callout-text">{children}</div>}
      </div>
      {action != null && <div className="ui-callout-action">{action}</div>}
    </div>
  );
}

/** Quiet empty state: icon, one line, at most one action. */
export function EmptyState({ icon, title, description, action, className, compact }: {
  icon?: LucideIcon; title: ReactNode; description?: ReactNode; action?: ReactNode; className?: string;
  /** One-line inline variant for empty sections inside a tab. */
  compact?: boolean;
}) {
  return (
    <div className={"ui-empty" + (compact ? " ui-empty-compact" : "") + (className ? ` ${className}` : "")}>
      {icon && <span className="ui-empty-icon"><Icon icon={icon} size={compact ? 16 : 20} /></span>}
      <div className="ui-empty-title">{title}</div>
      {description != null && <div className="ui-empty-desc">{description}</div>}
      {action != null && <div className="ui-empty-action">{action}</div>}
    </div>
  );
}

/** Shimmer block. Pages render a skeleton of their own layout while loading. */
export function Skeleton({ width, height = 12, radius, className, style }: {
  width?: number | string; height?: number | string; radius?: number | string; className?: string; style?: CSSProperties;
}) {
  return (
    <span
      className={"ui-skeleton" + (className ? ` ${className}` : "")}
      aria-hidden
      style={{ width: width ?? "100%", height, borderRadius: radius, ...style }}
    />
  );
}

/** A few skeleton lines (last one shorter). */
export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <span className={"ui-skeleton-text" + (className ? ` ${className}` : "")} aria-hidden>
      {Array.from({ length: lines }, (_, i) => <Skeleton key={i} width={i === lines - 1 && lines > 1 ? "60%" : "100%"} />)}
    </span>
  );
}

/** Loading region wrapper: announces "Loading…" to screen readers while children show skeletons. */
export function Loading({ children, label = "Loading…" }: { children: ReactNode; label?: string }) {
  return (
    <div role="status" aria-live="polite" aria-busy="true" className="ui-loading">
      <span className="sr-only">{label}</span>
      {children}
    </div>
  );
}
