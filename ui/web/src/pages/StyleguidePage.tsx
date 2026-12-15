// Style guide (#/styleguide): every token and component in its states. Not in the nav; reachable
// from ⌘K. Parts B/C/D: add new shared components here when you add them to src/ui.
import { useRef, useState, type ReactNode } from "react";
import { Bell, Copy, Download, ExternalLink, Inbox, Play, Plus, Search, Settings, Trash2 } from "lucide-react";
import { useQuery } from "../lib/router";
import {
  ALL_STATUSES, Badge, Button, Callout, Card, Checkbox, CodeBlock, Dialog, DiffView, Dot, Duration, EmptyState, Icon,
  IconButton, Id, Input, Kbd, KeyValue, Menu, MenuItem, MenuLabel, MenuSeparator, Meter, Money, Page, PageHeader, RelTime,
  SearchInput, Section, Segmented, Select, Sheet, Skeleton, SkeletonText, Stat, StatusBadge, Table, Tabs, Textarea,
  STag, toast, Tokens, Tooltip, TreeView, VsmGlyph, type Column, type TreeNode,
} from "../ui";
import { STAG_NAME, STAGS, stagVar } from "../lib/stag";
import "./styleguide.css";

const COLORS: [token: string, light: string, dark: string, use: string][] = [
  ["--bg", "#ffffff", "#000000", "page"],
  ["--bg-subtle", "#fafafa", "#0a0a0a", "sunken areas, code"],
  ["--surface", "#ffffff", "#131313", "raised: popovers, dialogs, composer"],
  ["--surface-hover", "#f5f5f5", "#1a1a1a", "row / item hover"],
  ["--chip", "#f0f0f0", "#262626", "chips and tags"],
  ["--border", "#e5e5e5", "#2e2e2e", "hairlines (1px)"],
  ["--border-strong", "#d4d4d4", "#3a3a3a", "inputs, outlined buttons"],
  ["--fg", "#0a0a0a", "#f5f5f5", "headings, primary text"],
  ["--fg-body", "#262626", "#d4d4d4", "body text"],
  ["--fg-muted", "#5c5c5c", "#a3a3a3", "secondary text"],
  ["--fg-faint", "#737373", "#8f8f8f", "hints, placeholders"],
  ["--accent", "#346bf1", "#346bf1", "THE one action · selected nav · focus"],
  ["--accent-fg", "#2856d1", "#7da2ff", "links, soft accent"],
  ["--ok", "#15803d", "#3ecf8e", "state: working, done"],
  ["--warn", "#b45309", "#f5b82e", "state: needs you"],
  ["--err", "#dc2626", "#ff6166", "state: failed, alarm"],
];

const TYPE: [size: number, use: string, weight: number, tracking?: string, mono?: boolean][] = [
  [32, "KPI number (mono)", 500, "-0.03em", true], [24, "Page title, run goal", 600, "-0.02em"], [20, "Card title", 600, "-0.02em"],
  [16, "Section title", 600, "-0.01em"], [14, "Body (default)", 400], [13, "Table rows, controls", 400], [12, "Caption, tag, meta", 500],
];

/** Replays a one-shot motion (rise, tick, load) by remounting its child. */
function Replay({ children, label }: { children: (key: number) => ReactNode; label: string }) {
  const [k, setK] = useState(0);
  return (
    <span className="sg-replay">
      {children(k)}
      <Button size="sm" variant="ghost" onClick={() => setK((x) => x + 1)} aria-label={`Replay: ${label}`}>Replay</Button>
    </span>
  );
}

const MOTIONS: [state: string, motion: string, timing: string, demo: (k: number) => ReactNode][] = [
  ["Working", "the status dot pings", "2 s loop, 8 steps", () => <span className="sg-mo-row"><Dot tone="live" label="working" /> Running · part 1 of 2</span>],
  ["Needs you", "dot turns amber and pulses", "2 s loop, 6 steps", () => <span className="sg-mo-row"><Dot tone="warn" attention label="needs you" /> Waiting for your answer</span>],
  ["Running step", "light sweeps across the text", "2.2 s loop, 30 steps", () => <span className="mo-sweep">root is writing the ledger package</span>],
  ["New row", "rises 4px and fades in", "0.18 s", (k) => <span key={k} className="mo-rise sg-mo-row"><Dot tone="ok" label="done" /> Charter written · 6 done checks</span>],
  ["Step done", "the tick draws itself", "0.2 s", (k) => <span className="sg-mo-row"><svg key={k} className="mo-tick sg-tick" width="16" height="16" viewBox="0 0 16 16" aria-hidden><path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg> Hidden tests 24/24</span>],
  ["Page loading", "a bar creeps to 90%", "5.3 s", (k) => <span className="sg-load-track"><span key={k} className="mo-load mo-load-inline" /></span>],
];

interface Row { id: string; status: string | null; goal: string; shape: string; cost: number; dur: number; tokens: number; started: string }
const now = Date.now();
const ROWS: Row[] = [
  { id: "830da318c2f04e1d", status: "failed", goal: "demo-11 · three packages", shape: "divides · 4u · d2", cost: 0.3214, dur: 372, tokens: 182_400, started: new Date(now - 2 * 86400e3).toISOString() },
  { id: "2de459f0a1b24c3e", status: "done", goal: "a todo CLI", shape: "hands out · 3t", cost: 0.1203, dur: 182, tokens: 64_120, started: new Date(now - 3 * 86400e3).toISOString() },
  { id: "534ae1ab9d8e4f70", status: "done", goal: "demo-01 · split_equally", shape: "itself", cost: 0.0611, dur: 100, tokens: 21_870, started: new Date(now - 3.2 * 86400e3).toISOString() },
  { id: "9de70a9b11223344", status: null, goal: "restructure scenario", shape: "divides · 3u · d1", cost: 0.075, dur: 41.3, tokens: 9_400, started: new Date(now - 4 * 60e3).toISOString() },
  { id: "7bd3005462ad4a61", status: "needs_human", goal: "demo-03 · shirt numbers", shape: "itself", cost: 0.0122, dur: 12.4, tokens: 3_210, started: new Date(now - 12 * 60e3).toISOString() },
];
const COLS: Column<Row>[] = [
  { key: "status", header: "Status", cell: (r) => <StatusBadge status={r.status} />, sortValue: (r) => r.status ?? "running", width: 180 },
  { key: "run", header: "Run", cell: (r) => <span className="ui-inline">{r.goal} <Id value={r.id} /></span>, sortValue: (r) => r.goal },
  { key: "shape", header: "Shape", cell: (r) => r.shape, mono: true, hideOnMobile: true },
  { key: "tokens", header: "Tokens", cell: (r) => <Tokens value={r.tokens} />, numeric: true, sortValue: (r) => r.tokens, hideOnMobile: true },
  { key: "cost", header: "Cost", cell: (r) => <Money value={r.cost} />, numeric: true, sortValue: (r) => r.cost },
  { key: "dur", header: "Time", cell: (r) => <Duration seconds={r.dur} />, numeric: true, sortValue: (r) => r.dur, hideOnMobile: true },
  { key: "started", header: "Started", cell: (r) => <RelTime value={r.started} />, numeric: true, sortValue: (r) => r.started },
];

const TREE: TreeNode[] = [{
  id: "root", label: "root", status: "failed", mode: "divides", meter: { value: 0.1, max: 0.2 }, children: [
    { id: "ledger", label: "ledger", status: "done", mode: "itself", meter: { value: 0.05, max: 0.2 } },
    { id: "importers", label: "importers", status: "done", mode: "hands out", meter: { value: 0.19, max: 0.2 }, children: [
      { id: "t1", label: "T1 csv", status: "done" }, { id: "t2", label: "T2 ofx", status: "done" },
    ] },
    { id: "reports", label: "reports", status: null, mode: "itself", meter: { value: 0.24, max: 0.2 }, meta: <Badge tone="warn">paused at checkpoint</Badge> },
  ],
}];

const CODE = `from decimal import Decimal

def split_equally(total: Decimal, people: int) -> list[Decimal]:
    """Split a bill so the parts add up exactly."""
    base = (total / people).quantize(Decimal("0.01"))
    parts = [base] * people
    parts[-1] += total - sum(parts)
    return parts`;

const DIFF = `@@ -1,6 +1,7 @@
 def split_equally(total, people):
-    base = total / people
-    return [base] * people
+    base = (total / people).quantize(Decimal("0.01"))
+    parts = [base] * people
+    parts[-1] += total - sum(parts)
+    return parts
 `;

function Demo({ title, children, note }: { title: string; children: ReactNode; note?: ReactNode }) {
  return (
    <div className="sg-demo">
      <div className="sg-demo-title">{title}{note && <span className="ui-faint"> · {note}</span>}</div>
      <div className="sg-demo-body">{children}</div>
    </div>
  );
}

function Swatches({ theme }: { theme: "light" | "dark" }) {
  return (
    <div className={`sg-swatches theme-${theme}`}>
      <div className="sg-swatches-title">{theme === "light" ? "Light" : "Dark"}</div>
      <div className="sg-swatch-grid">
        {COLORS.map(([token, light, dark, use]) => (
          <div key={token} className="sg-swatch">
            <span className="sg-chip" style={{ background: `var(${token})` }} />
            <span className="sg-swatch-meta">
              <span className="ui-mono sg-swatch-token">{token}</span>
              <span className="ui-mono ui-faint">{theme === "light" ? light : dark}</span>
              <span className="ui-faint sg-swatch-use">{use}</span>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function StyleguidePage() {
  const [query] = useQuery();
  const tab = query.get("tab") ?? "overview";
  const [view, setView] = useState<"list" | "canvas">("list");
  const [size, setSize] = useState<"tree" | "graph">("tree");
  const [dialog, setDialog] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [selected, setSelected] = useState<string | null>("importers");
  const [loading, setLoading] = useState(false);
  const cancelRef = useRef<HTMLButtonElement>(null);

  return (
    <Page className="sg">
      <PageHeader title="Style guide" description="UI v3: the Sutra identity. Black, grey, white and one blue. Show one thing first; the rest is one click away. The theme toggle flips the whole page." />

      <Section id="colour" title="Colour" description="Blue is only for the one primary action on a screen and the selected nav item, never decoration. Green, amber and red carry state. Everything else is neutral.">
        <div className="sg-themes">
          <Swatches theme="dark" />
          <Swatches theme="light" />
        </div>
      </Section>

      <Section id="type" title="Type" description="Inter for all UI text, tight headings. Geist Mono only for money, times, durations, token counts, ids and code.">
        <Card padding={false}>
          {TYPE.map(([px, use, weight, tracking, mono]) => (
            <div key={px} className="sg-type-row">
              <span className="ui-mono ui-faint sg-type-size">{px}</span>
              <span className={mono ? "ui-mono" : undefined} style={{ fontSize: px, fontWeight: weight, letterSpacing: tracking, lineHeight: 1.3 }}>
                {mono ? "$4.82" : px >= 20 ? "Build three independent packages" : "The run finished. One point is still open."}
              </span>
              <span className="ui-faint sg-type-use">{use}</span>
            </div>
          ))}
          <div className="sg-type-row">
            <span className="ui-mono ui-faint sg-type-size">mono</span>
            <span className="ui-mono">830da318 · $0.315 · 6m 12s · 12.4k tokens · 09:29 · kernel/runner.py</span>
            <span className="ui-faint sg-type-use">money, times, ids, code</span>
          </div>
        </Card>
      </Section>

      <Section id="state" title="State dots and tags" description="State is a bare dot. A VSM system is a labelled text chip. The two never look alike.">
        <div className="sg-grid">
          <Demo title="State dots" note="bare, 8px">
            <span className="sg-mo-row"><Dot tone="live" label="working" /> Working</span>
            <span className="sg-mo-row"><Dot tone="warn" attention label="needs you" /> Needs you</span>
            <span className="sg-mo-row"><Dot tone="ok" label="done" /> Done</span>
            <span className="sg-mo-row"><Dot tone="err" label="failed" /> Failed</span>
            <span className="sg-mo-row"><Dot label="waiting" /> Waiting</span>
          </Demo>
          <Demo title="Status pills" note="outlined, neutral text">
            <StatusBadge status={null} /><StatusBadge status="needs_human" /><StatusBadge status="done" /><StatusBadge status="failed" />
          </Demo>
          <Demo title="Tags" note="#262626 chips, 8px corners">
            <Badge>hands out</Badge><Badge>divides</Badge><Badge>3 tasks</Badge><Badge tone="warn">over budget</Badge><Badge tone="err">refused</Badge>
          </Demo>
          <Demo title="S-tags" note="VSM view and tags only; hover for the meaning">
            {[...STAGS, "none" as const].map((t) => <STag key={t} tag={t} />)}
          </Demo>
        </div>
      </Section>

      <Section id="motion" title="Motion" description="Each state gets one motion, and nothing else moves. Stepped timings, so they tick like a terminal cursor. Reduced motion: static dots, no sweep.">
        <Card padding={false}>
          <div className="sg-mo-head"><span>State</span><span>Motion</span><span>Timing</span><span>Live</span></div>
          {MOTIONS.map(([state, motion, timing, demo]) => (
            <div key={state} className="sg-mo">
              <span className="sg-mo-state">{state}</span>
              <span className="ui-muted">{motion}</span>
              <span className="ui-mono ui-faint">{timing}</span>
              <span className="sg-mo-demo">{state === "New row" || state === "Step done" || state === "Page loading" ? <Replay label={state}>{demo}</Replay> : demo(0)}</span>
            </div>
          ))}
        </Card>
      </Section>

      <Section id="buttons" title="Buttons" description="Primary is the one blue action on a screen. Secondary is outlined, ghost is text. 8px corners; sm 28px, md 32px.">
        <div className="sg-grid">
          <Demo title="Variants · md">
            <Button variant="primary" icon={<Icon icon={Plus} size={14} />}>New run</Button>
            <Button>Keep going</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="danger" icon={<Icon icon={Trash2} size={14} />}>Cancel run</Button>
          </Demo>
          <Demo title="Variants · sm">
            <Button size="sm" variant="primary">Primary</Button>
            <Button size="sm">Secondary</Button>
            <Button size="sm" variant="ghost">Ghost</Button>
            <Button size="sm" variant="danger">Danger</Button>
          </Demo>
          <Demo title="States">
            <Button variant="primary" loading>Starting…</Button>
            <Button disabled>Disabled</Button>
            <Button variant="primary" disabled>Disabled</Button>
            <Button kbd={["Mod", "K"]} icon={<Icon icon={Search} size={14} />}>Search</Button>
            <Button href="#/styleguide" iconRight={<Icon icon={ExternalLink} size={14} />}>Link</Button>
          </Demo>
          <Demo title="Icon buttons" note="tooltip = aria-label">
            <IconButton label="Settings" icon={<Icon icon={Settings} />} tooltipSide="top" />
            <IconButton label="Copy" icon={<Icon icon={Copy} />} variant="secondary" tooltipSide="top" />
            <IconButton label="Needs attention" icon={<Icon icon={Bell} />} badge={2} tooltipSide="top" />
            <IconButton label="Download" icon={<Icon icon={Download} />} size="sm" tooltipSide="top" />
            <Menu label="Example menu" trigger={(p) => <Button size="sm" {...p}>Menu</Button>}>
              <MenuLabel>Run actions</MenuLabel>
              <MenuItem icon={<Icon icon={Copy} />} kbd="C" onSelect={() => toast("Copied")}>Copy id</MenuItem>
              <MenuItem icon={<Icon icon={Play} />} onSelect={() => toast("Re-run")}>Re-run</MenuItem>
              <MenuSeparator />
              <MenuItem tone="danger" icon={<Icon icon={Trash2} />} onSelect={() => toast({ title: "Cancelled", tone: "warn" })}>Cancel run</MenuItem>
            </Menu>
          </Demo>
        </div>
      </Section>

      <Section id="badges" title="Every status" description="Every status maps to one tone (statusTone) and a plain label (statusLabel).">
        <Demo title="StatusBadge · every status">
          <div className="sg-wrap">
            {ALL_STATUSES.map((s) => (
              <span key={s} className="sg-status"><StatusBadge status={s === "running" ? null : s} /><span className="ui-mono ui-faint">{s}</span></span>
            ))}
            <span className="sg-status"><StatusBadge status="pending" /><span className="ui-mono ui-faint">other → neutral</span></span>
          </div>
        </Demo>
      </Section>

      <Section id="systems" title="VSM systems"
        description="Beer's legend, desaturated to sit on black. Only inside the VSM view and as S-tags; outside it, neutral, one blue and the state colours win.">
        <div className="sg-grid">
          <Demo title="S-tag · meaning">
            {[...STAGS, "none" as const].map((t) => (
              <span key={t} className="sg-status"><STag tag={t} /><span className="ui-faint">{t === "none" ? "kernel" : STAG_NAME[t]}</span></span>
            ))}
          </Demo>
          <Demo title="--sys-* (VSM view only)">
            {STAGS.map((t) => <span key={t} className="sg-chip" title={`${stagVar(t).fg} on ${stagVar(t).bg}`} style={{ background: stagVar(t).fg }} />)}
          </Demo>
          <Demo title="VsmGlyph" note="lit = active in the run; grey = not">
            <VsmGlyph active={["S1"]} exact={false} size={28} />
            <VsmGlyph active={["S5", "S3", "S3*", "S1"]} size={28} />
            <VsmGlyph active={["S5", "S4", "S3", "S3*", "S2", "S1", "alarm"]} size={28} />
          </Demo>
        </div>
      </Section>

      <Section id="cards" title="Card and Stat" description="Hairline 1px border, 12px corners, no fill, no shadow. Hover strengthens only the border.">
        <div className="ui-stat-grid">
          <Stat label="Spend (30d)" value="$4.82" sub="41 runs" />
          <Stat label="Runs" value="41" delta={{ value: "+6", tone: "ok" }} sub="this week" href="#/styleguide" />
          <Stat label="Hidden-test pass" value="87%" sub="26/30" />
          <Stat label="Median cost" value="$0.11" />
        </div>
        <div className="sg-cards">
          <Card href="#/styleguide" title={<span className="sg-card-head">demo-11 <StatusBadge status="failed" /></span>}>
            <p className="ui-muted">Build three independent Python packages…</p>
            <p className="ui-mono ui-faint">unfold · 4 units · 24/24 tests · $0.32</p>
          </Card>
          <Card title="Static card">
            <KeyValue items={[["Goal", "a todo CLI"], { label: "Run", value: "2de459f0", mono: true }, ["Budget", <Meter value={0.4} max={1} />], ["Started", <RelTime value={ROWS[1].started} />]]} />
          </Card>
        </div>
      </Section>

      <Section id="table" title="Table" description="Sticky header, sortable columns, mono numeric cells, rows as links, skeleton rows while loading."
        actions={<Checkbox label="Loading state" checked={loading} onChange={(e) => setLoading(e.target.checked)} />}>
        <Table columns={COLS} rows={ROWS} loading={loading} rowKey={(r) => r.id} rowHref={() => "#/styleguide?tab=table"} defaultSort={{ key: "started", dir: "desc" }} caption="Sample runs" />
        <Table columns={COLS} rows={null} rowKey={(r) => r.id} skeletonRows={3} caption="Loading runs" />
        <Table columns={COLS} rows={[]} rowKey={(r) => r.id} caption="No runs" empty={<EmptyState icon={Inbox} title="No runs match." action={<Button size="sm">Clear filters</Button>} />} />
      </Section>

      <Section id="nav" title="Tabs and Segmented" description="Tabs are routed (href, not state). This demo writes ?tab= into the hash query.">
        <Tabs label="Example tabs" current={tab} items={[
          { id: "overview", label: "Overview", href: "#/styleguide?tab=overview" },
          { id: "organisation", label: "Organisation", href: "#/styleguide?tab=organisation" },
          { id: "timeline", label: "Timeline", href: "#/styleguide?tab=timeline" },
          { id: "decisions", label: "Decisions", href: "#/styleguide?tab=decisions", count: 7 },
          { id: "regulation", label: "Regulation", href: "#/styleguide?tab=regulation", count: 2 },
          { id: "raw", label: "Raw", href: "#/styleguide?tab=raw", disabled: true },
        ]} trailing={<Segmented label="View" value={view} onChange={setView} options={[{ value: "list", label: "List" }, { value: "canvas", label: "Canvas" }]} />} />
        <div className="sg-grid">
          <Demo title="Segmented · sm"><Segmented label="View" value={view} onChange={setView} options={[{ value: "list", label: "List" }, { value: "canvas", label: "Canvas" }]} /></Demo>
          <Demo title="Segmented · md"><Segmented size="md" label="Shape" value={size} onChange={setSize} options={[{ value: "tree", label: "Tree" }, { value: "graph", label: "Graph" }]} /></Demo>
        </div>
      </Section>

      <Section id="inputs" title="Inputs" description="32px, hairline border, 8px corners, a blue focus ring. Labels are real <label>s.">
        <div className="sg-form">
          <Input label="Model" placeholder="Engine default" hint="Optional. Leave empty for the engine default." />
          <Select label="Engine" defaultValue="claude">
            <option value="claude">Claude Code</option><option value="codex">Codex</option>
          </Select>
          <Input label="Budget" defaultValue="abc" error="Enter a number in dollars." />
          <Input label="Disabled" disabled defaultValue="claude" />
          <div className="sg-span">
            <SearchInput aria-label="Search runs" placeholder="Search goal, task, id…" shortcut={["Mod", "K"]} />
          </div>
          <div className="sg-span"><Textarea label="Goal" rows={3} placeholder="Describe the result you want, any constraints and how to check it." /></div>
          <Checkbox label="Plant a gap (demo)" defaultChecked />
          <Input size="sm" aria-label="Small input" placeholder="Small (28px)" />
        </div>
      </Section>

      <Section id="atoms" title="Formatting atoms, Tooltip, Kbd" description="Mono, tabular numbers; exact values in tooltips. Click an Id to copy it.">
        <div className="sg-grid">
          <Demo title="Money / Duration / Tokens">
            <Money value={0.31512} /><Money value={4.8} /><Money value={null} /><Duration seconds={372} /><Duration seconds={41.3} /><Tokens value={182400} /><Tokens value={950} />
          </Demo>
          <Demo title="Id (copies with a toast)"><Id value="830da318-c2f0-4e1d-9a77-55e1c1f0aa12" /><Id value="2de459f0a1b24c3e" /></Demo>
          <Demo title="RelTime (updates every 30s)"><RelTime value={new Date(now - 20e3).toISOString()} /><RelTime value={ROWS[3].started} /><RelTime value={ROWS[0].started} /></Demo>
          <Demo title="Tooltip"><Tooltip content="Exact: $0.315120" mono><Button size="sm">Hover or focus me</Button></Tooltip></Demo>
          <Demo title="Kbd"><Kbd keys={["Mod", "K"]} /><Kbd>N</Kbd><Kbd keys={["G", "R"]} /><Kbd>?</Kbd><Kbd>Esc</Kbd></Demo>
        </div>
      </Section>

      <Section id="meter" title="Meter" description="Spent against budget. Warn above 90%, err above 100%.">
        <div className="sg-meters">
          <Demo title="40%"><Meter value={0.4} max={1} /></Demo>
          <Demo title="95%"><Meter value={0.95} max={1} /></Demo>
          <Demo title="120%"><Meter value={1.2} max={1} /></Demo>
          <Demo title="No budget"><Meter value={0.31} max={null} /></Demo>
          <Demo title="Full width"><Meter value={0.31} max={1} width="100%" /></Demo>
        </div>
      </Section>

      <Section id="feedback" title="Callout, EmptyState, Skeleton, Toast">
        <div className="sg-stack">
          <Callout tone="info" title="The unit asks 2 questions">Answer them to resume the same run.</Callout>
          <Callout tone="ok" title="Hidden tests 24/24 passed" />
          <Callout tone="warn" title="Over budget" action={<Button size="sm">Add budget</Button>}>Spent $1.20 of $1.00. The kernel stopped new calls.</Callout>
          <Callout tone="err" title="Couldn’t load runs" action={<Button size="sm">Retry</Button>}>502 Bad Gateway</Callout>
        </div>
        <div className="sg-grid">
          <Demo title="EmptyState"><div className="sg-full"><EmptyState icon={Inbox} title="No runs yet" action={<Button size="sm" variant="primary" icon={<Icon icon={Plus} size={14} />}>New run</Button>} /></div></Demo>
          <Demo title="EmptyState · compact"><div className="sg-full"><EmptyState compact icon={Inbox} title="No alarms in this run." /></div></Demo>
          <Demo title="Skeleton"><div className="sg-full sg-skel"><Skeleton width={120} height={10} /><Skeleton height={28} width="70%" /><SkeletonText lines={3} /></div></Demo>
          <Demo title="Toast">
            <Button size="sm" onClick={() => toast("Copied to clipboard")}>Neutral</Button>
            <Button size="sm" onClick={() => toast({ title: "Run started", description: "830da318", tone: "ok" })}>Ok</Button>
            <Button size="sm" onClick={() => toast({ title: "Over budget", description: "Spent $1.20 of $1.00", tone: "warn" })}>Warn</Button>
            <Button size="sm" onClick={() => toast({ title: "Cancel failed", description: "409: run isn’t running here", tone: "err" })}>Err</Button>
          </Demo>
        </div>
      </Section>

      <Section id="overlays" title="Dialog and Sheet" description="Focus is trapped, Esc closes, focus returns to the trigger.">
        <div className="sg-row">
          <Button onClick={() => setDialog(true)}>Open dialog</Button>
          <Button onClick={() => setSheet(true)}>Open sheet</Button>
        </div>
        <Dialog open={dialog} onClose={() => setDialog(false)} title="Cancel this run?" size="sm" initialFocus={cancelRef}
          description="The kernel stops every unit at its next safe point. Spent money isn’t refunded."
          footer={<><Button ref={cancelRef} onClick={() => setDialog(false)}>Keep running</Button><Button variant="danger" onClick={() => { setDialog(false); toast({ title: "Run cancelled", tone: "warn" }); }}>Cancel run</Button></>}>
          <Textarea label="Reason (optional)" rows={2} />
        </Dialog>
        <Sheet open={sheet} onClose={() => setSheet(false)} title="Unit · importers">
          <div className="sg-stack">
            <StatusBadge status="done" />
            <KeyValue items={[["Choice", "hands out"], ["Trust", "normal"], ["Carved", <Money value={0.2} />], ["Spent", <Meter value={0.08} max={0.2} />]]} />
            <Callout tone="info">Inspector content (part C) goes here.</Callout>
          </div>
        </Sheet>
      </Section>

      <Section id="code" title="CodeBlock and DiffView">
        <div className="sg-cols">
          <CodeBlock code={CODE} title="split.py" />
          <DiffView diff={DIFF} title="split.py" />
        </div>
        <DiffView before={"base = total / people"} after={"base = (total / people).quantize(Decimal(\"0.01\"))"} title="Edit (before / after)" />
      </Section>

      <Section id="tree" title="TreeView" description="Expand/collapse, status dot, the unit's choice and a mini meter per node. Arrow keys work.">
        <div className="sg-cols">
          <Card padding={false}><TreeView nodes={TREE} selected={selected} onSelect={setSelected} label="Organisation" /></Card>
          <Card title={`Inspector: ${selected ?? "–"}`}><p className="ui-muted">Selecting a node opens the inspector. `[` / `]` step between units on the run page.</p></Card>
        </div>
      </Section>
    </Page>
  );
}
