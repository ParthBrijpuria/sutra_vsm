import { forwardRef, useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { Search } from "lucide-react";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";

/** Label + control + hint/error, stacked. Used by Input/Select/Textarea when `label` is given. */
export function Field({ label, hint, error, htmlFor, children, className }: {
  label?: ReactNode; hint?: ReactNode; error?: ReactNode; htmlFor?: string; children: ReactNode; className?: string;
}) {
  return (
    <div className={"ui-field" + (className ? ` ${className}` : "")}>
      {label != null && <label className="ui-field-label" htmlFor={htmlFor}>{label}</label>}
      {children}
      {error != null ? <div className="ui-field-error" role="alert">{error}</div> : hint != null && <div className="ui-field-hint">{hint}</div>}
    </div>
  );
}

type FieldProps = { label?: ReactNode; hint?: ReactNode; error?: ReactNode; size?: "sm" | "md" };

/** 32px bordered input with focus ring. Give `label` (or aria-label) for accessibility. */
export const Input = forwardRef<HTMLInputElement, Omit<InputHTMLAttributes<HTMLInputElement>, "size"> & FieldProps>(
  function Input({ label, hint, error, size = "md", className, id, ...rest }, ref) {
    const auto = useId();
    const fid = id ?? auto;
    const el = (
      <input ref={ref} id={fid} aria-invalid={error ? true : undefined}
        className={`ui-input ui-input-${size}` + (className ? ` ${className}` : "")} {...rest} />
    );
    return label != null || hint != null || error != null ? <Field label={label} hint={hint} error={error} htmlFor={fid}>{el}</Field> : el;
  },
);

/** Search field with a leading icon and optional key hint (e.g. ["Mod","K"]). */
export const SearchInput = forwardRef<HTMLInputElement, Omit<InputHTMLAttributes<HTMLInputElement>, "size" | "type"> & {
  shortcut?: string[]; size?: "sm" | "md"; wrapperClassName?: string;
}>(function SearchInput({ shortcut, size = "md", className, wrapperClassName, ...rest }, ref) {
  return (
    <span className={`ui-search ui-input-${size}` + (wrapperClassName ? ` ${wrapperClassName}` : "")}>
      <Icon icon={Search} size={14} className="ui-search-icon" />
      <input ref={ref} type="search" className={"ui-input ui-search-input" + (className ? ` ${className}` : "")} {...rest} />
      {shortcut && <Kbd keys={shortcut} className="ui-search-kbd" />}
    </span>
  );
});

/** Native select, styled. */
export const Select = forwardRef<HTMLSelectElement, Omit<SelectHTMLAttributes<HTMLSelectElement>, "size"> & FieldProps>(
  function Select({ label, hint, error, size = "md", className, id, children, ...rest }, ref) {
    const auto = useId();
    const fid = id ?? auto;
    const el = (
      <span className={`ui-select-wrap ui-input-${size}`}>
        <select ref={ref} id={fid} aria-invalid={error ? true : undefined}
          className={`ui-input ui-select` + (className ? ` ${className}` : "")} {...rest}>{children}</select>
      </span>
    );
    return label != null || hint != null || error != null ? <Field label={label} hint={hint} error={error} htmlFor={fid}>{el}</Field> : el;
  },
);

/** Multi-line input. */
export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement> & Omit<FieldProps, "size">>(
  function Textarea({ label, hint, error, className, id, ...rest }, ref) {
    const auto = useId();
    const fid = id ?? auto;
    const el = (
      <textarea ref={ref} id={fid} aria-invalid={error ? true : undefined}
        className={"ui-input ui-textarea" + (className ? ` ${className}` : "")} {...rest} />
    );
    return label != null || hint != null || error != null ? <Field label={label} hint={hint} error={error} htmlFor={fid}>{el}</Field> : el;
  },
);

/** Checkbox with an inline label. */
export function Checkbox({ label, className, ...rest }: Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & { label: ReactNode }) {
  return (
    <label className={"ui-check" + (className ? ` ${className}` : "")}>
      <input type="checkbox" {...rest} />
      <span>{label}</span>
    </label>
  );
}
