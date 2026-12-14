import type { LucideIcon } from "lucide-react";

/** lucide-react icon at 16px / 1.5 stroke (DESIGN.md §2). Decorative unless `label` is given.
 *  `<Icon icon={Search} />` — import the glyph itself from "lucide-react". No other icon sets. */
export function Icon({ icon: Glyph, size = 16, label, className }: {
  icon: LucideIcon; size?: number; label?: string; className?: string;
}) {
  return (
    <Glyph
      size={size}
      strokeWidth={1.5}
      absoluteStrokeWidth
      className={className ? `ui-icon ${className}` : "ui-icon"}
      aria-hidden={label ? undefined : true}
      aria-label={label}
      role={label ? "img" : undefined}
      focusable="false"
    />
  );
}
