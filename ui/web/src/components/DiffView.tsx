import { useState } from "react";
import { diffStats, parseDiff, splitRows, type DiffLine } from "../lib/diff";
import { Empty } from "./common";

function Num({ n }: { n?: number }) {
  return <td className="ln">{n ?? ""}</td>;
}

function Cell({ l, side }: { l: DiffLine | null; side: "old" | "new" }) {
  return (
    <>
      <Num n={l ? (side === "old" ? l.oldNo : l.newNo) : undefined} />
      <td className={`lc ${l ? l.kind : "none"}`}>{l?.text ?? ""}</td>
    </>
  );
}

export function DiffView({ text }: { text: string }) {
  const [mode, setMode] = useState<"unified" | "split">("unified");
  const files = parseDiff(text);
  if (!files.length) return <Empty>No changes recorded for this run.</Empty>;
  const st = diffStats(files);
  return (
    <div>
      <div className="tl-bar">
        <span className="muted">{st.files} files · <span className="add">+{st.add}</span> <span className="del">−{st.del}</span></span>
        <div className="seg">
          <button className={mode === "unified" ? "on" : ""} onClick={() => setMode("unified")}>Unified</button>
          <button className={mode === "split" ? "on" : ""} onClick={() => setMode("split")}>Side by side</button>
        </div>
      </div>
      {files.map((f) => (
        <div className="dfile" key={f.newPath + f.oldPath}>
          <div className="dfile-head mono">
            {f.oldPath === "/dev/null" ? <span className="add">new </span> : f.newPath === "/dev/null" ? <span className="del">deleted </span> : null}
            {f.newPath === "/dev/null" ? f.oldPath : f.newPath}
          </div>
          {f.binary && <Empty>binary file</Empty>}
          <table className="dtable">
            {/* fixed layout takes widths from the first row (a full-width hunk header), so set them here */}
            <colgroup>
              {mode === "unified"
                ? <><col className="c-ln" /><col className="c-ln" /><col /></>
                : <><col className="c-ln" /><col /><col className="c-ln" /><col /></>}
            </colgroup>
            <tbody>
              {f.hunks.map((h, hi) => [
                <tr key={`h${hi}`} className="hunk"><td colSpan={mode === "split" ? 4 : 3}>{h.header}</td></tr>,
                ...(mode === "unified"
                  ? h.lines.map((l, i) => (
                      <tr key={`${hi}-${i}`}>
                        <Num n={l.oldNo} /><Num n={l.newNo} />
                        <td className={`lc ${l.kind}`}>{l.kind === "add" ? "+" : l.kind === "del" ? "-" : " "}{l.text}</td>
                      </tr>))
                  : splitRows(h).map(([a, b], i) => (
                      <tr key={`${hi}-${i}`}><Cell l={a} side="old" /><Cell l={b} side="new" /></tr>))),
              ])}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}
