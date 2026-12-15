// Run · VSM (one mode, part B1): the run drawn as Beer's viable system, one level = one unit,
// built from the events (live, or replayed step by step). Click an S1 to select it, double-click
// or "Zoom in" to enter a child unit; Esc, "Zoom out" or the breadcrumb to leave. Wheel / drag /
// pinch pan and zoom freely; zooming far into a child unit's circle enters it.
import { useCallback, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from "react";
import { select } from "d3-selection";
import { zoom as d3zoom, zoomIdentity, zoomTransform, type ZoomBehavior } from "d3-zoom";
import { ChevronLeft, ChevronRight, Maximize2, Pause, Play, SkipForward, ZoomIn, ZoomOut } from "lucide-react";
import { useQuery } from "../../lib/router";
import { STAG_NAME, stagVar, type STag } from "../../lib/stag";
import { Badge, Button, Dot, Icon, IconButton, Skeleton, Tooltip } from "../../ui";
import type { RunTabProps } from "../types";
import { buildCaption } from "./caption";
import { choiceSentence, TOOL_LABEL } from "./choice";
import { DiagramDefs, Level, shortId, type OnAct } from "./Diagram";
import { EventSheet } from "./EventSheet";
import { compose, fitTransform, innerTransform, invert, layoutLevel, type ZoomT } from "./layout";
import { buildVsm, eventBox, eventOwner, treeDepth } from "./model";
import { cutForStep, segments, stepIndices, stepLabel } from "./steps";
import { boxSummary } from "./summary";
import type { BoxRef, UnitChoice, VsmModel } from "./types";
import { breadcrumbs, initialZoom, unitParam, zoomReducer, type ZoomAction, type ZoomState } from "./zoom";
import "./vsm.css";

/** Target under 400 ms (transforms + opacity only). */
export const ZOOM_MS = 320; // measured headless at 380: 388-415 ms; 320 keeps real transitions under 400
const PLAY_MS = 700;

declare global {
  /** __vsmZoomStats: measured zoom transitions. __vsmZoomMs: a slower duration, only for the
   *  screenshot script's frame sequence (scripts/vsm_screenshots.mjs). */
  interface Window { __vsmZoomStats?: { ms: number; frames: number; kind: string }[]; __vsmZoomMs?: number }
}

function reducedMotion() {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

export function VsmTab({ id, detail, events, live }: RunTabProps) {
  // ---- replay: k = null follows the tail (live), else the step on screen
  const steps = useMemo(() => stepIndices(events), [events]);
  const [k, setK] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const K = steps.length;
  const cut = k == null ? events.length : cutForStep(steps, k, events.length);
  const shownStep = k == null ? K : k;
  const model = useMemo(() => buildVsm(events, cut), [events, cut]);
  const modelRef = useRef(model);
  modelRef.current = model;

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => {
      setK((cur) => {
        const next = (cur ?? K) + 1;
        if (next >= K) { setPlaying(false); return null; }
        return next;
      });
    }, PLAY_MS);
    return () => clearInterval(t);
  }, [playing, K]);

  // ---- zoom state + URL (?unit=)
  const reducer = useCallback((s: ZoomState, a: ZoomAction) => zoomReducer(modelRef.current)(s, a), []);
  const [query, setQuery] = useQuery();
  const urlUnit = query.get("unit");
  const [zs, dispatch] = useReducer(reducer, null, () => reducer(initialZoom(model.rootId), { type: "sync", unit: urlUnit }));
  useEffect(() => { dispatch({ type: "sync", unit: urlUnit }); }, [urlUnit, model.rootId]);
  // Write the level to the URL when the user moves (not on mount: a link may name a level that
  // only exists later in a live run).
  const lastPath = useRef(zs.path.join());
  useEffect(() => {
    const key = zs.path.join();
    if (key === lastPath.current || !model.rootId || !zs.path.length) return;
    lastPath.current = key;
    const want = unitParam(zs, model);
    if ((want ?? null) !== (urlUnit ?? null)) setQuery({ unit: want }, { replace: false });
  }, [zs.path.join()]); // eslint-disable-line react-hooks/exhaustive-deps

  // While replaying back in time, the current level may not exist yet: show its deepest ancestor.
  const path = zs.path.filter((u) => model.units.has(u) && !model.units.get(u)!.removed);
  const levelId = zs.anim ? (zs.anim.kind === "in" ? zs.anim.from : zs.anim.to) : path[path.length - 1] ?? model.rootId;
  const unit = levelId ? model.units.get(levelId) : undefined;
  const zoomChildId = zs.anim ? (zs.anim.kind === "in" ? zs.anim.to : zs.anim.from) : null;
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const isExpanded = !!unit && expanded.has(unit.id);
  const layout = useMemo(() => (unit ? layoutLevel(unit.s1.length, { expanded: isExpanded }) : null), [unit, isExpanded]);

  // ---- the lit box: what the step on screen did
  const lit = useMemo<BoxRef | null>(() => {
    if (k == null || cut <= 0) return null;
    const e = events[cut - 1];
    const owner = eventOwner(e, model);
    if (!owner) return null;
    const box = eventBox(e);
    if (box !== "s1") return { unit: owner, box };
    const about = (e.data?.unit_id as string) || null;
    if (about && model.units.get(owner)?.s1.some((s) => s.key === about)) return { unit: owner, box: "s1", item: about };
    const parent = model.units.get(owner)?.parent;
    if (parent && e.unit_id === owner && e.type !== "task_started" && e.type !== "task_finished") return { unit: parent, box: "s1", item: owner };
    if (e.task_id) return { unit: owner, box: "s1", item: "task:" + e.task_id };
    return null;
  }, [k, cut, events, model]);

  // ---- stage: d3-zoom on the svg, the view transform on <g>
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const viewRef = useRef<SVGGElement>(null);
  const parentLayer = useRef<SVGGElement>(null);
  const childFull = useRef<SVGGElement>(null);
  const childMini = useRef<SVGGElement>(null);
  const zoomRef = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const [vp, setVp] = useState({ width: 960, height: 640 });
  const userMoved = useRef(false);
  const animating = useRef(false);
  const pendingT = useRef<ZoomT | null>(null);

  useLayoutEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const measure = () => {
      const r = el.getBoundingClientRect();
      if (r.width > 10 && r.height > 10) setVp((v) => (Math.abs(v.width - r.width) > 1 || Math.abs(v.height - r.height) > 1 ? { width: r.width, height: r.height } : v));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const setT = useCallback((t: ZoomT) => {
    const svg = svgRef.current;
    const z = zoomRef.current;
    if (!svg || !z) return;
    select(svg).call(z.transform, zoomIdentity.translate(t.x, t.y).scale(t.k));
  }, []);
  const getT = (): ZoomT => {
    const svg = svgRef.current;
    if (!svg) return { k: 1, x: 0, y: 0 };
    const t = zoomTransform(svg);
    return { k: t.k, x: t.x, y: t.y };
  };

  const fit = useCallback(() => {
    if (!layout) return;
    userMoved.current = false;
    setT(fitTransform(layout, vp));
  }, [layout, vp, setT]);

  // wheel past a threshold over a child circle → enter it; far out → leave
  const wheelRef = useRef<(t: ZoomT, src: Event | null) => void>(() => {});
  wheelRef.current = (t, src) => {
    if (!src || animating.current || !layout || !unit) return;
    const fitT = fitTransform(layout, vp);
    if (src.type === "wheel" || src.type === "touchmove") {
      const svg = svgRef.current!;
      const r = svg.getBoundingClientRect();
      const ev = src as WheelEvent & { touches?: TouchList };
      const cx = (ev.clientX ?? ev.touches?.[0]?.clientX ?? 0) - r.left;
      const cy = (ev.clientY ?? ev.touches?.[0]?.clientY ?? 0) - r.top;
      const px = (cx - t.x) / t.k, py = (cy - t.y) / t.k;
      for (const row of layout.rows) {
        const item = unit.s1[row.index];
        if (item?.kind !== "unit") continue;
        if (Math.hypot(px - row.s1.cx, py - row.s1.cy) <= row.s1.r && row.s1.r * t.k > 0.42 * Math.min(vp.width, vp.height)) {
          dispatch({ type: "enter", unit: item.unitId! });
          return;
        }
      }
      if (t.k < fitT.k * 0.5 && zs.path.length > 1) dispatch({ type: "exit" });
    }
  };

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const z = d3zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.05, 40])
      .extent(() => [[0, 0], [svg.clientWidth || 960, svg.clientHeight || 640]])
      .on("zoom", (ev) => {
        viewRef.current?.setAttribute("transform", ev.transform.toString());
        if (ev.sourceEvent) {
          userMoved.current = true;
          wheelRef.current({ k: ev.transform.k, x: ev.transform.x, y: ev.transform.y }, ev.sourceEvent);
        }
      });
    zoomRef.current = z;
    select(svg).call(z).on("dblclick.zoom", null);
    return () => { select(svg).on(".zoom", null); };
  }, []);

  // fit when the level, the viewport or the plate size changes (unless the user moved the view)
  const plateKey = layout ? `${levelId}:${layout.height}` : "";
  useLayoutEffect(() => {
    if (!layout || animating.current || zs.anim) return;
    if (pendingT.current) { setT(pendingT.current); pendingT.current = null; return; }
    if (!userMoved.current) setT(fitTransform(layout, vp));
  }, [plateKey, vp.width, vp.height, zs.anim]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- the semantic zoom animation (transforms + opacity, rAF)
  useLayoutEffect(() => {
    const a = zs.anim;
    if (!a || !layout || !unit) return;
    const row = layout.rows.find((r) => unit.s1[r.index]?.unitId === zoomChildId);
    const child = zoomChildId ? model.units.get(zoomChildId) : undefined;
    if (!row || !child) { dispatch({ type: "done" }); return; }
    const childPlate = layoutLevel(child.s1.length);
    const inner = innerTransform(row.s1, childPlate);
    const now = getT();
    const from = a.kind === "in" ? now : compose(now, invert(inner));
    const to = a.kind === "in" ? compose(fitTransform(childPlate, vp), invert(inner)) : fitTransform(layout, vp);
    const anchor = { x: row.s1.cx, y: row.s1.cy };
    const s0 = { x: from.k * anchor.x + from.x, y: from.k * anchor.y + from.y };
    const s1 = { x: to.k * anchor.x + to.x, y: to.k * anchor.y + to.y };
    const op = (p: number) => {
      const fullO = a.kind === "in" ? p : 1 - p;
      if (childFull.current) childFull.current.style.opacity = String(fullO);
      if (childMini.current) childMini.current.style.opacity = String(1 - fullO);
      if (parentLayer.current) parentLayer.current.style.opacity = String(1 - fullO);
    };
    const finish = () => {
      animating.current = false;
      userMoved.current = false;
      // Seamless swap: the child plate stays exactly where it is on screen.
      pendingT.current = a.kind === "in" ? compose(to, inner) : to;
      dispatch({ type: "done" });
    };
    setT(from);
    op(0);
    if (reducedMotion()) { setT(to); finish(); return; }
    animating.current = true;
    const t0 = performance.now();
    let frames = 0;
    let raf = 0;
    const step = (t: number) => {
      frames++;
      const p = Math.min(1, (t - t0) / (window.__vsmZoomMs ?? ZOOM_MS));
      const e = ease(p);
      const kk = Math.exp(Math.log(from.k) + (Math.log(to.k) - Math.log(from.k)) * e);
      const sx = s0.x + (s1.x - s0.x) * e, sy = s0.y + (s1.y - s0.y) * e;
      setT({ k: kk, x: sx - kk * anchor.x, y: sy - kk * anchor.y });
      op(Math.min(1, Math.max(0, (e - 0.15) / 0.7)));
      if (p < 1) raf = requestAnimationFrame(step);
      else {
        (window.__vsmZoomStats ??= []).push({ ms: Math.round(performance.now() - t0), frames, kind: a.kind });
        finish();
      }
    };
    raf = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(raf); animating.current = false; };
  }, [zs.anim]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- hover tooltip + side sheet
  const [hover, setHover] = useState<{ ref: BoxRef; x: number; y: number } | null>(null);
  const [sheet, setSheet] = useState<BoxRef | null>(null);
  const onAct: OnAct = useCallback((act, ref, e) => {
    if (act === "leave") { setHover(null); return; }
    if (act === "enter" || act === "focus") {
      const r = wrapRef.current?.getBoundingClientRect();
      setHover({ ref, x: e.clientX - (r?.left ?? 0), y: e.clientY - (r?.top ?? 0) });
      return;
    }
    const m = modelRef.current;
    const item = ref.item ? m.units.get(ref.unit)?.s1.find((s) => s.key === ref.item) : undefined;
    if (ref.box === "s1" && item) {
      if (act === "dblclick") {
        if (item.kind === "unit") dispatch({ type: "enter", unit: item.unitId! });
        else setSheet(ref);
      } else dispatch({ type: "select", key: item.key });
      return;
    }
    setSheet(ref);
  }, []);

  // Esc zooms out (the sheet handles its own Esc)
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || sheet || e.defaultPrevented) return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      dispatch({ type: "esc" });
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [sheet]);

  const crumbs = breadcrumbs(model, { ...zs, path: path.length ? path : zs.path });
  const depth = treeDepth(model);
  const selectedItem = unit?.s1.find((s) => s.key === zs.selected) ?? null;
  const canEnter = selectedItem?.kind === "unit";
  const contract = !!detail.header?.contract_sample;

  if (!model.rootId || !unit || !layout) {
    return (
      <div className="vsm" data-testid="vsm-tab">
        <div className="vsm-skeleton" aria-busy="true">
          <Skeleton width={236} height={58} />
          <Skeleton width={236} height={58} />
          <Skeleton width={236} height={70} />
          <div className="vsm-skeleton-rows">
            {[0, 1, 2].map((i) => <div key={i} className="vsm-skeleton-row"><Skeleton width={120} height={70} /><Skeleton width={96} height={96} style={{ borderRadius: "50%" }} /><Skeleton width={120} height={44} /></div>)}
          </div>
          <p className="ui-faint">{events.length ? "Waiting for the first unit to start…" : "No events yet. The diagram builds itself as the run starts."}</p>
        </div>
        {K > 0 && <Replay k={shownStep} K={K} playing={playing} live={live && k == null} label={null} setK={setK} setPlaying={setPlaying} />}
      </div>
    );
  }

  const tip = hover ? boxSummary(model, events.slice(0, cut), hover.ref) : null;
  const stepEvent = k != null && cut > 0 ? events[cut - 1] : null;

  return (
    <div className="vsm" data-testid="vsm-tab">
      <div className="vsm-toolbar">
        <nav className="vsm-crumbs" aria-label="Level">
          <span className="vsm-crumb-run">Run</span>
          {crumbs.map((c, i) => (
            <span key={c.id} className="vsm-crumb">
              <span aria-hidden className="vsm-crumb-sep">›</span>
              {i === crumbs.length - 1 ? (
                <span aria-current="page" className="ui-mono" title={c.title}>{c.label}</span>
              ) : (
                <button type="button" className="vsm-crumb-btn ui-mono" title={c.title} onClick={() => dispatch({ type: "jump", unit: c.id })}>{c.label}</button>
              )}
            </span>
          ))}
        </nav>
        <div className="vsm-tools">
          <Button size="sm" icon={<Icon icon={ZoomOut} size={14} />} disabled={zs.path.length <= 1 || !!zs.anim} onClick={() => dispatch({ type: "exit" })}>Zoom out</Button>
          <Button size="sm" variant={canEnter ? "primary" : "secondary"} icon={<Icon icon={ZoomIn} size={14} />} disabled={!canEnter || !!zs.anim}
            onClick={() => dispatch({ type: "enter" })}>Zoom in</Button>
          <IconButton label="Fit to screen" icon={<Icon icon={Maximize2} size={14} />} onClick={fit} />
        </div>
      </div>
      <div className="vsm-level-line">
        <span className="vsm-level-n">Level {crumbs.length} of {depth + 1}:</span>{" "}
        <span className="vsm-level-title" title={unit.goal}>{unit.title}</span>
        {contract && (
          <Tooltip content={String(detail.header?.note ?? "Not a recording")}><span><Badge tone="warn">Contract sample</Badge></span></Tooltip>
        )}
        {live && k == null && <span className="vsm-live"><Dot tone="live" />Live</span>}
      </div>
      <p className="vsm-caption" data-testid="vsm-caption">{buildCaption(model, unit.id)}</p>

      <div className="vsm-main">
        <div className="vsm-canvas" ref={wrapRef} onClick={() => dispatch({ type: "select", key: null })}>
          <svg ref={svgRef} className="vsm-svg" width="100%" height="100%" role="img" aria-label={`Viable system diagram of ${unit.title}`}>
            <DiagramDefs />
            <g ref={viewRef}>
              <Level
                key={levelId}
                model={model}
                unit={unit}
                layout={layout}
                selected={zs.selected}
                lit={lit}
                onAct={zs.anim ? undefined : onAct}
                onMore={() => setExpanded((s) => new Set(s).add(unit.id))}
                parentRef={parentLayer}
                zoomChild={zoomChildId ? {
                  key: unit.s1.find((s) => s.unitId === zoomChildId)?.key ?? zoomChildId,
                  fullRef: childFull, miniRef: childMini, startOpacity: zs.anim?.kind === "out" ? 1 : 0,
                } : undefined}
              />
            </g>
          </svg>
          {tip && hover && (
            <div className="vsm-tip" role="tooltip" style={{ left: Math.min(hover.x + 14, vp.width - 300), top: Math.max(4, hover.y + 14) }}>
              <div className="vsm-tip-title">{tip.title}</div>
              {tip.lines.map((l, i) => <div key={i} className="vsm-tip-line">{l}</div>)}
              {tip.last && <div className="vsm-tip-last">Last: {tip.last}</div>}
              <div className="vsm-tip-hint">{hover.ref.box === "s1" ? "Click to select · double-click to open" : "Click for its events"}</div>
            </div>
          )}
          {isExpanded && unit.s1.length > 7 && (
            <Button size="sm" className="vsm-fewer" onClick={() => setExpanded((s) => { const n = new Set(s); n.delete(unit.id); return n; })}>Show fewer</Button>
          )}
        </div>
        <aside className="vsm-side">
          <ChoiceCard choices={unit.choices} />
          {selectedItem && (
            <section className="vsm-card" aria-label="Selected part">
              <h3>Selected S1</h3>
              <p className="vsm-sel-title">{selectedItem.title}</p>
              <p className="ui-faint">{selectedItem.kind === "unit" ? "A viable unit" : selectedItem.kind === "task" ? "A task" : selectedItem.kind === "worker" ? "The unit's own worker" : "Not started"}
                {" · "}{selectedItem.status.replace(/_/g, " ")}</p>
              <div className="vsm-sel-actions">
                {selectedItem.kind === "unit" && <Button size="sm" variant="primary" onClick={() => dispatch({ type: "enter" })}>Zoom in</Button>}
                <Button size="sm" onClick={() => setSheet({ unit: unit.id, box: "s1", item: selectedItem.key })}>Its events</Button>
              </div>
            </section>
          )}
          {depth >= 2 && <Minimap model={model} path={path} onJump={(u) => dispatch({ type: "jump", unit: u })} />}
        </aside>
      </div>

      <Legend />
      <Replay k={shownStep} K={K} playing={playing} live={live && k == null} setK={setK} setPlaying={setPlaying}
        label={stepEvent ? stepLabel(stepEvent, model.rootId) : null} />

      <EventSheet runId={id} events={events} cut={cut} model={model} target={sheet} onClose={() => setSheet(null)} />
    </div>
  );
}

function ChoiceCard({ choices }: { choices: UnitChoice[] }) {
  if (!choices.length) {
    return (
      <section className="vsm-card" aria-label="The unit's choice">
        <h3>The unit's choice</h3>
        <p className="ui-faint">Not chosen yet.</p>
      </section>
    );
  }
  return (
    <section className="vsm-card vsm-choice" aria-label="The unit's choice">
      <h3>The unit's choice</h3>
      {choices.map((c, i) => (
        <div key={i} className="vsm-choice-one">
          <p className="vsm-choice-when">{c.when === "mid_work" ? `Mid-work${c.by ? `, asked by ${c.by}` : ""}` : "At the start"}
            {c.source === "legacy" && <span className="ui-faint"> · from the older decision events</span>}</p>
          <p className="vsm-choice-line">It {choiceSentence(c)}.</p>
          <ol className="vsm-attempts">
            {c.attempts.map((a) => (
              <li key={a.attempt + a.tool} className={a.accepted === false ? "is-refused" : a.accepted ? "is-ok" : "is-wait"}>
                <span className="vsm-tool">{TOOL_LABEL[a.tool]}</span>
                <span className="vsm-verdict">{a.accepted == null ? "checking…" : a.accepted ? "accepted" : "refused"}</span>
                {a.forced && <span className="ui-faint"> · asked for</span>}
                {a.refused && <div className="vsm-refused">{a.refused}</div>}
                <Rules rules={a.rules} />
              </li>
            ))}
          </ol>
        </div>
      ))}
    </section>
  );
}

function Rules({ rules }: { rules: UnitChoice["attempts"][number]["rules"] }) {
  if (!rules.length) return null;
  const row = (r: (typeof rules)[number], j: number) => (
    <li key={j} className={r.passed ? "is-pass" : "is-fail"} title={r.detail}>
      <span aria-hidden>{r.passed ? "✓" : "✗"}</span> {r.rule}{!r.hard && <span className="ui-faint"> (advice)</span>}
      {r.detail && <span className="ui-faint"> · {r.detail.length > 70 ? r.detail.slice(0, 69) + "…" : r.detail}</span>}
    </li>
  );
  if (rules.length <= 5) return <ul className="vsm-rules">{rules.map(row)}</ul>;
  const failed = rules.filter((r) => !r.passed);
  const passed = rules.filter((r) => r.passed);
  return (
    <>
      {failed.length > 0 && <ul className="vsm-rules">{failed.map(row)}</ul>}
      <details className="vsm-rules-more">
        <summary>{passed.length} rule{passed.length === 1 ? "" : "s"} passed</summary>
        <ul className="vsm-rules">{passed.map(row)}</ul>
      </details>
    </>
  );
}

function Minimap({ model, path, onJump }: { model: VsmModel; path: string[]; onJump: (u: string) => void }) {
  const cur = path[path.length - 1];
  const on = new Set(path);
  const rows = model.order.map((id) => model.units.get(id)!).filter((u) => !u.removed);
  const H = 20;
  return (
    <section className="vsm-card vsm-minimap" aria-label="Tree">
      <h3>Tree</h3>
      <svg width="100%" height={rows.length * H + 6} role="list">
        {rows.map((u, i) => {
          const p = u.parent ? rows.findIndex((r) => r.id === u.parent) : -1;
          const x = 10 + u.depth * 16;
          return (
            <g key={u.id} role="listitem">
              {p >= 0 && <path className="vsm-mm-edge" d={`M ${10 + (u.depth - 1) * 16} ${p * H + 12} L ${10 + (u.depth - 1) * 16} ${i * H + 12} L ${x} ${i * H + 12}`} />}
              <g className={`vsm-mm-node${u.id === cur ? " is-current" : on.has(u.id) ? " is-path" : ""}`} role="button" tabIndex={0}
                aria-label={`Go to ${shortId(u.id, model.rootId)}`} onClick={() => onJump(u.id)}
                onKeyDown={(e) => { if (e.key === "Enter") onJump(u.id); }}>
                <circle cx={x} cy={i * H + 12} r={u.id === cur ? 6 : 4.5} />
                <text x={x + 12} y={i * H + 16}>{shortId(u.id, model.rootId)} · {u.title.length > 22 ? u.title.slice(0, 21) + "…" : u.title}</text>
              </g>
            </g>
          );
        })}
      </svg>
    </section>
  );
}

const LEGEND: { tag: STag | "env"; label: string }[] = [
  { tag: "S1", label: "S1 operations" }, { tag: "S2", label: "S2 coordination" }, { tag: "S3", label: "S3 control" },
  { tag: "S3*", label: "S3* audit" }, { tag: "S4", label: "S4 intelligence" }, { tag: "S5", label: "S5 identity" },
  { tag: "alarm", label: "alarm" }, { tag: "env", label: "environment" },
];

function Legend() {
  return (
    <ul className="vsm-legend" aria-label="Legend">
      {LEGEND.map((l) => (
        <li key={l.tag}>
          <span className="vsm-swatch" style={{ background: l.tag === "env" ? "var(--sys-env)" : stagVar(l.tag).fg }} />
          <span title={l.tag === "env" ? "" : STAG_NAME[l.tag]}>{l.label}</span>
        </li>
      ))}
    </ul>
  );
}

function Replay({ k, K, playing, live, label, setK, setPlaying }: {
  k: number; K: number; playing: boolean; live: boolean; label: string | null;
  setK: (f: (k: number | null) => number | null) => void; setPlaying: (p: boolean) => void;
}) {
  const segs = segments(K);
  const go = (n: number) => setK(() => (n >= K ? null : Math.max(0, n)));
  return (
    <div className="vsm-replay" aria-label="Replay">
      <div className="vsm-segs" role="group" aria-label={`Step ${k} of ${K}`}>
        {segs.map((s, i) => (
          <button key={i} type="button" className={"vsm-seg" + (s.to <= k ? " is-done" : s.from <= k ? " is-part" : "")}
            aria-label={`Step ${s.to}`} onClick={() => { setPlaying(false); go(s.to); }} />
        ))}
      </div>
      <div className="vsm-replay-row">
        <Button size="sm" icon={<Icon icon={ChevronLeft} size={14} />} disabled={k <= 0} onClick={() => { setPlaying(false); go(k - 1); }}>Previous</Button>
        <Button size="sm" icon={<Icon icon={playing ? Pause : Play} size={14} />}
          onClick={() => {
            if (playing) { setPlaying(false); return; }
            if (k >= K) setK(() => 0);
            setPlaying(true);
          }}>{playing ? "Pause" : "Play"}</Button>
        <Button size="sm" icon={<Icon icon={ChevronRight} size={14} />} disabled={k >= K} onClick={() => { setPlaying(false); go(k + 1); }}>Next</Button>
        <IconButton label="Latest" icon={<Icon icon={SkipForward} size={14} />} disabled={k >= K} onClick={() => { setPlaying(false); go(K); }} />
        <span className="vsm-step">Step {k} of {K}{live ? " · following live" : ""}</span>
        {label && <span className="vsm-step-label" title={label}>{label}</span>}
      </div>
    </div>
  );
}
