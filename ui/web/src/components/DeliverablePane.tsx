import { useEffect, useRef, useState } from "react";
import { api, type Deliverable } from "../api";

function AppPreview({ url, entry }: { url: string; entry: string | null }) {
  const [version, reload] = useState(0);
  const [expanded, setExpanded] = useState(false);
  const [copy, setCopy] = useState("Copy");
  const field = useRef<HTMLTextAreaElement>(null);
  const link = window.location.origin + url;

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(link);
      setCopy("Copied");
    } catch {
      field.current?.select();
      setCopy("Copy manually");
    }
  }

  return (
    <>
      <div className="output-row">
        <h2>Deliverable</h2>
        <a className="primary" href={link} target="_blank" rel="noopener noreferrer">Open app ↗</a>
      </div>
      <div className="output-row">
        <textarea rows={3} ref={field} aria-label="App link" readOnly value={link} title={link}
          onFocus={(event) => event.currentTarget.select()} />
        <button onClick={copyLink} onBlur={() => setCopy("Copy")}>{copy}</button>
      </div>
      <div className={expanded ? "app-preview expanded" : "app-preview"}>
        <div className="output-row">
          <span className="mono muted">{entry}</span>
          <button className="sm" onClick={() => reload(version + 1)}>Reload</button>
          <button className="sm" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? "Collapse" : "Expand"}
          </button>
        </div>
        <iframe title="App preview" key={version} src={url} sandbox="allow-scripts allow-forms allow-modals" />
      </div>
    </>
  );
}

function fileRow(file: Deliverable["files"][number]) {
  return (
    <a className="output-row mono" key={file.path} href={file.url} target="_blank" rel="noopener noreferrer">
      <span>{file.path}</span>
      <span className="muted">{file.size < 1024 ? file.size + " B" : (file.size / 1024).toFixed(1) + " KiB"}</span>
    </a>
  );
}

type Props = { id: string; status?: string | null; closedAt?: number };

export function DeliverablePane({ id, status, closedAt }: Props) {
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
  }, [id, status, closedAt, attempt]);

  const tests = data?.files.filter((file) => file.test) ?? [];
  const url = data?.available && data.kind === "web" && data.url;
  return (
    <section className="deliverable" aria-label="Deliverable">
      {url ? <AppPreview url={url} entry={data.entry} /> : <h2>Deliverable</h2>}
      {failed ? (
        <div className="output-row">Couldn’t load files. <button onClick={() => retry(attempt + 1)}>Retry</button></div>
      ) : !data?.available ? (
        <span className="muted">{data ? "The deliverable appears here when the unit finishes." : "Loading…"}</span>
      ) : (
        <>
          {!url && <span className="muted">This isn’t a web page. Download the files or open them below.</span>}
          <div className="card">
            <div className="output-row">
              <h2>Files</h2>
              <a href={data.zip_url} download>Download .zip</a>
            </div>
            {data.files.filter((file) => !file.test).map(fileRow)}
            {tests.length > 0 && (
              <details>
                <summary>Tests ({tests.length})</summary>
                {tests.map(fileRow)}
              </details>
            )}
          </div>
        </>
      )}
    </section>
  );
}
