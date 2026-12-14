import { Fragment, type ReactNode } from "react";

/** Title, optional description and right-side actions, then children. Consistent spacing.
 *  `as="h2"` by default; pages use one `PageHeader` for their h1. */
export function Section({ title, description, actions, children, id, className, level = 2 }: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  id?: string;
  className?: string;
  level?: 2 | 3;
}) {
  const H = level === 2 ? "h2" : "h3";
  return (
    <section className={"ui-section" + (className ? ` ${className}` : "")} id={id} aria-labelledby={id && title ? `${id}-title` : undefined}>
      {(title != null || actions != null) && (
        <header className="ui-section-head">
          <div className="ui-section-titles">
            {title != null && <H className="ui-section-title" id={id ? `${id}-title` : undefined}>{title}</H>}
            {description != null && <p className="ui-section-desc">{description}</p>}
          </div>
          {actions != null && <div className="ui-section-actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

/** Page title block: 20px h1, optional sub-line and actions on the right. */
export function PageHeader({ title, description, actions, breadcrumb }: {
  title: ReactNode; description?: ReactNode; actions?: ReactNode; breadcrumb?: ReactNode;
}) {
  return (
    <header className="ui-pagehead">
      {breadcrumb != null && <div className="ui-breadcrumb">{breadcrumb}</div>}
      <div className="ui-pagehead-row">
        <div className="ui-section-titles">
          <h1 className="ui-pagehead-title">{title}</h1>
          {description != null && <p className="ui-section-desc">{description}</p>}
        </div>
        {actions != null && <div className="ui-section-actions">{actions}</div>}
      </div>
    </header>
  );
}

/** Max-width page frame with the standard gutter (24px, 16px under 720px). `wide` = full bleed. */
export function Page({ children, wide, className }: { children: ReactNode; wide?: boolean; className?: string }) {
  return <div className={"ui-page" + (wide ? " ui-page-wide" : "") + (className ? ` ${className}` : "")}>{children}</div>;
}

export type KeyValueItem = { label: ReactNode; value: ReactNode; mono?: boolean } | [ReactNode, ReactNode];

/** Two-column definition list for inspectors. Items: [label, value] pairs or {label, value, mono}. */
export function KeyValue({ items, className, labelWidth }: {
  items: (KeyValueItem | null | false | undefined)[]; className?: string; labelWidth?: number;
}) {
  return (
    <dl className={"ui-kv" + (className ? ` ${className}` : "")} style={labelWidth ? { gridTemplateColumns: `${labelWidth}px minmax(0,1fr)` } : undefined}>
      {items.filter(Boolean).map((it, i) => {
        const item = it as KeyValueItem;
        const [label, value, mono] = Array.isArray(item) ? [item[0], item[1], false] : [item.label, item.value, item.mono];
        return (
          <Fragment key={i}>
            <dt>{label}</dt>
            <dd className={mono ? "ui-mono" : undefined}>{value ?? "–"}</dd>
          </Fragment>
        );
      })}
    </dl>
  );
}
