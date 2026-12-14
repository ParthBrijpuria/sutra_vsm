import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Kbd } from "./Kbd";

export interface MenuTriggerProps {
  "aria-expanded": boolean;
  "aria-haspopup": "menu" | "dialog";
  "aria-controls": string;
  onClick: () => void;
}

/** Anchored popover (fades and scales in). Closes on outside click, Esc, or selecting an item.
 *  `trigger` receives the props to spread on your button. Use `MenuItem`s inside for a menu. */
export function Menu({ trigger, children, align = "end", width = 240, label, kind = "menu", className }: {
  trigger: (p: MenuTriggerProps) => ReactNode;
  children: ReactNode | ((close: () => void) => ReactNode);
  align?: "start" | "end";
  width?: number;
  label?: string;
  /** "dialog" for free-form popovers (no arrow-key menu behaviour). */
  kind?: "menu" | "dialog";
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const wrap = useRef<HTMLDivElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const close = () => setOpen(false);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        wrap.current?.querySelector<HTMLElement>("[aria-haspopup]")?.focus();
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    requestAnimationFrame(() => pop.current?.querySelector<HTMLElement>(".ui-menu-item:not([disabled])")?.focus());
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);

  const onKey = (e: KeyboardEvent) => {
    if (kind !== "menu" || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
    const items = Array.from(pop.current?.querySelectorAll<HTMLElement>(".ui-menu-item:not([disabled])") ?? []);
    const i = items.indexOf(document.activeElement as HTMLElement);
    e.preventDefault();
    items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
  };

  return (
    <div className={"ui-menu-wrap" + (className ? ` ${className}` : "")} ref={wrap}>
      {trigger({ "aria-expanded": open, "aria-haspopup": kind, "aria-controls": id, onClick: () => setOpen((o) => !o) })}
      {open && (
        <div
          ref={pop}
          id={id}
          role={kind}
          aria-label={label}
          className={`ui-menu ui-menu-${align}`}
          style={{ width }}
          onKeyDown={onKey}
          onClick={(e) => { if (kind === "menu" && (e.target as Element).closest(".ui-menu-item")) close(); }}
        >
          {typeof children === "function" ? children(close) : children}
        </div>
      )}
    </div>
  );
}

/** Item inside a Menu: a button, or a link when `href` is given. */
export function MenuItem({ children, onSelect, href, icon, kbd, disabled, external, tone }: {
  children: ReactNode;
  onSelect?: () => void;
  href?: string;
  icon?: ReactNode;
  kbd?: string;
  disabled?: boolean;
  external?: boolean;
  tone?: "danger";
}) {
  const cls = "ui-menu-item" + (tone === "danger" ? " is-danger" : "");
  const body = <>{icon}<span className="ui-menu-item-label">{children}</span>{kbd && <Kbd>{kbd}</Kbd>}</>;
  if (href) {
    return (
      <a role="menuitem" className={cls} href={href} onClick={onSelect}
        target={external ? "_blank" : undefined} rel={external ? "noopener noreferrer" : undefined}>{body}</a>
    );
  }
  return <button role="menuitem" type="button" className={cls} onClick={onSelect} disabled={disabled}>{body}</button>;
}

/** Non-interactive group label / separator inside a Menu. */
export function MenuLabel({ children }: { children: ReactNode }) {
  return <div className="ui-menu-label" role="presentation">{children}</div>;
}
export function MenuSeparator() {
  return <div className="ui-menu-sep" role="separator" />;
}
