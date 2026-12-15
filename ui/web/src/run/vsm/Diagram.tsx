// One level of the VSM tab drawn as Beer's diagram (docs/refs/vsm_beer_diagram.png), in SVG plate
// units from layout.ts. <Level> is the full, interactive diagram of one unit; <Mini> is the
// miniature drawn inside a child unit's S1 circle (no text), and a dot below two levels (LOD).
// Colours are the --sys-* tokens only (vsm.css).
import { memo, type ReactNode, type Ref } from "react";
import { statusLabel, statusTone } from "../../ui";
import { money } from "./caption";
import { AUDIT_DY, innerTransform, layoutLevel, lodFor, type Circle, type LevelLayout, type Rect } from "./layout";
import { alarmsAt } from "./model";
import type { BoxRef, S1Item, VsmModel, VsmUnit } from "./types";

export type Act = "enter" | "leave" | "click" | "dblclick" | "focus";
export type OnAct = (act: Act, ref: BoxRef, e: { clientX: number; clientY: number; target?: EventTarget | null }) => void;

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);

function toneVar(status: string): string {
  const t = statusTone(status === "pending" ? "pending" : status);
  return t === "ok" ? "var(--ok)" : t === "warn" ? "var(--warn)" : t === "err" ? "var(--err)" : t === "live" ? "var(--accent)" : "var(--fg-faint)";
}

/** Props that make an SVG element a hoverable / clickable / focusable box. */
function hit(onAct: OnAct | undefined, ref: BoxRef, label: string, extra: { dbl?: boolean } = {}) {
  if (!onAct) return {};
  return {
    role: "button",
    tabIndex: 0,
    "aria-label": label,
    onMouseEnter: (e: React.MouseEvent) => onAct("enter", ref, e),
    onMouseMove: (e: React.MouseEvent) => onAct("enter", ref, e),
    onMouseLeave: (e: React.MouseEvent) => onAct("leave", ref, e),
    onFocus: (e: React.FocusEvent) => {
      const r = (e.target as Element).getBoundingClientRect?.();
      onAct("focus", ref, { clientX: r ? r.x + r.width / 2 : 0, clientY: r ? r.y : 0, target: e.target });
    },
    onBlur: (e: React.FocusEvent) => onAct("leave", ref, { clientX: 0, clientY: 0, target: e.target }),
    onClick: (e: React.MouseEvent) => { e.stopPropagation(); onAct("click", ref, e); },
    onDoubleClick: extra.dbl ? (e: React.MouseEvent) => { e.stopPropagation(); onAct("dblclick", ref, e); } : undefined,
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        const r = (e.target as Element).getBoundingClientRect?.();
        onAct(e.key === "Enter" && extra.dbl ? "dblclick" : "click", ref, { clientX: r?.x ?? 0, clientY: r?.y ?? 0 });
      }
    },
  };
}

function Box({ r, cls, title, sub, top, children, lit, ...rest }: { r: Rect; cls: string; title: string; sub?: string; top?: boolean; lit?: boolean; children?: ReactNode } & Record<string, unknown>) {
  return (
    <g className={`vsm-box ${cls}${lit ? " is-lit" : ""}`} {...rest}>
      <rect x={r.x} y={r.y} width={r.w} height={r.h} rx={8} />
      <text className="vsm-box-title" x={r.x + r.w / 2} y={r.y + (sub || top ? 24 : r.h / 2 + 5)} textAnchor="middle">{title}</text>
      {sub && <text className="vsm-box-sub" x={r.x + r.w / 2} y={r.y + 42} textAnchor="middle">{sub}</text>}
      {children}
    </g>
  );
}

function topOf(c: Circle, deg: number) {
  const a = (deg * Math.PI) / 180;
  return { x: c.cx + c.r * Math.cos(a), y: c.cy + c.r * Math.sin(a) };
}

export interface LevelProps {
  model: VsmModel;
  unit: VsmUnit;
  layout?: LevelLayout;
  expanded?: boolean;
  selected?: string | null;
  /** The box the current replay step used: it glows once. */
  lit?: BoxRef | null;
  onAct?: OnAct;
  onMore?: () => void;
  /** During a zoom: the child drawn in full inside its circle, with refs for the crossfade. */
  zoomChild?: { key: string; fullRef: Ref<SVGGElement>; miniRef: Ref<SVGGElement>; startOpacity: number };
  parentRef?: Ref<SVGGElement>;
}

/** The full diagram of one unit. */
export const Level = memo(function Level({ model, unit, layout, expanded, selected, lit, onAct, onMore, zoomChild, parentRef }: LevelProps) {
  const L = layout ?? layoutLevel(unit.s1.length, { expanded });
  const s = unit.systems;
  const alarms = alarmsAt(model, unit.id);
  const open = alarms.filter((a) => a.open).length;
  const litBox = lit && lit.unit === unit.id ? lit : null;
  const ref = (box: BoxRef["box"], item?: string): BoxRef => ({ unit: unit.id, box, item });
  const budget = s.s3.budget;
  const used = budget ? Math.min(1, s.s3.spent / budget) : 0;
  const s3mid = L.s3.y + L.s3.h / 2;
  const s4mid = L.s4.y + L.s4.h / 2;
  const health = s.s3.health.length;
  const rawGoal = s.s5.charter?.goal || unit.goal;
  // child goals open with a "YOUR PART of a larger job" preamble; the title reads better
  const goal = /^your part\b/i.test(rawGoal.trim()) && unit.title ? unit.title : rawGoal;
  const childPlate = (c: VsmUnit) => layoutLevel(c.s1.length);

  const s1Node = (item: S1Item, c: Circle) => {
    const isSel = selected === item.key;
    const child = item.kind === "unit" && item.unitId ? model.units.get(item.unitId) : undefined;
    const zooming = zoomChild && zoomChild.key === item.key;
    return (
      <g className={`vsm-s1 is-${item.kind}${isSel ? " is-selected" : ""}${litBox?.item === item.key ? " is-lit" : ""}`}
        data-key={item.key} {...hit(onAct, ref("s1", item.key), `S1 ${item.title}`, { dbl: true })}>
        {isSel && <circle className="vsm-sel" cx={c.cx} cy={c.cy} r={c.r + 7} />}
        {item.kind === "task" && <circle className="vsm-task" cx={c.cx} cy={c.cy} r={c.r - 9} style={{ fill: toneVar(item.status) }} />}
        {item.kind === "task" && <text className="vsm-task-id" x={c.cx} y={c.cy + 5} textAnchor="middle">{clip(item.taskId ?? "", 6)}</text>}
        {item.kind === "worker" && <circle className="vsm-worker" cx={c.cx} cy={c.cy} r={c.r - 9} style={{ fill: toneVar(item.status) }} />}
        {item.kind === "worker" && <text className="vsm-task-id" x={c.cx} y={c.cy + 5} textAnchor="middle">worker</text>}
        {item.kind === "pending" && <text className="vsm-pending" x={c.cx} y={c.cy + 4} textAnchor="middle">{item.title}</text>}
        {child && (
          <g clipPath={`url(#vsm-clip-${cssId(item.key)})`}>
            <clipPath id={`vsm-clip-${cssId(item.key)}`}><circle cx={c.cx} cy={c.cy} r={c.r - 2} /></clipPath>
            <g ref={zooming ? zoomChild!.miniRef : undefined} style={zooming ? { opacity: 1 - zoomChild!.startOpacity } : undefined}>
              <g transform={tf(innerTransform(c, childPlate(child)))}>
                <Mini model={model} unit={child} rel={1} />
              </g>
            </g>
          </g>
        )}
        <circle className={`vsm-s1-ring${item.kind === "pending" ? " is-pending" : ""}`} cx={c.cx} cy={c.cy} r={c.r} />
        {item.unhealthy && <circle className="vsm-unhealthy" cx={c.cx + c.r * 0.72} cy={c.cy - c.r * 0.72} r={6} />}
        <text className="vsm-s1-label" x={c.cx} y={c.cy + c.r + 14} textAnchor="middle">
          {clip(item.kind === "unit" ? `${shortId(item.unitId!, model.rootId)} · ${item.title}` : item.kind === "task" ? item.title : item.title, 30)}
        </text>
      </g>
    );
  };

  return (
    <g className="vsm-level" data-unit={unit.id}>
      <g ref={parentRef}>
        {/* channels first, boxes on top */}
        <g className={`vsm-env-out${s.s4.scanned ? " is-on" : ""}`} {...hit(onAct, ref("S4"), "Outside and future environment")}>
          <ellipse cx={L.outside.cx} cy={L.outside.cy} rx={L.outside.rx} ry={L.outside.ry} />
          <text x={L.outside.cx} y={L.outside.cy - 4} textAnchor="middle" className="vsm-env-title">outside &amp; future</text>
          <text x={L.outside.cx} y={L.outside.cy + 13} textAnchor="middle" className="vsm-env-note">{s.s4.scanned ? "environment" : "not monitored yet"}</text>
        </g>
        <path className={`vsm-ch vsm-ch-s4${s.s4.scanned ? " is-used" : ""}`}
          d={`M ${L.outside.cx + L.outside.rx - 4} ${s4mid - 10} L ${L.s4.x} ${s4mid - 10} M ${L.outside.cx + L.outside.rx - 4} ${s4mid + 10} L ${L.s4.x} ${s4mid + 10}`} />
        <path className="vsm-ch vsm-ch-s5 is-used" d={`M ${L.s5.x + L.s5.w / 2} ${L.s5.y + L.s5.h} L ${L.s4.x + L.s4.w / 2} ${L.s4.y}`} />
        <path className="vsm-ch vsm-ch-s5 is-used"
          d={`M ${L.s5.x + L.s5.w} ${L.s5.y + L.s5.h / 2 + 10} C ${L.s5.x + L.s5.w + 40} ${L.s5.y + L.s5.h} ${L.s3.x + L.s3.w + 40} ${s3mid - 20} ${L.s3.x + L.s3.w} ${s3mid - 6}`} />
        <path className="vsm-ch vsm-ch-s34 is-used"
          d={`M ${L.s4.x + 22} ${L.s4.y + L.s4.h} C ${L.s4.x - 8} ${L.s4.y + L.s4.h + 14} ${L.s3.x - 8} ${L.s3.y - 14} ${L.s3.x + 22} ${L.s3.y}
              M ${L.s4.x + L.s4.w - 22} ${L.s4.y + L.s4.h} C ${L.s4.x + L.s4.w + 8} ${L.s4.y + L.s4.h + 14} ${L.s3.x + L.s3.w + 8} ${L.s3.y - 14} ${L.s3.x + L.s3.w - 22} ${L.s3.y}`} />
        {/* S3 → S3*, S3 → S2 rail, the blue control line */}
        <path className="vsm-ch vsm-ch-s3x is-used" d={`M ${L.s3x.x + L.s3x.w / 2} ${L.s3.y + L.s3.h} L ${L.s3x.x + L.s3x.w / 2} ${L.s3x.y}`} />
        <path className={`vsm-ch vsm-ch-s3x-to${unit.s1.some((i) => i.audited) ? " is-used" : ""}`} d={`M ${L.audit.x} ${L.audit.y1} L ${L.audit.x} ${L.audit.y2}`} />
        <path className="vsm-ch vsm-ch-s2 is-used" d={`M ${L.s3.x + L.s3.w} ${s3mid} L ${L.rail.x} ${s3mid} L ${L.rail.x} ${L.s2.y}`} />
        <path className="vsm-ch vsm-ch-control is-used" d={`M ${L.control.x} ${L.control.y1} L ${L.control.x} ${L.control.y2}`} />
        <path className={`vsm-rail${s.s2.merges || s.s2.registryVersion != null || s.s2.plan ? " is-used" : ""}`}
          d={`M ${L.rail.x} ${L.rail.y1} L ${L.rail.x} ${L.rail.y2}`} {...hit(onAct, ref("S2"), "S2 rail")} />

        {[...L.rows, ...(L.more ? [L.more] : [])].map((row) => {
          const item = row.index >= 0 ? unit.s1[row.index] : undefined;
          const tip = topOf(row.s1, -38);
          const mid = row.mgmt.y + row.mgmt.h / 2;
          return (
            <g key={item?.key ?? "more"} className="vsm-row">
              <path className={`vsm-ch vsm-ch-s3x-to${item?.audited ? " is-used" : ""}`} d={`M ${L.audit.x} ${row.y - AUDIT_DY} L ${tip.x} ${tip.y}`} />
              <path className="vsm-ch vsm-ch-env" d={`M ${row.env.cx + row.env.rx - 6} ${row.y - 10} L ${row.s1.cx - row.s1.r} ${row.y - 10}`} />
              <path className="vsm-ch vsm-ch-op is-used" d={`M ${row.env.cx + row.env.rx - 6} ${row.y + 10} L ${row.s1.cx - row.s1.r} ${row.y + 10}`} />
              <path className="vsm-ch vsm-ch-op is-used" d={`M ${row.s1.cx + row.s1.r} ${row.y} L ${row.mgmt.x} ${row.y}`} />
              <path className={`vsm-ch vsm-ch-s2-to${item?.coordinated ? " is-used" : ""}`} markerEnd="url(#vsm-arrow)"
                d={`M ${row.mgmt.x + row.mgmt.w} ${mid} L ${L.rail.x - 7} ${mid}`} />
              {item ? (
                <>
                  <g className="vsm-env" {...hit(onAct, ref("env", item.key), `Environment of ${item.title}`)}>
                    <ellipse cx={row.env.cx} cy={row.env.cy} rx={row.env.rx} ry={row.env.ry} />
                    {envLines(item.owns, item.kind === "pending").map((line, i, all) => (
                      <text key={i} x={row.env.cx} y={row.env.cy + 4 + (i - (all.length - 1) / 2) * 14} textAnchor="middle" className="vsm-env-text">{line}</text>
                    ))}
                  </g>
                  <g className={`vsm-mgmt${litBox?.item === item.key ? " is-lit" : ""}`} {...hit(onAct, ref("s1", item.key), `Local management of ${item.title}`)}>
                    <rect x={row.mgmt.x} y={row.mgmt.y} width={row.mgmt.w} height={row.mgmt.h} rx={6} />
                    <circle cx={row.mgmt.x + 14} cy={row.mgmt.y + 16} r={4} style={{ fill: toneVar(item.status) }} />
                    <text x={row.mgmt.x + 24} y={row.mgmt.y + 20} className="vsm-mgmt-status">{clip(statusLabel(item.status), 15)}</text>
                    <text x={row.mgmt.x + 12} y={row.mgmt.y + 37} className="vsm-mgmt-spend">{item.spent != null ? money(item.spent) : "–"}</text>
                    <text x={row.mgmt.x + row.mgmt.w - 10} y={row.mgmt.y + 37} textAnchor="end" className="vsm-mgmt-kind">local mgmt</text>
                  </g>
                  {s1Node(item, row.s1)}
                </>
              ) : L.more ? (
                <g className="vsm-more" role="button" tabIndex={0} aria-label={`Show ${L.more.hidden} more parts`}
                  onClick={(e) => { e.stopPropagation(); onMore?.(); }} onKeyDown={(e) => { if (e.key === "Enter") onMore?.(); }}>
                  {[10, 5, 0].map((d) => <circle key={d} cx={row.s1.cx + d} cy={row.s1.cy - d} r={row.s1.r - 6} />)}
                  <text x={row.s1.cx} y={row.s1.cy + 5} textAnchor="middle">+{L.more.hidden} more</text>
                  <ellipse className="vsm-more-env" cx={row.env.cx} cy={row.env.cy} rx={row.env.rx} ry={row.env.ry} />
                  <rect className="vsm-more-mgmt" x={row.mgmt.x} y={row.mgmt.y} width={row.mgmt.w} height={row.mgmt.h} rx={6} />
                  <text x={row.mgmt.x + row.mgmt.w / 2} y={row.mgmt.y + 28} textAnchor="middle" className="vsm-mgmt-kind">show all</text>
                </g>
              ) : null}
            </g>
          );
        })}

        <Box r={L.s3x} cls="vsm-s3x" title="S3*" lit={litBox?.box === "S3*"} {...hit(onAct, ref("S3*"), "S3* audit")} />
        <Box r={L.s2} cls="vsm-s2" title="S2" lit={litBox?.box === "S2"} {...hit(onAct, ref("S2"), "S2 coordination")} />
        <Box r={L.s5} cls="vsm-s5" title="S5 Identity" sub={clip(goal.split("\n")[0] || "policy & closure", 34)} lit={litBox?.box === "S5"}
          {...hit(onAct, ref("S5"), "S5 identity")} />
        <Box r={L.s4} cls="vsm-s4" title="S4 Intelligence" lit={litBox?.box === "S4"}
          sub={s.s4.proposals + s.s4.diagnoses + s.s4.requirements ? [s.s4.proposals && `${s.s4.proposals} proposal${s.s4.proposals === 1 ? "" : "s"}`,
            s.s4.diagnoses && `${s.s4.diagnoses} diagnos${s.s4.diagnoses === 1 ? "is" : "es"}`, s.s4.requirements && `${s.s4.requirements} req.`].filter(Boolean).join(" · ") : "outside & future"}
          {...hit(onAct, ref("S4"), "S4 intelligence")} />
        <Box r={L.s3} cls="vsm-s3" title="S3 Control" top lit={litBox?.box === "S3"} {...hit(onAct, ref("S3"), "S3 control")}>
          <rect className="vsm-bar-bg" x={L.s3.x + 18} y={L.s3.y + 34} width={L.s3.w - 36} height={6} rx={3} />
          <rect className={`vsm-bar${used >= 0.9 ? " is-warn" : ""}`} x={L.s3.x + 18} y={L.s3.y + 34} width={Math.max(budget ? 2 : 0, (L.s3.w - 36) * used)} height={6} rx={3} />
          <text className="vsm-box-sub" x={L.s3.x + L.s3.w / 2} y={L.s3.y + 58} textAnchor="middle">
            {budget != null ? `${money(s.s3.spent)} of ${money(budget)}` : money(s.s3.spent)}
            {" · "}{health ? `${health} health signal${health === 1 ? "" : "s"}` : "healthy"}
          </text>
        </Box>

        <g className={`vsm-alg${open ? " is-open" : ""}${litBox?.box === "alarm" ? " is-lit" : ""}`} {...hit(onAct, ref("alarm"), "Algedonic channel")}>
          <path className="vsm-alg-hit" d={L.algedonic} />
          <path className="vsm-alg-line" d={L.algedonic} />
          <text x={L.algedonicLabel.x} y={L.algedonicLabel.y} textAnchor="middle" className="vsm-alg-label">
            algedonic{alarms.length ? ` · ${open ? `${open} open` : "resolved"}` : ""}
          </text>
        </g>
      </g>
      {zoomChild && (() => {
        const item = unit.s1.find((i) => i.key === zoomChild.key);
        const row = L.rows.find((r) => unit.s1[r.index]?.key === zoomChild.key);
        const child = item?.unitId ? model.units.get(item.unitId) : undefined;
        if (!row || !child) return null;
        return (
          <g ref={zoomChild.fullRef} style={{ opacity: zoomChild.startOpacity }} transform={tf(innerTransform(row.s1, childPlate(child)))} className="vsm-zoom-child">
            <Level model={model} unit={child} />
          </g>
        );
      })()}
    </g>
  );
});

/** The miniature of a unit (inside its parent's S1 circle): same layout, no text. */
export function Mini({ model, unit, rel }: { model: VsmModel; unit: VsmUnit; rel: number }) {
  const L = layoutLevel(unit.s1.length);
  const open = alarmsAt(model, unit.id).some((a) => a.open);
  return (
    <g className="vsm-mini">
      <rect className="vsm-mini-bg" x={0} y={0} width={L.width} height={L.height} rx={24} />
      <ellipse className="vsm-mini-env" cx={L.outside.cx} cy={L.outside.cy} rx={L.outside.rx} ry={L.outside.ry} />
      <path className="vsm-mini-line s3" d={`M ${L.control.x} ${L.control.y1} L ${L.control.x} ${L.control.y2}`} />
      <path className="vsm-mini-line s2" d={`M ${L.rail.x} ${L.s3.y + L.s3.h / 2} L ${L.rail.x} ${L.rail.y2}`} />
      <rect className="vsm-mini-box s5" x={L.s5.x} y={L.s5.y} width={L.s5.w} height={L.s5.h} rx={8} />
      <rect className="vsm-mini-box s4" x={L.s4.x} y={L.s4.y} width={L.s4.w} height={L.s4.h} rx={8} />
      <rect className="vsm-mini-box s3" x={L.s3.x} y={L.s3.y} width={L.s3.w} height={L.s3.h} rx={8} />
      <rect className="vsm-mini-box s3x" x={L.s3x.x} y={L.s3x.y} width={L.s3x.w} height={L.s3x.h} rx={6} />
      <rect className="vsm-mini-box s2" x={L.s2.x} y={L.s2.y} width={L.s2.w} height={L.s2.h} rx={6} />
      {[...L.rows, ...(L.more ? [L.more] : [])].map((row, i) => {
        const item = row.index >= 0 ? unit.s1[row.index] : undefined;
        const child = item?.kind === "unit" && item.unitId ? model.units.get(item.unitId) : undefined;
        const lod = lodFor(rel + 1);
        return (
          <g key={item?.key ?? "more" + i}>
            <ellipse className="vsm-mini-env" cx={row.env.cx} cy={row.env.cy} rx={row.env.rx} ry={row.env.ry} />
            <rect className="vsm-mini-box s1" x={row.mgmt.x} y={row.mgmt.y} width={row.mgmt.w} height={row.mgmt.h} rx={6} />
            {item && (item.kind === "task" || item.kind === "worker") && (
              <circle cx={row.s1.cx} cy={row.s1.cy} r={row.s1.r - 9} style={{ fill: toneVar(item.status) }} className="vsm-mini-fill" />
            )}
            {child && lod === "mini" && (
              <g transform={tf(innerTransform(row.s1, layoutLevel(child.s1.length)))}>
                <Mini model={model} unit={child} rel={rel + 1} />
              </g>
            )}
            {child && lod === "dot" && <circle className="vsm-mini-dot" cx={row.s1.cx} cy={row.s1.cy} r={row.s1.r * 0.42} />}
            <circle className="vsm-mini-s1" cx={row.s1.cx} cy={row.s1.cy} r={row.s1.r} />
          </g>
        );
      })}
      <path className={`vsm-mini-alg${open ? " is-open" : ""}`} d={L.algedonic} />
    </g>
  );
}

/** SVG <defs> shared by every level (the S2 arrowhead). */
export function DiagramDefs() {
  return (
    <defs>
      <marker id="vsm-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="9" markerHeight="9" orient="auto-start-reverse">
        <path d="M 0 0 L 10 5 L 0 10 z" className="vsm-arrow" />
      </marker>
    </defs>
  );
}

export function tf(t: { k: number; x: number; y: number }) {
  return `translate(${t.x},${t.y}) scale(${t.k})`;
}

function cssId(s: string) {
  return s.replace(/[^a-zA-Z0-9_-]/g, "_");
}

export function shortId(id: string, rootId: string | null) {
  if (id === rootId) return "root";
  return rootId && id.startsWith(rootId + ".") ? id.slice(rootId.length + 1) : id;
}

/** The environment oval's text: the first path it owns, then "+n more". */
function envLines(owns: string[], pending: boolean): string[] {
  if (!owns.length) return pending ? [] : ["its environment"];
  const first = owns[0].length > 19 ? owns[0].slice(0, 18) + "…" : owns[0];
  return owns.length > 1 ? [first, `+${owns.length - 1} more`] : [first];
}
