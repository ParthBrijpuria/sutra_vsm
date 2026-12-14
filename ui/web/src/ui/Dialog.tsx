import { useEffect, useId, useRef, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { Icon } from "./Icon";

const FOCUSABLE = 'a[href],area[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),iframe,[tabindex]:not([tabindex="-1"]),[contenteditable=true]';

let openCount = 0;

/** Traps Tab focus inside `ref` while active, focuses the first field (or `initialFocus`),
 *  closes on Esc, locks page scroll and restores focus to the opener on close. */
export function useFocusTrap(ref: RefObject<HTMLElement>, active: boolean, onEscape?: () => void, initialFocus?: RefObject<HTMLElement>) {
  const esc = useRef(onEscape);
  esc.current = onEscape;
  useEffect(() => {
    if (!active) return;
    const root = ref.current;
    if (!root) return;
    const opener = document.activeElement as HTMLElement | null;
    const focusables = () => Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => !el.hasAttribute("disabled") && el.getAttribute("aria-hidden") !== "true");
    const first = initialFocus?.current ?? root.querySelector<HTMLElement>("[autofocus]") ?? focusables().find((el) => !el.classList.contains("ui-dialog-close")) ?? root;
    requestAnimationFrame(() => first.focus());
    openCount++;
    document.body.classList.add("ui-scroll-locked");
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        // Only the top-most overlay handles Esc.
        const overlays = document.querySelectorAll(".ui-overlay");
        if (overlays[overlays.length - 1] !== root.closest(".ui-overlay")) return;
        e.stopPropagation();
        esc.current?.();
        return;
      }
      if (e.key !== "Tab") return;
      const els = focusables();
      if (!els.length) { e.preventDefault(); root.focus(); return; }
      const firstEl = els[0], lastEl = els[els.length - 1];
      if (e.shiftKey && (document.activeElement === firstEl || !root.contains(document.activeElement))) { e.preventDefault(); lastEl.focus(); }
      else if (!e.shiftKey && (document.activeElement === lastEl || !root.contains(document.activeElement))) { e.preventDefault(); firstEl.focus(); }
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      openCount = Math.max(0, openCount - 1);
      if (!openCount) document.body.classList.remove("ui-scroll-locked");
      if (opener && document.contains(opener)) opener.focus();
    };
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps
}

interface OverlayProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  /** Hide the visible title (still used as the accessible name). */
  hideTitle?: boolean;
  initialFocus?: RefObject<HTMLElement>;
  className?: string;
}

/** Centred modal dialog (New run, confirm cancel). Focus trapped, Esc and backdrop click close. */
export function Dialog({ open, onClose, title, description, children, footer, size = "md", hideTitle, initialFocus, className }: OverlayProps & {
  size?: "sm" | "md" | "lg" | "xl";
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descId = useId();
  useFocusTrap(ref, open, onClose, initialFocus);
  if (!open || typeof document === "undefined") return null;
  return createPortal(
    <div className="ui-overlay ui-overlay-center" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descId : undefined}
        tabIndex={-1}
        className={`ui-dialog ui-dialog-${size}` + (className ? ` ${className}` : "")}
      >
        <header className={"ui-dialog-head" + (hideTitle ? " sr-only" : "")}>
          <h2 id={titleId} className="ui-dialog-title">{title}</h2>
          {description && <p id={descId} className="ui-dialog-desc">{description}</p>}
        </header>
        <button type="button" className="ui-dialog-close" aria-label="Close" onClick={onClose}><Icon icon={X} /></button>
        <div className="ui-dialog-body">{children}</div>
        {footer && <footer className="ui-dialog-foot">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

/** Side sheet (unit inspector on narrow screens, mobile menu). Focus trapped, Esc closes. */
export function Sheet({ open, onClose, title, description, children, footer, side = "right", width = 420, hideTitle, initialFocus, className }: OverlayProps & {
  side?: "right" | "left";
  width?: number | string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useFocusTrap(ref, open, onClose, initialFocus);
  if (!open || typeof document === "undefined") return null;
  return createPortal(
    <div className={`ui-overlay ui-overlay-${side}`} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`ui-sheet ui-sheet-${side}` + (className ? ` ${className}` : "")}
        style={{ width: typeof width === "number" ? `min(${width}px, 100vw)` : width }}
      >
        <header className="ui-sheet-head">
          <h2 id={titleId} className={"ui-dialog-title" + (hideTitle ? " sr-only" : "")}>{title}</h2>
          <button type="button" className="ui-dialog-close" aria-label="Close" onClick={onClose}><Icon icon={X} /></button>
        </header>
        {description && <p className="ui-dialog-desc ui-sheet-desc">{description}</p>}
        <div className="ui-sheet-body">{children}</div>
        {footer && <footer className="ui-dialog-foot">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}
