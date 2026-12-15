// Run page shell (DESIGN.md §4.3): breadcrumb, goal, status + facts row, routed tabs, a sticky
// slot for the live bar, then the current tab. Tabs themselves live in ./tabs (parts C and D).
import { useEffect, useRef, type ComponentType } from "react";
import { Copy, ExternalLink, MoreHorizontal, RotateCcw } from "lucide-react";
import { RUN_TAB_LABELS, resolveRunTab, runHref, type RunTab } from "../lib/router";
import {
  Button, Callout, copyText, Duration, ErrorBoundary, Icon, IconButton, Id, Loading, Menu, MenuItem, Meter, RelTime, Skeleton,
  StatusBadge, Tabs, toast, useNow,
} from "../ui";
import { setActiveRun } from "../ui/shell/events";
import { LiveBar } from "./LiveBar";
import { runSummary, visibleRunTabs, WIDE_TABS } from "./model";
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

/** `tab` is the raw route segment: a v2 tab, a legacy v1 tab (unit, canvas) or anything else
 *  (falls back to VSM, the first tab). */
export function RunPage({ id, tab }: { id: string; tab?: string }) {
  const { detail, events, live, err, resume } = useRun(id);
  const seen = useRef(new Set<RunTab>());
  const tabs = detail ? visibleRunTabs(detail, events, seen.current) : [];
  const requested = resolveRunTab(tab).tab;
  const current: RunTab = tabs.find((t) => t.id === requested)?.id ?? "vsm";
  const summary = detail ? runSummary(detail, events) : null;
  const tabKey = tabs.map((t) => t.id).join(",");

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
              <Skeleton width={180} height={12} />
              <Skeleton width="70%" height={28} style={{ marginTop: 12 }} />
              <Skeleton width={420} height={16} style={{ marginTop: 12 }} />
            </Loading>
          )}
        </div>
      </div>
    );
  }

  const Tab = TAB_COMPONENTS[current];
  const props: RunTabProps = { id, detail, events, live, resume };
  return (
    <div className="rp">
      <RunHeader id={id} summary={summary} live={live} />
      <div className="rp-sticky">
        <div className="rp-livebar"><LiveBar {...props} /></div>
        <Tabs
          className="rp-tabs"
          label="Run sections"
          current={current}
          items={tabs.map((t) => ({ id: t.id, label: t.label, href: runHref(id, t.id), count: t.count }))}
        />
      </div>
      <div className={"rp-body" + (WIDE_TABS.has(current) ? " is-wide" : "")} key={current} role="region" aria-label={RUN_TAB_LABELS[current]}>
        <ErrorBoundary title={`The ${RUN_TAB_LABELS[current]} tab failed to render`}>
          <Tab {...props} />
        </ErrorBoundary>
      </div>
    </div>
  );
}

function RunHeader({ id, summary: s, live }: { id: string; summary: ReturnType<typeof runSummary>; live: boolean }) {
  const now = useNow(1000, live);
  const liveDuration = live && s.startedAt ? Math.max(0, (now - Date.parse(s.startedAt)) / 1000) : null;
  const rerun = s.task && s.task !== "goal" ? `#/new/${encodeURIComponent(s.task)}` : null;
  const facts = [
    s.mode,
    s.depth != null && s.depth > 0 ? `depth ${s.depth}` : null,
    s.units ? `${s.units} ${s.units === 1 ? "unit" : "units"}` : null,
  ].filter(Boolean).join(" · ");
  return (
    <header className="rp-header">
      <div className="rp-crumbs">
        <nav aria-label="Breadcrumb" className="ui-breadcrumb">
          <a href="#/runs">Runs</a>
          <span aria-hidden>/</span>
          <span className="rp-crumb-title">{s.title}</span>
          <span aria-hidden className="ui-faint">·</span>
          <Id value={id} />
        </nav>
        <div className="rp-actions">
          <Menu
            label="Run actions"
            trigger={(p) => <IconButton {...p} label="More actions" icon={<Icon icon={MoreHorizontal} />} />}
          >
            <MenuItem icon={<Icon icon={Copy} />} onSelect={() => copyText(id).then(() => toast({ title: "Copied run id", description: id, tone: "ok" }))}>
              Copy run id
            </MenuItem>
            <MenuItem icon={<Icon icon={ExternalLink} />} href={`/api/runs/${id}`} external>Open run JSON</MenuItem>
          </Menu>
          {rerun && <Button size="sm" href={rerun} icon={<Icon icon={RotateCcw} size={14} />}>Re-run</Button>}
        </div>
      </div>
      <h1 className="rp-goal" title={s.goal}>{s.goal || s.title}</h1>
      <div className="rp-facts">
        <StatusBadge status={live && s.status !== "needs_human" ? null : s.status} />
        {facts && <span className="rp-fact">{facts}</span>}
        {(s.spent != null || s.budget) && (
          <span className="rp-fact"><Meter value={s.spent} max={s.budget} /></span>
        )}
        <span className="rp-fact"><Duration seconds={liveDuration ?? s.duration} /></span>
        {s.startedAt && <span className="rp-fact"><RelTime value={s.startedAt} /></span>}
        {s.model && <span className="rp-fact ui-mono">{s.model}</span>}
      </div>
    </header>
  );
}
