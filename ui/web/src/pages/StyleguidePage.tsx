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
  ["--bg-subtle", "#fafafa", "#0a0a0a", "sunken, table header, code"],
  ["--surface", "#ffffff", "#0a0a0a", "cards, popovers"],
  ["--surface-hover", "#f5f5f5", "#111111", "row / item hover"],
  ["--border", "#ebebeb", "#1f1f1f", "hairlines"],
  ["--border-strong", "#d4d4d4", "#333333", "card hover, inputs"],
  ["--fg", "#0a0a0a", "#ededed", "primary text"],
  ["--fg-muted", "#666666", "#a1a1a1", "secondary text"],
  ["--fg-faint", "#8f8f8f", "#6b6b6b", "hints, placeholders"],
  ["--accent", "#0070f3", "#3291ff", "focus, links, selected tab, live"],
  ["--ok", "#0a7c42", "#3ecf8e", "passed, done"],
  ["--ok-bg", "#e8f7ee", "#0b2a1a", "ok tint"],
  ["--warn", "#a35200", "#f5a623", "needs human, over budget"],
  ["--warn-bg", "#fff4e5", "#2b1d05", "warn tint"],
  ["--err", "#d93036", "#ff6166", "failed, refused"],
  ["--err-bg", "#fdecec", "#2d0e0f", "err tint"],
  ["--add", "#0a7c42", "#3ecf8e", "diff added"],
  ["--del", "#d93036", "#ff6166", "diff removed"],
];

const TYPE: [size: number, use: string, mono?: boolean][] = [
  [32, "KPI number", true], [24, "Run goal"], [20, "Page title"], [16, "Section title"], [14, "Emphasised body, inputs"],
  [13, "Body (default)"], [12, "Caption, badge, table meta"],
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
      <PageHeader title="Style guide" description="Tokens and components of the v2 workbench (src/ui). Use the theme toggle in the top bar to flip the whole page." />

      <Section id="colour" title="Colour" description="Tokens in both themes. Colour carries meaning only: status, diffs, and one accent.">
        <div className="sg-themes">
          <Swatches theme="light" />
          <Swatches theme="dark" />
        </div>
      </Section>

      <Section id="type" title="Type" description="Geist Sans and Geist Mono. Weights 400 / 500, 600 for titles. Tabular numerals wherever numbers line up.">
        <Card padding={false}>
          {TYPE.map(([px, use, mono]) => (
            <div key={px} className="sg-type-row">
              <span className="ui-mono ui-faint sg-type-size">{px}</span>
              <span className={mono ? "ui-mono" : undefined} style={{ fontSize: px, fontWeight: px >= 16 && !mono ? 600 : px === 32 ? 500 : 400, letterSpacing: px >= 20 ? "-0.01em" : undefined, lineHeight: 1.3 }}>
                {mono ? "$4.82" : "Build three independent packages"}
              </span>
              <span className="ui-faint sg-type-use">{use}</span>
            </div>
          ))}
          <div className="sg-type-row">
            <span className="ui-mono ui-faint sg-type-size">mono</span>
            <span className="ui-mono">830da318 · $0.315 · 6m 12s · 12.4k tokens · kernel/runner.py</span>
            <span className="ui-faint sg-type-use">ids, costs, durations, paths</span>
          </div>
        </Card>
      </Section>

      <Section id="buttons" title="Buttons" description="primary (solid fg, inverts per theme) · secondary · ghost · danger; sm 28px / md 32px.">
        <div className="sg-grid">
          <Demo title="Variants · md">
            <Button variant="primary" icon={<Icon icon={Plus} size={14} />}>New run</Button>
            <Button>Secondary</Button>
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

      <Section id="badges" title="Badges and status" description="Every status maps to one tone (statusTone) and a plain label (statusLabel).">
        <div className="sg-grid">
          <Demo title="Badge tones">
            <Badge>neutral</Badge><Badge tone="ok">ok</Badge><Badge tone="warn">warn</Badge><Badge tone="err">err</Badge><Badge tone="live" dot>live</Badge>
          </Demo>
          <Demo title="Dots">
            <Dot tone="ok" label="ok" /><Dot tone="warn" label="warn" /><Dot tone="err" label="err" /><Dot tone="live" label="live" /><Dot label="neutral" />
          </Demo>
          <Demo title="StatusBadge · every status">
            <div className="sg-wrap">
              {ALL_STATUSES.map((s) => (
                <span key={s} className="sg-status"><StatusBadge status={s === "running" ? null : s} /><span className="ui-mono ui-faint">{s}</span></span>
              ))}
              <span className="sg-status"><StatusBadge status="pending" /><span className="ui-mono ui-faint">other → neutral</span></span>
            </div>
          </Demo>
        </div>
      </Section>

      <Section id="systems" title="STag and VsmGlyph"
        description="Every event, decision card and Regulation panel carries its VSM system tag, from the one mapping in lib/stag.ts, coloured by the --sys-* tokens.">
        <div className="sg-grid">
          <Demo title="STag · every system">
            {[...STAGS, "none" as const].map((t) => (
              <span key={t} className="sg-status"><STag tag={t} /><span className="ui-faint">{t === "none" ? "kernel" : STAG_NAME[t]}</span></span>
            ))}
          </Demo>
          <Demo title="--sys-* tokens">
            {STAGS.map((t) => <span key={t} className="sg-chip" title={`${stagVar(t).fg} on ${stagVar(t).bg}`} style={{ background: stagVar(t).fg }} />)}
          </Demo>
          <Demo title="VsmGlyph" note="lit = active in the run; grey = not">
            <VsmGlyph active={["S1"]} exact={false} size={28} />
            <VsmGlyph active={["S5", "S3", "S3*", "S1"]} size={28} />
            <VsmGlyph active={["S5", "S3", "S3*", "S2", "S1"]} size={28} />
            <VsmGlyph active={["S5", "S4", "S3", "S3*", "S2", "S1", "alarm"]} size={28} />
            <VsmGlyph active={["S5", "S4", "S3", "S3*", "S2", "S1"]} size={16} />
          </Demo>
        </div>
      </Section>

      <Section id="cards" title="Card and Stat" description="Flat, 1px border, 8px radius; hover darkens only the border.">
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

      <Section id="inputs" title="Inputs" description="32px, bordered, focus ring. Labels are real <label>s.">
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
