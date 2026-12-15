// Deliverable tab (DESIGN.md §4.8): Files (tree, tests tagged, viewer), Diff, Tests and Preview
// (web deliverables, sandboxed), plus Open app and Download zip. Restyles the v1 DeliverablePane.
import { useEffect, useMemo, useState, type MouseEvent } from "react";
import { Check, ChevronDown, ChevronRight, Copy, Download, ExternalLink, File, FileDiff, Folder, FlaskConical, Maximize2, Minimize2, Package, RefreshCw } from "lucide-react";
import { api, type Deliverable } from "../../api";
import { runOutcome } from "../../lib/timeline";
import { useQuery } from "../../lib/router";
import {
  Badge, Button, Callout, CodeBlock, copyText, DiffView, Duration, EmptyState, Icon, IconButton, Input, Segmented, Skeleton, Stat, Table, toast, type Column,
} from "../../ui";
import type { RunTabProps } from "../types";
import "./rd-deliverable.css";

type DFile = Deliverable["files"][number];
type View = "files" | "diff" | "tests" | "preview";

export function DeliverableTab({ id, detail, events }: RunTabProps) {
  const closed = events.at(-1)?.type === "run_closed" ? events.at(-1)?.seq : undefined;
  const status = detail.unit?.status ?? runOutcome(events).status;
  const [data, setData] = useState<Deliverable>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let active = true;
    setFailed(false);
    api.deliverable(id).then(
      (result) => { if (active) setData(result); },
      () => { if (active) setFailed(true); },
    );
    return () => { active = false; };
  }, [id, status, closed, attempt]);

  const [query, setQuery] = useQuery();
  const web = !!(data?.available && data.kind === "web" && data.url);
  const views: { value: View; label: string }[] = [
    ...(web ? [{ value: "preview" as View, label: "Preview" }] : []),
    { value: "files", label: "Files" },
    { value: "diff", label: "Diff" },
    { value: "tests", label: "Tests" },
  ];
  const requested = query.get("view") as View | null;
  const view: View = views.some((v) => v.value === requested) ? requested! : web ? "preview" : "files";
  const link = web ? window.location.origin + data!.url! : "";

  return (
    <section className="rd-dl" aria-label="Deliverable">
      <div className="rd-dl-bar">
        <Segmented label="Deliverable view" value={view} onChange={(v) => setQuery({ view: v === (web ? "preview" : "files") ? null : v })}
          options={views} />
        <div className="rd-dl-actions">
          {web && (
            <Button variant="primary" size="sm" href={link} target="_blank" rel="noopener noreferrer" data-action="open-app"
              iconRight={<Icon icon={ExternalLink} size={14} />}>Open app</Button>
          )}
          {data?.available && (
            <Button size="sm" href={data.zip_url} download icon={<Icon icon={Download} size={14} />}>Download .zip</Button>
          )}
        </div>
      </div>
      {view === "diff" ? <DiffPanel id={id} closed={closed} /> :
        view === "tests" ? <TestsPanel id={id} closed={closed} goal={detail.header?.task === "goal"} /> :
        failed ? (
          <Callout tone="err" title="Couldn’t load the deliverable." action={<Button size="sm" onClick={() => retry(attempt + 1)}>Retry</Button>} />
        ) : !data ? (
          <Skeleton height={240} width="100%" />
        ) : !data.available ? (
          <EmptyState icon={Package} title="The deliverable appears here when the unit finishes." compact />
        ) : view === "preview" && web ? (
          <Preview url={data.url!} entry={data.entry} link={link} />
        ) : (
          <FilesPanel files={data.files} web={web} />
        )}
    </section>
  );
}

// --- files ----------------------------------------------------------------------------------------

interface DirNode { name: string; path: string; dirs: DirNode[]; files: DFile[] }

export function fileTree(files: DFile[]): DirNode {
  const root: DirNode = { name: "", path: "", dirs: [], files: [] };
  for (const f of files) {
    const parts = f.path.split("/");
    let node = root;
    for (const p of parts.slice(0, -1)) {
      const path = node.path ? node.path + "/" + p : p;
      let next = node.dirs.find((d) => d.name === p);
      if (!next) { next = { name: p, path, dirs: [], files: [] }; node.dirs.push(next); }
      node = next;
    }
    node.files.push(f);
  }
  const sort = (n: DirNode) => { n.dirs.sort((a, b) => a.name.localeCompare(b.name)); n.files.sort((a, b) => a.path.localeCompare(b.path)); n.dirs.forEach(sort); };
  sort(root);
  return root;
}

const size = (n: number) => (n < 1024 ? n + " B" : (n / 1024).toFixed(1) + " KiB");

function FilesPanel({ files, web }: { files: DFile[]; web: boolean }) {
  const tree = useMemo(() => fileTree(files), [files]);
  const [selected, setSelected] = useState<DFile | null>(null);
  const tests = files.filter((f) => f.test).length;
  return (
    <div className="rd-dl-files">
      <div className="rd-dl-tree" role="tree" aria-label="Files">
        <div className="rd-dl-tree-head">
          <span>{files.length} files</span>
          {tests > 0 && <span className="ui-faint">{tests} tests</span>}
        </div>
        <TreeDir node={tree} depth={0} selected={selected} onSelect={setSelected} />
      </div>
      <div className="rd-dl-view">
        {selected ? <FileViewer file={selected} key={selected.path} /> : (
          <EmptyState icon={File} title={web ? "Pick a file to read it, or open Preview to use the app." : "Pick a file to read it."} compact />
        )}
      </div>
    </div>
  );
}

function TreeDir({ node, depth, selected, onSelect }: { node: DirNode; depth: number; selected: DFile | null; onSelect: (f: DFile) => void }) {
  return (
    <>
      {node.dirs.map((d) => <TreeFolder key={d.path} node={d} depth={depth} selected={selected} onSelect={onSelect} />)}
      {node.files.map((f) => {
        const name = f.path.split("/").at(-1);
        const click = (e: MouseEvent) => {
          if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
          e.preventDefault();
          onSelect(f);
        };
        return (
          <a key={f.path} role="treeitem" aria-selected={selected?.path === f.path} href={f.url} target="_blank" rel="noopener noreferrer"
            className={"rd-dl-file" + (selected?.path === f.path ? " is-selected" : "")} style={{ ["--rd-depth" as string]: depth }} onClick={click}>
            <Icon icon={f.test ? FlaskConical : File} size={14} className="rd-dl-ficon" />
            <span className="rd-dl-fname ui-mono">{name}</span>
            {f.test && <Badge>test</Badge>}
            <span className="rd-dl-fsize ui-mono">{size(f.size)}</span>
          </a>
        );
      })}
    </>
  );
}

function TreeFolder({ node, depth, selected, onSelect }: { node: DirNode; depth: number; selected: DFile | null; onSelect: (f: DFile) => void }) {
  const [open, setOpen] = useState(true);
  return (
    <div role="group">
      <button type="button" role="treeitem" aria-expanded={open} className="rd-dl-dir" style={{ ["--rd-depth" as string]: depth }} onClick={() => setOpen(!open)}>
        <Icon icon={open ? ChevronDown : ChevronRight} size={14} className="rd-dl-ficon" />
        <Icon icon={Folder} size={14} className="rd-dl-ficon" />
        <span className="ui-mono">{node.name}</span>
      </button>
      {open && <TreeDir node={node} depth={depth + 1} selected={selected} onSelect={onSelect} />}
    </div>
  );
}

const MAX_VIEW = 400_000;

function FileViewer({ file }: { file: DFile }) {
  const [text, setText] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    if (file.size > MAX_VIEW) { setErr("This file is too large to show here."); return; }
    fetch(file.url)
      .then(async (r) => { if (!r.ok) throw new Error(`${r.status}`); return r.text(); })
      .then((t) => { if (!active) return; if (/\u0000/.test(t.slice(0, 2000))) setErr("Binary file."); else setText(t); })
      .catch((e) => { if (active) setErr(`Couldn’t load this file (${e.message ?? e}).`); });
    return () => { active = false; };
  }, [file.url, file.size]);
  if (err) return <Callout tone="info" title={err} action={<Button size="sm" href={file.url} target="_blank" rel="noopener noreferrer">Open raw</Button>} />;
  if (text == null) return <Skeleton height={240} width="100%" />;
  return <CodeBlock code={text || " "} title={<span className="ui-mono">{file.path}</span>} maxHeight="min(70vh, 720px)" />;
}

// --- diff -----------------------------------------------------------------------------------------

export function splitDiff(diff: string): { path: string; text: string; add: number; del: number }[] {
  const parts = diff.split(/^(?=diff --git )/m).filter((p) => p.trim());
  return parts.map((text) => {
    const m = /^diff --git a\/(.+?) b\/(.+)$/m.exec(text);
    const lines = text.split("\n");
    return {
      path: m ? m[2] : "changes",
      text,
      add: lines.filter((l) => l.startsWith("+") && !l.startsWith("+++")).length,
      del: lines.filter((l) => l.startsWith("-") && !l.startsWith("---")).length,
    };
  });
}

function useText(url: string, deps: unknown[]) {
  const [state, setState] = useState<{ text?: string; err?: string }>({});
  useEffect(() => {
    let active = true;
    setState({});
    fetch(url)
      .then(async (r) => { if (!r.ok) throw new Error(`${r.status} ${await r.text()}`); return r.text(); })
      .then((text) => active && setState({ text }), (e) => active && setState({ err: String(e.message ?? e) }));
    return () => { active = false; };
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return state;
}

function DiffPanel({ id, closed }: { id: string; closed?: number }) {
  const { text, err } = useText(`/api/runs/${id}/diff`, [id, closed]);
  const files = useMemo(() => (text ? splitDiff(text) : []), [text]);
  if (err) return <Callout tone="err" title="Couldn’t load the diff.">{err}</Callout>;
  if (text == null) return <Skeleton height={240} width="100%" />;
  if (!files.length) return <EmptyState icon={FileDiff} title="No diff yet: it is recorded when the run freezes its output." compact />;
  const add = files.reduce((n, f) => n + f.add, 0);
  const del = files.reduce((n, f) => n + f.del, 0);
  return (
    <div className="rd-dl-diff">
      <nav className="rd-dl-diffnav" aria-label="Changed files">
        <div className="rd-dl-tree-head">
          <span>{files.length} files</span>
          <span className="ui-mono"><span className="rd-add">+{add}</span> <span className="rd-del">−{del}</span></span>
        </div>
        {files.map((f, i) => (
          <a key={i} href={`#rd-diff-${i}`} className="rd-dl-file" onClick={(e) => { e.preventDefault(); document.getElementById(`rd-diff-${i}`)?.scrollIntoView({ block: "start", behavior: "smooth" }); }}>
            <span className="rd-dl-fname ui-mono">{f.path}</span>
            <span className="rd-dl-fsize ui-mono"><span className="rd-add">+{f.add}</span> <span className="rd-del">−{f.del}</span></span>
          </a>
        ))}
      </nav>
      <div className="rd-dl-diffs">
        {files.map((f, i) => (
          <div id={`rd-diff-${i}`} key={i} className="rd-dl-diffitem">
            <DiffView diff={f.text} title={<span className="ui-mono">{f.path}</span>} maxHeight={560} />
          </div>
        ))}
      </div>
    </div>
  );
}

// --- tests ----------------------------------------------------------------------------------------

interface TestCase { name: string; outcome: string; message?: string }
interface TestReport { total: number; passed: number; failed: number; errors: number; skipped: number; exit_code?: number; duration_s?: number; cases: TestCase[] }

function TestsPanel({ id, closed, goal }: { id: string; closed?: number; goal: boolean }) {
  const { text, err } = useText(`/api/runs/${id}/tests`, [id, closed]);
  const report = useMemo<TestReport | null>(() => { try { return text ? JSON.parse(text) : null; } catch { return null; } }, [text]);
  if (err) return <Callout tone="err" title="Couldn’t load the tests.">{err}</Callout>;
  if (text == null) return <Skeleton height={240} width="100%" />;
  if (!report) return <EmptyState icon={FlaskConical} title={goal ? "No hidden tests: goal runs are checked by the unit audit only." : "No hidden test results yet."} compact />;
  const cases = report.cases ?? [];
  const cols: Column<TestCase>[] = [
    { key: "outcome", header: "Result", width: 112, cell: (c) => <Badge tone={c.outcome === "passed" ? "ok" : c.outcome === "skipped" ? "neutral" : "err"} dot>{c.outcome}</Badge>, sortValue: (c) => c.outcome },
    { key: "name", header: "Test", cell: (c) => <span className="rd-dl-case"><span className="ui-mono">{c.name.split("::").at(-1)}</span><span className="ui-faint ui-mono">{c.name.split("::").slice(0, -1).join("::")}</span></span>, sortValue: (c) => c.name },
    { key: "msg", header: "Message", hideOnMobile: true, cell: (c) => <span className="rd-dl-msg">{c.message || ""}</span> },
  ];
  const all = report.total > 0 && report.passed === report.total;
  return (
    <div className="rd-dl-tests">
      <div className="ui-stat-grid">
        <Stat label="Hidden tests" value={<span className="ui-mono">{report.passed}/{report.total}</span>} delta={{ value: all ? "all passed" : "failures", tone: all ? "ok" : "err" }} />
        <Stat label="Failed" value={<span className="ui-mono">{report.failed + (report.errors ?? 0)}</span>} sub={report.errors ? `${report.errors} errors` : "including errors"} />
        <Stat label="Skipped" value={<span className="ui-mono">{report.skipped ?? 0}</span>} />
        <Stat label="Time" value={<Duration seconds={report.duration_s} />} sub={report.exit_code != null ? `exit code ${report.exit_code}` : undefined} />
      </div>
      <Table columns={cols} rows={cases} rowKey={(c) => c.name} caption="Hidden test cases" dense
        defaultSort={all ? undefined : { key: "outcome", dir: "asc" }} />
    </div>
  );
}

// --- preview --------------------------------------------------------------------------------------

function Preview({ url, entry, link }: { url: string; entry: string | null; link: string }) {
  const [version, reload] = useState(0);
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  return (
    <div className={"rd-dl-preview" + (expanded ? " is-expanded" : "")}>
      <div className="rd-dl-pbar">
        <Input size="sm" aria-label="App link" readOnly value={link} title={link} className="ui-mono" onFocus={(e) => e.currentTarget.select()} />
        <IconButton label={copied ? "Copied" : "Copy link"} icon={<Icon icon={copied ? Check : Copy} />}
          onClick={() => copyText(link).then(() => { setCopied(true); toast({ title: "Copied app link", tone: "ok" }); setTimeout(() => setCopied(false), 1500); })} />
        <IconButton label="Reload" icon={<Icon icon={RefreshCw} />} onClick={() => reload(version + 1)} />
        <IconButton label={expanded ? "Collapse" : "Expand"} icon={<Icon icon={expanded ? Minimize2 : Maximize2} />} aria-expanded={expanded} onClick={() => setExpanded(!expanded)} />
      </div>
      {entry && <div className="rd-dl-entry ui-faint ui-mono">{entry}</div>}
      <iframe title="App preview" key={version} src={url} sandbox="allow-scripts allow-forms allow-modals" />
    </div>
  );
}
