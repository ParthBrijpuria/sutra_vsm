import { useEffect, useState } from "react";
import { api, type SourceEntry } from "../api";
import { sourceHref } from "../lib/architecture";

/** Read-only view of one repo file or folder (the Architecture page links here). */
export function SourcePage({ path }: { path: string }) {
  const [entry, setEntry] = useState<SourceEntry | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setEntry(null); setErr(null);
    api.source(path).then(setEntry).catch((e) => setErr(String(e)));
  }, [path]);

  const parts = path.split("/").filter(Boolean);
  return (
    <div className="page">
      <div className="crumbs">
        <a href="#/architecture">Architecture</a>
        {" / "}<a href={sourceHref("")}>project</a>
        {parts.map((p, i) => (
          <span key={i}>{" / "}{i === parts.length - 1 ? <b className="mono">{p}</b>
            : <a className="mono" href={sourceHref(parts.slice(0, i + 1).join("/"))}>{p}</a>}</span>
        ))}
      </div>
      {err && <p className="error">{err}</p>}
      {entry?.kind === "dir" && (
        <ul className="src-list">
          {(entry.entries ?? []).map((e) => (
            <li key={e.name}>
              <a className="mono" href={sourceHref([...parts, e.name].join("/"))}>{e.name}{e.dir ? "/" : ""}</a>
            </li>
          ))}
        </ul>
      )}
      {entry?.kind === "file" && (entry.text == null
        ? <p className="muted">{entry.note}</p>
        : <pre className="src">{entry.text.split(/\r?\n/).map((line, i) => (
            <div key={i}><span className="ln">{i + 1}</span>{line}{"\n"}</div>
          ))}</pre>)}
    </div>
  );
}
