// Small multiples in plain SVG (no chart library): thin lines, faint baseline grid, end labels.
// Colours come from tokens via `tone` → CSS class (rd-mc-<tone>), so both themes work.
export interface MiniSeries {
  label: string;
  points: { x: number; y: number; title?: string }[];
  tone: "fg" | "warn" | "accent" | "muted";
  dashed?: boolean;
}

export function MiniChart({ series, xMax, yMax, yFormat = (v) => String(v), xFormat = (v) => String(v), label, height = 112, width = 280 }: {
  series: MiniSeries[];
  xMax?: number;
  yMax?: number;
  yFormat?: (v: number) => string;
  xFormat?: (v: number) => string;
  label: string;
  height?: number;
  width?: number;
}) {
  const pad = { l: 36, r: 8, t: 8, b: 18 };
  const all = series.flatMap((s) => s.points);
  const xm = xMax ?? Math.max(1e-9, ...all.map((p) => p.x));
  const ym = yMax ?? Math.max(1e-9, ...all.map((p) => p.y));
  const iw = width - pad.l - pad.r;
  const ih = height - pad.t - pad.b;
  const x = (v: number) => pad.l + (iw * v) / (xm || 1);
  const y = (v: number) => pad.t + ih - (ih * Math.min(v, ym)) / (ym || 1);
  return (
    <svg className="rd-mc" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label} preserveAspectRatio="xMidYMid meet">
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line className="rd-mc-grid" x1={pad.l} x2={width - pad.r} y1={y(ym * f)} y2={y(ym * f)} />
          <text className="rd-mc-axis" x={pad.l - 6} y={y(ym * f) + 4} textAnchor="end">{yFormat(ym * f)}</text>
        </g>
      ))}
      <text className="rd-mc-axis" x={pad.l} y={height - 4}>{xFormat(0)}</text>
      <text className="rd-mc-axis" x={width - pad.r} y={height - 4} textAnchor="end">{xFormat(xm)}</text>
      {series.map((s) => (
        <g key={s.label} className={"rd-mc-" + s.tone}>
          {s.points.length > 1 && (
            <polyline fill="none" stroke="currentColor" strokeWidth={1.5} strokeDasharray={s.dashed ? "4 3" : undefined}
              strokeLinejoin="round" points={s.points.map((p) => `${x(p.x)},${y(p.y)}`).join(" ")} />
          )}
          {s.points.map((p, i) => (
            <circle key={i} cx={x(p.x)} cy={y(p.y)} r={i === s.points.length - 1 || s.points.length === 1 ? 2.5 : 1.5} fill="currentColor">
              <title>{p.title ?? `${s.label}: ${yFormat(p.y)} at ${xFormat(p.x)}`}</title>
            </circle>
          ))}
        </g>
      ))}
    </svg>
  );
}

export function Legend({ items }: { items: { label: string; tone: MiniSeries["tone"]; dashed?: boolean }[] }) {
  return (
    <span className="rd-mc-legend">
      {items.map((i) => (
        <span key={i.label} className={"rd-mc-key rd-mc-" + i.tone}>
          <svg width="16" height="8" aria-hidden><line x1="0" x2="16" y1="4" y2="4" stroke="currentColor" strokeWidth="1.5" strokeDasharray={i.dashed ? "4 3" : undefined} /></svg>
          {i.label}
        </span>
      ))}
    </span>
  );
}
