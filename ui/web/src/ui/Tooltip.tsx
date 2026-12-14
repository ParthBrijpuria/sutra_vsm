import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

/** Hover/focus tooltip with a 300ms delay. Rendered in a portal with fixed positioning, so
 *  overflow:hidden containers don't clip it. `mono` for exact values (ids, costs, ISO times).
 *  The trigger should be focusable for keyboard users (buttons, links, or pass tabIndex={0}). */
export function Tooltip({ content, children, mono, side = "top", delay = 300, className }: {
  content: ReactNode;
  children: ReactNode;
  mono?: boolean;
  side?: "top" | "bottom";
  delay?: number;
  className?: string;
}) {
  const id = useId();
  const ref = useRef<HTMLSpanElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const [pos, setPos] = useState<{ top: number; left: number; below: boolean } | null>(null);
  const open = pos != null;

  const show = () => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      if (!ref.current) return;
      const r = ref.current.getBoundingClientRect();
      const below = side === "bottom" || r.top < 48;
      setPos({ top: below ? r.bottom + 6 : r.top - 6, left: r.left + r.width / 2, below });
    }, delay);
  };
  const hide = () => { clearTimeout(timer.current); setPos(null); };
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setPos(null); };
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", hide, true);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener("scroll", hide, true); };
  }, [open]);

  if (content == null || content === "") return <>{children}</>;
  return (
    <span
      ref={ref}
      className={className ? `ui-tooltip-trigger ${className}` : "ui-tooltip-trigger"}
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={hide}
      aria-describedby={open ? id : undefined}
    >
      {children}
      {pos && typeof document !== "undefined" &&
        createPortal(
          <span
            id={id}
            role="tooltip"
            className={"ui-tooltip" + (mono ? " ui-mono" : "") + (pos.below ? " is-below" : "")}
            style={{ top: pos.top, left: pos.left }}
          >
            {content}
          </span>,
          document.body,
        )}
    </span>
  );
}
