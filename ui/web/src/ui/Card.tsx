import type { HTMLAttributes, ReactNode } from "react";
import type { Tone } from "./format";

/** Flat card: 1px border, 8px radius, no shadow. Hover darkens only the border.
 *  `href` makes the whole card a link. `padding={false}` for edge-to-edge content (tables, lists). */
export function Card({ href, children, className, padding = true, title, ...rest }: {
  href?: string;
  children: ReactNode;
  className?: string;
  padding?: boolean;
  /** Optional header line inside the card (16px section title). */
  title?: ReactNode;
} & Omit<HTMLAttributes<HTMLElement>, "title">) {
  const cls = "ui-card" + (href ? " ui-card-link" : "") + (padding ? "" : " ui-card-flush") + (className ? ` ${className}` : "");
  const inner = (
    <>
      {title != null && <div className="ui-card-title">{title}</div>}
      {children}
    </>
  );
  if (href) return <a href={href} className={cls} {...(rest as HTMLAttributes<HTMLAnchorElement>)}>{inner}</a>;
  return <div className={cls} {...rest}>{inner}</div>;
}

/** KPI: label (12, muted), value (32, mono), optional delta or sub-line. */
export function Stat({ label, value, sub, delta, href, className }: {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  delta?: { value: ReactNode; tone?: Tone };
  href?: string;
  className?: string;
}) {
  return (
    <Card href={href} className={"ui-stat" + (className ? ` ${className}` : "")}>
      <div className="ui-stat-label">{label}</div>
      <div className="ui-stat-value">{value}</div>
      {(sub != null || delta) && (
        <div className="ui-stat-sub">
          {delta && <span className={`ui-stat-delta ui-tone-${delta.tone ?? "neutral"}`}>{delta.value}</span>}
          {sub}
        </div>
      )}
    </Card>
  );
}
