import { useEffect, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import { Icon } from "./Icon";

export type ToastTone = "neutral" | "ok" | "warn" | "err";
export interface ToastItem {
  id: number;
  title: string;
  description?: string;
  tone: ToastTone;
  duration: number;
}

let items: ToastItem[] = [];
let nextId = 1;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

/** Show a toast (bottom-right, auto-dismissed after 4s).
 *  `toast("Copied")` or `toast({ title: "Run cancelled", tone: "warn", description: "…" })`. */
export function toast(t: string | { title: string; description?: string; tone?: ToastTone; duration?: number }): number {
  const o = typeof t === "string" ? { title: t } : t;
  const item: ToastItem = { id: nextId++, title: o.title, description: o.description, tone: o.tone ?? "neutral", duration: o.duration ?? 4000 };
  items = [...items, item].slice(-5);
  emit();
  return item.id;
}

export function dismissToast(id: number) {
  items = items.filter((t) => t.id !== id);
  emit();
}

const EMPTY: ToastItem[] = [];
function useToasts() {
  return useSyncExternalStore(
    (cb) => { listeners.add(cb); return () => { listeners.delete(cb); }; },
    () => items,
    () => EMPTY,
  );
}

const ICONS = { neutral: Info, ok: CheckCircle2, warn: AlertTriangle, err: XCircle };

function ToastView({ t }: { t: ToastItem }) {
  useEffect(() => {
    const timer = setTimeout(() => dismissToast(t.id), t.duration);
    return () => clearTimeout(timer);
  }, [t.id, t.duration]);
  return (
    <div className={`ui-toast ui-toast-${t.tone}`} role={t.tone === "err" ? "alert" : "status"}>
      <Icon icon={ICONS[t.tone]} className="ui-toast-icon" />
      <div className="ui-toast-body">
        <div className="ui-toast-title">{t.title}</div>
        {t.description && <div className="ui-toast-desc">{t.description}</div>}
      </div>
      <button type="button" className="ui-toast-close" aria-label="Dismiss" onClick={() => dismissToast(t.id)}>
        <Icon icon={X} size={14} />
      </button>
    </div>
  );
}

/** Mount once (the app shell does). Renders the toast stack in a portal. */
export function Toaster() {
  const list = useToasts();
  if (typeof document === "undefined") return null;
  return createPortal(
    <div className="ui-toaster" aria-live="polite">
      {list.map((t) => <ToastView key={t.id} t={t} />)}
    </div>,
    document.body,
  );
}
