import { forwardRef, type AnchorHTMLAttributes, type ButtonHTMLAttributes, type ReactNode, type Ref } from "react";
import { Kbd } from "./Kbd";
import { Tooltip } from "./Tooltip";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md";

type Common = {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Shows the working dot (pings), sets aria-busy and disables the button. */
  loading?: boolean;
  /** Leading icon, e.g. <Icon icon={Plus} />. */
  icon?: ReactNode;
  /** Trailing icon. */
  iconRight?: ReactNode;
  /** Keyboard hint shown at the end, e.g. "N" or ["Mod", "K"]. */
  kbd?: string | string[];
  children?: ReactNode;
};

export type ButtonProps = Common & (
  | ({ href?: undefined } & ButtonHTMLAttributes<HTMLButtonElement>)
  | ({ href: string } & AnchorHTMLAttributes<HTMLAnchorElement>)
);

export function buttonClass(variant: ButtonVariant = "secondary", size: ButtonSize = "md", extra?: string) {
  return `ui-btn ui-btn-${variant} ui-btn-${size}` + (extra ? ` ${extra}` : "");
}

/** Vercel-style button. primary = solid fg (inverts per theme), secondary = bordered, ghost, danger.
 *  Pass `href` to render a link that looks like a button. */
export const Button = forwardRef<HTMLButtonElement | HTMLAnchorElement, ButtonProps>(function Button(props, ref) {
  const { variant = "secondary", size = "md", loading, icon, iconRight, kbd, children, className, ...rest } = props;
  const body = (
    <>
      {loading ? <span className="ui-spinner mo-ping" aria-hidden /> : icon}
      {children != null && <span className="ui-btn-label">{children}</span>}
      {iconRight}
      {kbd && (Array.isArray(kbd) ? <Kbd keys={kbd} className="ui-btn-kbd" /> : <Kbd className="ui-btn-kbd">{kbd}</Kbd>)}
    </>
  );
  const cls = buttonClass(variant, size, className);
  if ("href" in rest && rest.href != null) {
    return <a ref={ref as Ref<HTMLAnchorElement>} className={cls} {...(rest as AnchorHTMLAttributes<HTMLAnchorElement>)}>{body}</a>;
  }
  const b = rest as ButtonHTMLAttributes<HTMLButtonElement>;
  return (
    <button
      ref={ref as Ref<HTMLButtonElement>}
      type={b.type ?? "button"}
      className={cls}
      aria-busy={loading || undefined}
      {...b}
      disabled={b.disabled || loading}
    >
      {body}
    </button>
  );
});

export type IconButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  /** Required: the tooltip text, also used as the aria-label. */
  label: string;
  icon: ReactNode;
  size?: ButtonSize;
  variant?: "ghost" | "secondary";
  /** Optional small count badge (e.g. the attention bell). */
  badge?: number;
  tooltipSide?: "top" | "bottom";
};

/** Square ghost button with a required tooltip/label. */
export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, icon, size = "md", variant = "ghost", badge, tooltipSide = "bottom", className, ...rest }, ref,
) {
  return (
    <Tooltip content={label} side={tooltipSide}>
      <button
        ref={ref}
        type={rest.type ?? "button"}
        aria-label={badge ? `${label} (${badge})` : label}
        className={`ui-iconbtn ui-btn-${variant} ui-iconbtn-${size}` + (className ? ` ${className}` : "")}
        {...rest}
      >
        {icon}
        {badge ? <span className="ui-iconbtn-badge" aria-hidden>{badge > 99 ? "99+" : badge}</span> : null}
      </button>
    </Tooltip>
  );
});
