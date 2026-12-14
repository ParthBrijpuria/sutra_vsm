import { Fragment, type ReactNode } from "react";

/** True on Apple platforms (for ⌘ vs Ctrl hints). Safe during SSR. */
export const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

/** "Mod" in key lists renders as ⌘ on macOS and Ctrl elsewhere. */
export function modKey() {
  return IS_MAC ? "⌘" : "Ctrl";
}

/** Key-cap hint. `<Kbd>?</Kbd>` or `<Kbd keys={["Mod", "K"]} />`. */
export function Kbd({ children, keys, className }: { children?: ReactNode; keys?: string[]; className?: string }) {
  if (keys) {
    return (
      <span className={className ? `ui-kbd-group ${className}` : "ui-kbd-group"}>
        {keys.map((k, i) => (
          <Fragment key={i}>
            <kbd className="ui-kbd">{k === "Mod" ? modKey() : k}</kbd>
          </Fragment>
        ))}
      </span>
    );
  }
  return <kbd className={className ? `ui-kbd ${className}` : "ui-kbd"}>{children}</kbd>;
}
