// Run · Organisation (DESIGN.md §4.4, part C). Tree | Graph (?view=), a unit inspector on the
// right (a Sheet on narrow screens) with Charter, TASCOI, Rights, Budget, Audit, Tasks and
// Interfaces; the selected unit lives in ?unit= (?task= for a delegate task, ?pane= for the
// sub-tab). [ and ] step between units. Absorbs v1 Unfold (org tree, carves, registry) and
// Delegation (task lanes, S2) for the run page.
import { Suspense, useEffect, useMemo, useState } from "react";
import { lazyRetry } from "../../lib/lazyRetry";
import { Network } from "lucide-react";
import { useQuery } from "../../lib/router";
import { Badge, EmptyState, onUnitStep, SearchInput, Segmented, Sheet, Skeleton, TreeView, type TreeNode } from "../../ui";
import { InspectorBody, InspectorHeader, InspectorTabs, PANES, RegistryView, availablePanes, type Pane } from "../rc/Inspector";
import { choiceTag } from "../../lib/choice";
import { indexUnits, pauseState, shortUnit, unitBudget, unitMode, unitTasks, unitTitle, unitTrust } from "../rc/model";
import { Label, RcCard } from "../rc/parts";
import { InterfaceList } from "../rc/Tasks";
import type { RunTabProps } from "../types";
import "../rc/rc.css";

const OrgGraph = lazyRetry(() => import("../rc/OrgGraph").then((m) => ({ default: m.OrgGraph })));

function useNarrow(query = "(max-width: 1079px)") {
  const get = () => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(query).matches;
  const [narrow, setNarrow] = useState(get);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const m = window.matchMedia(query);
    const on = () => setNarrow(m.matches);
    m.addEventListener?.("change", on);
    return () => m.removeEventListener?.("change", on);
  }, [query]);
  return narrow;
}

export function OrganisationTab({ id, detail, events }: RunTabProps) {
  const [query, setQuery] = useQuery();
  const narrow = useNarrow();
  const idx = useMemo(() => indexUnits(detail.unit), [detail.unit]);
  const { paused } = useMemo(() => pauseState(events), [events]);
  const [filter, setFilter] = useState("");
  const view = query.get("view") === "graph" ? "graph" : "tree";
  const root = idx.root;
  const requested = query.get("unit");
  const selected = (requested && idx.byId.get(requested)) || (!narrow ? root : null) || null;
  const task = query.get("task");
  const paneRaw = query.get("pane") as Pane | null;
  const panes = selected ? availablePanes(selected) : [];
  const pane: Pane = paneRaw && PANES.includes(paneRaw) && panes.includes(paneRaw) ? paneRaw : task && panes.includes("tasks") ? "tasks" : "charter";

  useEffect(() => onUnitStep((delta) => {
    if (!idx.list.length) return;
    const i = selected ? idx.list.indexOf(selected) : -1;
    const next = idx.list[Math.min(idx.list.length - 1, Math.max(0, i + delta))];
    if (next) setQuery({ unit: next.unit_id, task: null });
  }), [idx, selected, setQuery]);

  if (!root) {
    return <EmptyState icon={Network} title="Plain run: no organisation." description="This run was a single agent call without a unit." />;
  }

  // Keep the chosen sub-tab across units (it falls back to Charter where it doesn't apply).
  const select = (unit: string, t?: string | null) => setQuery({ unit, task: t ?? null, ...(t ? { pane: "tasks" } : {}) });
  const f = filter.trim().toLowerCase();
  const matches = (uid: string) => !f || uid.toLowerCase().includes(f) || unitTitle(idx, uid).toLowerCase().includes(f) || shortUnit(uid, root.unit_id).includes(f);

  const build = (uid: string): TreeNode | null => {
    const u = idx.byId.get(uid)!;
    const kids = (u.children ?? []).map((c) => build(c.unit_id)).filter(Boolean) as TreeNode[];
    const tasks = unitMode(u) === "delegate" ? unitTasks(u) : [];
    if (!matches(uid) && !kids.length) return null;
    const b = unitBudget(idx, u);
    const trust = unitTrust(idx, uid);
    return {
      id: uid,
      label: <span className="rc-node"><span className="rc-node-id ui-mono">{shortUnit(uid, root.unit_id)}</span><span className="rc-node-title">{unitTitle(idx, uid)}</span></span>,
      status: u.status === "running" ? null : u.status,
      mode: choiceTag(unitMode(u)),
      meta: (
        <span className="rc-node-meta">
          {paused.has(uid) && <Badge tone="warn" dot>Paused at checkpoint</Badge>}
          {trust === "low" && <Badge tone="err">low trust</Badge>}
        </span>
      ),
      meter: { value: b.spent, max: b.carved },
      children: [
        ...kids,
        ...tasks.map((t): TreeNode => ({
          id: `${uid}#${t.id}`,
          label: <span className="rc-node rc-node-task"><span className="rc-node-id ui-mono">{t.id}</span><span className="rc-node-title">{t.title}</span></span>,
          status: t.status === "running" ? null : t.status,
          meta: t.worker ? <span className="rc-muted rc-small ui-mono">{t.worker}</span> : undefined,
        })),
      ],
    };
  };
  const tree = [build(root.unit_id)].filter(Boolean) as TreeNode[];
  const treeSelected = selected ? (task && selected.unit_id ? `${selected.unit_id}#${task}` : selected.unit_id) : null;

  const depth = Math.max(0, ...idx.depth.values());
  const inspector = selected && (
    <>
      <InspectorHeader idx={idx} unit={selected} events={events} />
      <InspectorTabs id={id} unit={selected} pane={pane} query={query} />
      <div className="rc-insp-body" role="tabpanel" aria-label={pane}>
        <InspectorBody idx={idx} unit={selected} pane={pane} events={events} task={task}
          onTask={(t) => setQuery({ unit: selected.unit_id, task: t, pane: "tasks" })} />
      </div>
    </>
  );

  return (
    <div className="rc-org">
      <div className="rc-toolbar">
        <Segmented label="Organisation view" value={view} onChange={(v) => setQuery({ view: v === "tree" ? null : v })}
          options={[{ value: "tree", label: "Tree" }, { value: "graph", label: "Graph" }]} />
        <SearchInput size="sm" placeholder="Search units" aria-label="Search units" value={filter} onChange={(e) => setFilter(e.target.value)} wrapperClassName="rc-search" />
        <span className="rc-spacer" />
        <span className="rc-muted rc-small ui-mono" data-testid="org-facts">
          {idx.version ? `v${idx.version} · ` : ""}{idx.list.length} {idx.list.length === 1 ? "unit" : "units"}{depth ? ` · depth ${depth}` : ""}
        </span>
      </div>

      <div className={"rc-org-grid" + (narrow ? " is-narrow" : "")}>
        <div className="rc-org-left">
          {view === "graph" ? (
            <Suspense fallback={<Skeleton height={480} />}>
              <OrgGraph idx={idx} selected={selected?.unit_id ?? null} task={task} paused={paused} onSelect={select} />
            </Suspense>
          ) : (
            <div className="rc-tree-card">
              {tree.length ? (
                <TreeView nodes={tree} selected={treeSelected} label="Organisation" className="rc-tree"
                  onSelect={(nid) => { const [u, t] = nid.split("#"); select(u, t ?? null); }} />
              ) : <EmptyState compact title="No units match." />}
              <div className="rc-tree-hint rc-small rc-muted">Select a unit to inspect it · <kbd className="rc-kbd">[</kbd> <kbd className="rc-kbd">]</kbd> step between units</div>
            </div>
          )}
          <InterfacesSection idx={idx} events={events} />
        </div>

        {!narrow && selected && <aside className="rc-insp" aria-label={`Inspector: ${shortUnit(selected.unit_id, root.unit_id)}`}>{inspector}</aside>}
      </div>

      {narrow && (
        <Sheet open={!!selected} onClose={() => setQuery({ unit: null, task: null, pane: null })} width={560}
          title={selected ? `${shortUnit(selected.unit_id, root.unit_id)} · ${unitTitle(idx, selected.unit_id)}` : "Unit"} hideTitle>
          {inspector}
        </Sheet>
      )}
    </div>
  );
}

/** The interface registry of the root (unfold) or its S2 interfaces (delegate). */
function InterfacesSection({ idx, events }: { idx: ReturnType<typeof indexUnits>; events: RunTabProps["events"] }) {
  const root = idx.root!;
  const reg = root.org?.registry;
  if (reg) {
    return (
      <RcCard title="Interfaces" right={<span className="rc-muted rc-small ui-mono">registry v{reg.version} · {reg.interfaces.length} agreed</span>}>
        <RegistryView registry={reg} events={events} root={root.unit_id} />
      </RcCard>
    );
  }
  if (root.s2) {
    return (
      <RcCard title="Interfaces" right={<span className="rc-muted rc-small ui-mono">S2 v{root.s2.interfaces_version}</span>}>
        <Label>Agreed between tasks before they ran</Label>
        <InterfaceList items={root.s2.interfaces} />
      </RcCard>
    );
  }
  return null;
}
