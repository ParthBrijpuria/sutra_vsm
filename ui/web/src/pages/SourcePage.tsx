// Read-only view of one repo file or folder (#/source/<path>); the Architecture page links here.
import { useEffect, useState } from "react";
import { File, FileQuestion, Folder } from "lucide-react";
import { api, type SourceEntry } from "../api";
import { sourceHref } from "../lib/architecture";
import { Button, Callout, Card, CodeBlock, EmptyState, Icon, Loading, Page, PageHeader, Skeleton } from "../ui";
import "./pages.css";

export function SourcePage({ path }: { path: string }) {
  const [entry, setEntry] = useState<SourceEntry | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setEntry(null); setErr(null);
    api.source(path).then((e) => { if (alive) setEntry(e); }).catch((e) => { if (alive) setErr(e instanceof Error ? e.message : String(e)); });
    return () => { alive = false; };
  }, [path, attempt]);

  const parts = path.split("/").filter(Boolean);
  const name = parts[parts.length - 1] ?? "project";
  const crumbs = (
    <nav aria-label="Path" className="pg-crumbs">
      <a href="#/architecture">Architecture</a>
      <span className="pg-crumb-sep">/</span>
      {parts.length ? <a href={sourceHref("")}>project</a> : <span aria-current="page">project</span>}
      {parts.map((p, i) => (
        <span key={i} className="pg-crumb">
          <span className="pg-crumb-sep">/</span>
          {i === parts.length - 1 ? <span className="ui-mono" aria-current="page">{p}</span>
            : <a className="ui-mono" href={sourceHref(parts.slice(0, i + 1).join("/"))}>{p}</a>}
        </span>
      ))}
    </nav>
  );

  return (
    <Page className="pg-source">
      <PageHeader breadcrumb={crumbs} title={<span className="ui-mono">{name}{entry?.kind === "dir" && parts.length ? "/" : ""}</span>}
        description={entry?.kind === "dir" ? `${entry.entries?.length ?? 0} entries · read-only` : entry ? "Read-only source" : undefined} />
      {err && (
        <Callout tone="err" title="Couldn’t open this path" action={<Button size="sm" onClick={() => setAttempt(attempt + 1)}>Retry</Button>}>{err}</Callout>
      )}
      {!entry && !err && (
        <Loading label="Loading source…"><Card><Skeleton width="30%" /><Skeleton width="60%" style={{ marginTop: 8 }} /><Skeleton width="45%" style={{ marginTop: 8 }} /></Card></Loading>
      )}
      {entry?.kind === "dir" && (
        (entry.entries ?? []).length === 0 ? <EmptyState compact title="Empty folder." /> : (
          <Card padding={false}>
            <ul className="pg-srclist">
              {(entry.entries ?? []).map((e) => (
                <li key={e.name}>
                  <a className="pg-srclist-row" href={sourceHref([...parts, e.name].join("/"))}>
                    <Icon icon={e.dir ? Folder : File} size={14} className="ui-faint" />
                    <span className="ui-mono">{e.name}{e.dir ? "/" : ""}</span>
                  </a>
                </li>
              ))}
            </ul>
          </Card>
        )
      )}
      {entry?.kind === "file" && (entry.text == null
        ? <EmptyState icon={FileQuestion} title={entry.note ?? "This file can’t be shown."} />
        : <CodeBlock code={entry.text} title={<span className="ui-mono">{path}</span>} maxHeight="none" />)}
    </Page>
  );
}
