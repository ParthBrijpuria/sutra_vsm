// Deterministic layout of one level (one unit = Beer's diagram, docs/refs/vsm_beer_diagram.png),
// in plate units. Pure: (number of S1 parts, options) → positions; (plate, viewport) → transform.
//
//            S5 Identity
//  (outside) S4 Intelligence
//            S3 Control ─────────────┐
//        S3*      ┆               S2 ┤
//  (env) ─ (S1) ─ [local mgmt] ──────▶
//  (env) ─ (S1) ─ [local mgmt] ──────▶
//   ╰──────────── algedonic ─────────╯ (up to S5)
export const MAX_VISIBLE = 7;

export const PLATE_W = 800;
const TOP = 318; // first row centre is TOP + ROW_H / 2
export const ROW_H = 124;
const BOTTOM = 96;

export interface Rect { x: number; y: number; w: number; h: number }
export interface Circle { cx: number; cy: number; r: number }
export interface Ellipse { cx: number; cy: number; rx: number; ry: number }

export interface Row {
  /** Index into the S1 list; -1 for the "+n more" stack. */
  index: number;
  y: number;
  env: Ellipse;
  s1: Circle;
  mgmt: Rect;
}

export interface LevelLayout {
  width: number;
  height: number;
  s5: Rect;
  s4: Rect;
  s3: Rect;
  s3x: Rect;
  s2: Rect;
  outside: Ellipse;
  rail: { x: number; y1: number; y2: number };
  /** The S3* audit channel: a teal bus between the S1 circles and local management. */
  audit: { x: number; y1: number; y2: number };
  control: { x: number; y1: number; y2: number };
  rows: Row[];
  /** The "+n more" stack row, when parts are hidden. */
  more: (Row & { hidden: number }) | null;
  algedonic: string;
  algedonicLabel: { x: number; y: number };
}

export interface LayoutOptions {
  expanded?: boolean;
  max?: number;
}

/** How many S1 rows show, and how many hide behind the "+n more" stack. */
export function visibleCount(n: number, opts: LayoutOptions = {}): { shown: number; hidden: number } {
  const max = opts.max ?? MAX_VISIBLE;
  const total = Math.max(1, n);
  if (opts.expanded || total <= max) return { shown: total, hidden: 0 };
  return { shown: max, hidden: total - max };
}

const ENV_CX = 104;
const S1_CX = 284;
const S1_R = 50;
const MGMT_X = 402;
const MGMT_W = 132;
const MGMT_H = 46;
const CX = MGMT_X + MGMT_W / 2; // control line and the S5/S4/S3 column
const RAIL_X = 676;
const AUDIT_X = 368; // between the S1 circles (right edge 334) and local management (402)
/** Each S1's audit branch leaves the bus this far above the row's centre. */
export const AUDIT_DY = 36;

function row(index: number, i: number): Row {
  const y = TOP + ROW_H / 2 + i * ROW_H;
  return {
    index, y,
    env: { cx: ENV_CX, cy: y, rx: 84, ry: 52 },
    s1: { cx: S1_CX, cy: y, r: S1_R },
    mgmt: { x: MGMT_X, y: y - MGMT_H / 2, w: MGMT_W, h: MGMT_H },
  };
}

export function layoutLevel(n: number, opts: LayoutOptions = {}): LevelLayout {
  const { shown, hidden } = visibleCount(n, opts);
  const rows: Row[] = [];
  for (let i = 0; i < shown; i++) rows.push(row(i, i));
  const more = hidden ? { ...row(-1, shown), hidden } : null;
  const lastY = (more ?? rows[rows.length - 1]).y;
  const height = lastY + ROW_H / 2 + BOTTOM;
  const boxW = 236;
  const s5 = { x: CX - boxW / 2, y: 18, w: boxW, h: 58 };
  const s4 = { x: CX - boxW / 2, y: 104, w: boxW, h: 58 };
  const s3 = { x: CX - boxW / 2, y: 190, w: boxW, h: 70 };
  const s3x = { x: AUDIT_X - 38, y: 282, w: 76, h: 30 };
  const s2 = { x: RAIL_X - 41, y: 282, w: 82, h: 30 };
  const bottom = lastY + S1_R + 34;
  const right = PLATE_W - 34;
  const r = 18;
  // From under the S1 column, along the bottom, up the right edge, into S5's right side.
  const algedonic = [
    `M ${S1_CX} ${lastY + S1_R}`,
    `L ${S1_CX} ${bottom - r}`,
    `Q ${S1_CX} ${bottom} ${S1_CX + r} ${bottom}`,
    `L ${right - r} ${bottom}`,
    `Q ${right} ${bottom} ${right} ${bottom - r}`,
    `L ${right} ${s5.y + s5.h / 2 + r}`,
    `Q ${right} ${s5.y + s5.h / 2} ${right - r} ${s5.y + s5.h / 2}`,
    `L ${s5.x + s5.w + 6} ${s5.y + s5.h / 2}`,
  ].join(" ");
  return {
    width: PLATE_W, height, s5, s4, s3, s3x, s2,
    outside: { cx: 150, cy: s4.y + s4.h / 2, rx: 118, ry: 50 },
    rail: { x: RAIL_X, y1: s2.y + s2.h, y2: lastY },
    audit: { x: AUDIT_X, y1: s3x.y + s3x.h, y2: lastY - AUDIT_DY },
    control: { x: CX, y1: s3.y + s3.h, y2: lastY - MGMT_H / 2 },
    rows, more, algedonic,
    algedonicLabel: { x: (S1_CX + right) / 2, y: bottom + 18 },
  };
}

export interface ZoomT { k: number; x: number; y: number }

/** The transform that fits a plate into a viewport (centred, with padding). */
export function fitTransform(plate: { width: number; height: number }, viewport: { width: number; height: number }, pad = 16): ZoomT {
  const w = Math.max(1, viewport.width - pad * 2);
  const h = Math.max(1, viewport.height - pad * 2);
  const k = Math.min(w / plate.width, h / plate.height);
  return { k, x: (viewport.width - plate.width * k) / 2, y: (viewport.height - plate.height * k) / 2 };
}

/** Where a child's plate sits inside its S1 circle (a rectangle inscribed in the circle). */
export function innerTransform(circle: Circle, plate: { width: number; height: number }, fill = 0.9): ZoomT {
  const a = plate.width / plate.height;
  const w = (2 * circle.r * a) / Math.sqrt(1 + a * a);
  const m = (w / plate.width) * fill;
  return { k: m, x: circle.cx - (plate.width * m) / 2, y: circle.cy - (plate.height * m) / 2 };
}

/** a ∘ b: apply b, then a. */
export function compose(a: ZoomT, b: ZoomT): ZoomT {
  return { k: a.k * b.k, x: a.k * b.x + a.x, y: a.k * b.y + a.y };
}

/** The inverse of a transform. */
export function invert(t: ZoomT): ZoomT {
  return { k: 1 / t.k, x: -t.x / t.k, y: -t.y / t.k };
}

/** Level of detail for a unit drawn `rel` levels below the one on screen: the full diagram,
 *  a miniature (legible down to 2 levels), or a dot below that. */
export type Lod = "full" | "mini" | "dot";
export function lodFor(rel: number): Lod {
  if (rel <= 0) return "full";
  if (rel <= 2) return "mini";
  return "dot";
}

/** "ledger/ +2" for an environment oval. */
export function ownsLabel(owns: string[], max = 18): string {
  if (!owns.length) return "";
  const first = owns[0].length > max ? owns[0].slice(0, max - 1) + "…" : owns[0];
  return owns.length > 1 ? `${first} +${owns.length - 1}` : first;
}
