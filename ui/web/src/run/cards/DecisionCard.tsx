// DecisionCard (DESIGN.md §2): one card for a decision or an alarm that needs the person.
// A small state label (amber "Needs a decision" / red "Alarm", with a bare dot), a title of about
// six words saying what is wrong, one line on what happened, short option buttons (the suggested
// one is blue, the rest outlined) and one line under them saying what each option costs.
import { useId, type ReactNode } from "react";
import { Button, Dot } from "../../ui";
import "./cards.css";

export interface DecisionOption {
  label: string;
  /** One short sentence: what this option costs or does, e.g. "Re-run spends up to $1.00 again." */
  cost: string;
  onSelect?: () => void;
  /** Render as a link (e.g. the existing re-run route). */
  href?: string;
  suggested?: boolean;
}

export function DecisionCard({ kind = "decision", label, title, body, options, id, className, children }: {
  /** decision = amber "Needs a decision"; alarm = red "Alarm". */
  kind?: "decision" | "alarm";
  /** Overrides the state label text. */
  label?: string;
  title: string;
  body?: ReactNode;
  options: DecisionOption[];
  id?: string;
  className?: string;
  children?: ReactNode;
}) {
  const titleId = useId();
  const costs = options.map((o) => o.cost).filter(Boolean).join(" ");
  return (
    <section className={"qc dc" + (className ? ` ${className}` : "")} id={id} aria-labelledby={titleId} data-kind={kind}>
      <div className={"qc-label dc-label is-" + kind}>
        <Dot tone={kind === "alarm" ? "err" : "warn"} attention={kind === "decision"} />
        <span>{label ?? (kind === "alarm" ? "Alarm" : "Needs a decision")}</span>
      </div>
      <h2 className="qc-title" id={titleId}>{title}</h2>
      {body && <p className="qc-context dc-body">{body}</p>}
      {children}
      {!!options.length && (
        <div className="qc-actions dc-options" role="group" aria-label="Options">
          {options.map((o) => (
            o.href
              ? <Button key={o.label} href={o.href} variant={o.suggested ? "primary" : "secondary"} onClick={o.onSelect}>{o.label}</Button>
              : <Button key={o.label} variant={o.suggested ? "primary" : "secondary"} onClick={o.onSelect}>{o.label}</Button>
          ))}
        </div>
      )}
      {costs && <p className="dc-costs">{costs}</p>}
    </section>
  );
}
