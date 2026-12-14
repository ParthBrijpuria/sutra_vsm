import { useRef, type KeyboardEvent, type ReactNode } from "react";

export interface TabItem {
  id: string;
  label: ReactNode;
  /** Routed tabs: each tab is a link (`#/runs/<id>/timeline`), not local state. */
  href: string;
  count?: number | null;
  disabled?: boolean;
}

/** Underline tabs (Vercel style): accent 2px underline on the selected tab, optional counts.
 *  Rendered as a <nav> of links with aria-current="page". Arrow keys move focus between tabs. */
export function Tabs({ items, current, label = "Tabs", className, trailing }: {
  items: TabItem[];
  current: string;
  label?: string;
  className?: string;
  /** Right-aligned content on the tab row (e.g. a view toggle). */
  trailing?: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const links = Array.from(ref.current?.querySelectorAll<HTMLAnchorElement>("a.ui-tab:not([aria-disabled=true])") ?? []);
    const i = links.indexOf(document.activeElement as HTMLAnchorElement);
    if (i < 0) return;
    e.preventDefault();
    links[(i + (e.key === "ArrowRight" ? 1 : -1) + links.length) % links.length]?.focus();
  };
  return (
    <nav className={"ui-tabs" + (className ? ` ${className}` : "")} aria-label={label}>
      <div className="ui-tabs-list" ref={ref} onKeyDown={onKey}>
        {items.map((t) => {
          const on = t.id === current;
          return (
            <a
              key={t.id}
              href={t.disabled ? undefined : t.href}
              className={"ui-tab" + (on ? " is-active" : "")}
              aria-current={on ? "page" : undefined}
              aria-disabled={t.disabled || undefined}
              data-tab={t.id}
            >
              <span className="ui-tab-label">{t.label}</span>
              {t.count != null && t.count > 0 && <span className="ui-tab-count">{t.count}</span>}
            </a>
          );
        })}
      </div>
      {trailing != null && <div className="ui-tabs-trailing">{trailing}</div>}
    </nav>
  );
}

export interface SegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  icon?: ReactNode;
  disabled?: boolean;
  /** aria-label when `label` is icon-only. */
  ariaLabel?: string;
}

/** Small segmented control for view toggles (List / Canvas, Tree / Graph). */
export function Segmented<T extends string>({ options, value, onChange, label, size = "sm", className }: {
  options: SegmentedOption<T>[];
  value: T;
  onChange: (v: T) => void;
  label: string;
  size?: "sm" | "md";
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const enabled = options.filter((o) => !o.disabled);
    const i = enabled.findIndex((o) => o.value === value);
    const next = enabled[(i + (e.key === "ArrowRight" ? 1 : -1) + enabled.length) % enabled.length];
    if (!next) return;
    e.preventDefault();
    onChange(next.value);
    requestAnimationFrame(() => ref.current?.querySelector<HTMLButtonElement>(`[data-value="${next.value}"]`)?.focus());
  };
  return (
    <div ref={ref} className={`ui-seg ui-seg-${size}` + (className ? ` ${className}` : "")} role="radiogroup" aria-label={label} onKeyDown={onKey}>
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            aria-label={o.ariaLabel}
            tabIndex={on ? 0 : -1}
            disabled={o.disabled}
            data-value={o.value}
            className={"ui-seg-item" + (on ? " is-active" : "")}
            onClick={() => onChange(o.value)}
          >
            {o.icon}
            {o.label != null && o.label !== "" && <span>{o.label}</span>}
          </button>
        );
      })}
    </div>
  );
}
