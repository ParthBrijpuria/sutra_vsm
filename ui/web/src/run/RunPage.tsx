// Run page shell (DESIGN.md §4 "Run page"). v3: the header leads with the goal, an outlined state
// pill ("Working · part 2 of 3", "Needs your answer", "Failed"), spend and elapsed time, and the one
// action if there is one; ids, engine/model and structure details wait in the More menu. Then the
// sticky live bar + routed tabs, the question or decision card that needs the person, and the tab
// beside the run side panel (Structure, Plan & budget) on the tabs where it helps.
import { useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { Copy, ExternalLink, MessageCircleQuestion, MoreHorizontal, RotateCcw } from "lucide-react";
import { RUN_TAB_LABELS, resolveRunTab, runHref, type RunTab } from "../lib/router";
import {
  Button, Callout, copyText, Duration, ErrorBoundary, fmtCost, Icon, IconButton, Loading, Menu, MenuItem, MenuLabel, MenuSeparator,
  RelTime, Skeleton, StatusBadge, Tabs, toast, useNow,
} from "../ui";
import { setActiveRun } from "../ui/shell/events";
import { RunDecision, type LiveRequest } from "./cards/RunDecision";
import { runSituation } from "./side/model";
import { QUESTION_CARD_ID, RunQuestions } from "./cards/RunQuestions";
import { LiveBar, type LiveBarRequest } from "./LiveBar";
import { runSummary, visibleRunTabs, WIDE_TABS } from "./model";
import { indexUnits } from "./rc/model";
import { partLabel, runPlan } from "./side/model";
import { RunSidePanel } from "./side/RunSidePanel";
import { DecisionsTab } from "./tabs/DecisionsTab";
import { DeliverableTab } from "./tabs/DeliverableTab";
import { OrganisationTab } from "./tabs/OrganisationTab";
import { OverviewTab } from "./tabs/OverviewTab";
import { RawTab } from "./tabs/RawTab";
import { RegulationTab } from "./tabs/RegulationTab";
import { TimelineTab } from "./tabs/TimelineTab";
import type { RunTabProps } from "./types";
import { useRun } from "./useRun";
import { VsmTab } from "./vsm/VsmTab";
import "../stage.css";
import "./run.css";

const TAB_COMPONENTS: Record<RunTab, ComponentType<RunTabProps>> = {
  vsm: VsmTab,
  overview: OverviewTab,
  organisation: OrganisationTab,
  timeline: TimelineTab,
  decisions: DecisionsTab,
  regulation: RegulationTab,
  deliverable: DeliverableTab,
  raw: RawTab,
};

/** Tabs that get the side panel beside them. VSM, Organisation and Raw are already full-width
 *  structure; Deliverable and Regulation need the room for files and charts. */
export const SIDE_PANEL_TABS = new Set<RunTab>(["overview", "timeline"]);

/** `tab` is the raw route segment: a v2 tab, a legacy v1 tab (unit, canvas) or anything else
 *  (falls back to VSM, the first tab). */
export function RunPage({ id, tab }: { id: string; tab?: string }) {
  const { detail, events, live, err, resume } = useRun(id);
  const seen = useRef(new Set<RunTab>());
  const [liveRequest, setLiveRequest] = useState<LiveBarRequest | null>(null);
  const tabs = detail ? visibleRunTabs(detail, events, seen.current) : [];
  const requested = resolveRunTab(tab).tab;
  const current: RunTab = tabs.find((t) => t.id === requested)?.id ?? "vsm";
  const summary = detail ? runSummary(detail, events) : null;
  const tabKey = tabs.map((t) => t.id).join(",");
  const part = useMemo(() => {
    if (!detail?.unit || !live || detail.unit.status !== "running") return null;
    return partLabel(runPlan(detail, events, indexUnits(detail.unit), live));
  }, [detail, events, live]);

  useEffect(() => {
    if (!summary) return;
    setActiveRun({ id, title: summary.title, tabs: tabs.map((t) => ({ id: t.id, label: t.label, href: runHref(id, t.id) })) });
  }, [id, tabKey, summary?.title]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => setActiveRun(null), [id]);

  if (!detail || !summary) {
    return (
      <div className="rp">
        <div className="rp-header">
          {err ? (
            <Callout tone="info" title="Waiting for the run to start…">{err}</Callout>
          ) : (
            <Loading label="Loading run…">
              <Skeleton width="70%" height={28} />
              <Skeleton width={320} height={16} style={{ marginTop: 12 }} />
            </Loading>
          )}
        </div>
      </div>
    );
  }

  const Tab = TAB_COMPONENTS[current];
  const props: RunTabProps = { id, detail, events, live, resume };
  const withSide = SIDE_PANEL_TABS.has(current);
  const request = (mode: LiveRequest) => setLiveRequest((r) => ({ mode, n: (r?.n ?? 0) + 1 }));
  // The Overview tab leads with the question itself; every other tab shows it above its content.
  const question = current !== "overview" && <RunQuestions id={id} unit={detail.unit} resume={resume} />;
  return (
    <div className="rp">
      <RunHeader id={id} summary={summary} live={live} part={part}
        decisionOffersRerun={!!runSituation(detail, events, live)?.actions.includes("rerun")} />
      <div className="rp-sticky">
        <div className="rp-livebar"><LiveBar {...props} request={liveRequest} /></div>
        <Tabs
          className="rp-tabs"
          label="Run sections"
          current={current}
          items={tabs.map((t) => ({ id: t.id, label: t.label, href: runHref(id, t.id), count: t.count }))}
        />
      </div>
      <div
        className={"rp-body" + (WIDE_TABS.has(current) ? " is-wide" : "") + (withSide ? " has-side" : "")}
        key={current}
        role="region"
        aria-label={RUN_TAB_LABELS[current]}
      >
        <div className="rp-main">
          {question}
          <RunDecision detail={detail} events={events} live={live} onRequest={request} />
          <ErrorBoundary title={`The ${RUN_TAB_LABELS[current]} tab failed to render`}>
            <Tab {...props} />
          </ErrorBoundary>
        </div>
        {withSide && (
          <aside className="rp-side" aria-label="Structure and plan">
            <ErrorBoundary title="The side panel failed to render">
              <RunSidePanel id={id} detail={detail} events={events} live={live} />
            </ErrorBoundary>
          </aside>
        )}
      </div>
    </div>
  );
}

function RunHeader({ id, summary: s, live, part, decisionOffersRerun }: {
  id: string; summary: ReturnType<typeof runSummary>; live: boolean; part: string | null;
  /** The decision card already offers Re-run as its blue option: don't show a second one here. */
  decisionOffersRerun?: boolean;
}) {
  const now = useNow(1000, live);
  const liveDuration = live && s.startedAt ? Math.max(0, (now - Date.parse(s.startedAt)) / 1000) : null;
  const rerun = s.task && s.task !== "goal" ? `#/new/${encodeURIComponent(s.task)}` : null;
  const waiting = s.status === "needs_human";
  const working = live && !waiting;
  const structure = [
    s.mode,
    s.depth != null && s.depth > 0 ? `depth ${s.depth}` : null,
    s.units ? `${s.units} ${s.units === 1 ? "unit" : "units"}` : null,
  ].filter(Boolean).join(" · ");
  const focusQuestion = () => {
    const card = document.getElementById(QUESTION_CARD_ID);
    card?.scrollIntoView?.({ block: "center" });
    card?.querySelector<HTMLTextAreaElement>("textarea")?.focus();
  };
  return (
    <header className="rp-header">
      <div className="rp-crumbs">
        <nav aria-label="Breadcrumb" className="ui-breadcrumb rp-breadcrumb">
          <a href="#/runs">Runs</a>
          <span aria-hidden>/</span>
          <span className="rp-crumb-title">{s.title}</span>
        </nav>
        <div className="rp-actions">
          {/* The question card's own button is the page's one blue action; this one jumps to it. */}
          {waiting && (
            <Button size="sm" icon={<Icon icon={MessageCircleQuestion} size={14} />} onClick={focusQuestion}>Answer</Button>
          )}
          {rerun && !live && !waiting && !decisionOffersRerun && <Button size="sm" href={rerun} icon={<Icon icon={RotateCcw} size={14} />}>Re-run</Button>}
          <Menu
            label="Run details and actions"
            width={280}
            trigger={(p) => <IconButton {...p} label="Run details and actions" icon={<Icon icon={MoreHorizontal} />} />}
          >
            <MenuLabel>Run <span className="ui-mono">{id}</span></MenuLabel>
            {structure && <MenuLabel>{structure}</MenuLabel>}
            {s.model && <MenuLabel>Model <span className="ui-mono">{s.model}</span></MenuLabel>}
            {s.startedAt && <MenuLabel>Started <RelTime value={s.startedAt} /></MenuLabel>}
            <MenuSeparator />
            <MenuItem icon={<Icon icon={Copy} />} onSelect={() => copyText(id).then(() => toast({ title: "Copied run id", description: id, tone: "ok" }))}>
              Copy run id
            </MenuItem>
            <MenuItem icon={<Icon icon={ExternalLink} />} href={`/api/runs/${id}`} external>Open run JSON</MenuItem>
            {rerun && (live || waiting || decisionOffersRerun) && <MenuItem icon={<Icon icon={RotateCcw} />} href={rerun}>Re-run</MenuItem>}
          </Menu>
        </div>
      </div>
      <h1 className="rp-goal" title={s.goal}>{s.goal || s.title}</h1>
      <div className="rp-facts">
        <StatusBadge
          status={working ? null : s.status}
          label={working ? ["Working", part].filter(Boolean).join(" · ") : undefined}
        />
        {(s.spent != null || s.budget != null) && (
          <span className="rp-fact ui-mono" aria-label="Spend">
            {fmtCost(s.spent)}{s.budget != null && <span className="rp-fact-of"> of {fmtCost(s.budget)}</span>}
          </span>
        )}
        <span className="rp-fact ui-mono" aria-label="Elapsed"><Duration seconds={liveDuration ?? s.duration} /></span>
      </div>
    </header>
  );
}
