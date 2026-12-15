// One mode: the VSM system tag of an event, decision card or panel ("S3", "S3*", "alarm"), coloured by
// the --sys-* tokens. The tag itself always comes from lib/stag.ts (stagOf / stagResolver), never here.
import { STAG_NAME, STAGS, stagVar, type STag as Tag } from "../lib/stag";

const TEXT: Record<Tag, string> = { S1: "S1", S2: "S2", S3: "S3", "S3*": "S3*", S4: "S4", S5: "S5", alarm: "alarm", none: "–" };

/** Small labelled text chip: "S3" in its (desaturated) system colour on the neutral chip. Always text,
 *  never a bare dot, so it can't be confused with a state dot. `none` (kernel bookkeeping) is a dash. */
export function STag({ tag, title, className }: { tag: Tag; title?: string; className?: string }) {
  const v = stagVar(tag);
  const name = tag === "none" ? "Kernel bookkeeping (no VSM system)" : `${tag === "alarm" ? "Algedonic" : tag} · ${STAG_NAME[tag]}`;
  return (
    <span className={"ui-stag" + (className ? ` ${className}` : "")} data-stag={tag} title={title ?? name}
      style={{ color: v.fg }}>
      {TEXT[tag]}
    </span>
  );
}

/** The run at a glance: the five systems, S1 below them, and the algedonic dot. A system lit in its
 *  colour was active in the run; grey ones were not. `exact` false marks a guess from the run row. */
export function VsmGlyph({ active, size = 20, exact = true, className }: {
  active: Iterable<Tag>; size?: number; exact?: boolean; className?: string;
}) {
  const on = new Set(active);
  const fill = (t: Tag) => (on.has(t) ? stagVar(t).fg : "var(--border-strong)");
  const lit = STAGS.filter((t) => on.has(t));
  const label = `Systems active: ${lit.length ? lit.join(", ") : "none"}${exact ? "" : " (estimated from the run row)"}`;
  // A 20×20 box: the management column (S5, S4, S3, S2 stacked; S3* beside S3), S1 at the foot,
  // the alarm dot top-right.
  return (
    <svg className={"ui-vsm-glyph" + (className ? ` ${className}` : "")} width={size} height={size} viewBox="0 0 20 20"
      role="img" aria-label={label} data-active={lit.join(" ")} data-exact={exact ? "1" : "0"}>
      <rect data-sys="S5" x="3" y="1" width="9" height="3" rx="1" fill={fill("S5")} />
      <rect data-sys="S4" x="3" y="5" width="9" height="3" rx="1" fill={fill("S4")} />
      <rect data-sys="S3" x="3" y="9" width="9" height="3" rx="1" fill={fill("S3")} />
      <rect data-sys="S3*" x="13" y="9" width="3" height="3" rx="1" fill={fill("S3*")} />
      <rect data-sys="S2" x="1" y="5" width="1.5" height="11" rx=".75" fill={fill("S2")} />
      <rect data-sys="S1" x="3" y="13" width="13" height="6" rx="1.5" fill={fill("S1")} />
      <circle data-sys="alarm" cx="17" cy="3" r="2" fill={fill("alarm")} />
    </svg>
  );
}
