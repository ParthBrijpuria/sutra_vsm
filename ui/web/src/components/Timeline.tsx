import { checkText, decisionText, fixText, overText, triggerText } from "../lib/unfold";
import { Fragment, useState } from "react";
import { decisionStep } from "../lib/restructure";
import type { VsmEvent } from "../api";
import { buildRows, elapsed, groupByUnit, isKnown, jsonPreview, type Row } from "../lib/timeline";

function toolDetail(ev: VsmEvent) {
  const inp = (ev.data.input ?? {}) as Record<string, any>;
  switch (ev.data.tool) {
    case "Bash":
      return <pre className="code">$ {inp.command}</pre>;
    case "Write":
      return <><div className="label">{inp.file_path}</div><pre className="code">{inp.content}</pre></>;
    case "Edit":
      return (
        <>
          <div className="label">{inp.file_path}</div>
          <pre className="code diff-del">{inp.old_string}</pre>
          <pre className="code diff-add">{inp.new_string}</pre>
        </>
      );
    default:
      return <pre className="code">{JSON.stringify(inp, null, 2)}</pre>;
  }
}

function Detail({ row }: { row: Row }) {
  const { ev, result } = row;
  if (!isKnown(ev)) return <pre className="code">{JSON.stringify(ev, null, 2)}</pre>;
  switch (ev.type) {
    case "message":
    case "thinking":
      return <div className="prose">{ev.data.text}</div>;
    case "tool_call":
      return (
        <>
          {toolDetail(ev)}
          {result && (
            <>
              <div className="label">{result.data.is_error ? "result (error)" : "result"}</div>
              <pre className={`code ${result.data.is_error ? "err" : ""}`}>{result.data.output}</pre>
            </>
          )}
        </>
      );
    case "tool_result":
      return <pre className="code">{ev.data.output}</pre>;
    case "final":
      return <div className="prose">{ev.data.result}</div>;
    case "followup_sent":
      return <div className="prose">{ev.data.text}</div>;
    default:
      return <pre className="code">{JSON.stringify(ev.data, null, 2)}</pre>;
  }
}

function action(ev: VsmEvent): string {
  if (ev.type === "tool_call") return String(ev.data.tool ?? "tool");
  return ev.type.replace(/_/g, " ");
}

function eventSummary(event: VsmEvent) {
  const { unit_id, type, data: d = {}, summary } = event;
  const id = d.unit_id;
  switch (type) {
    case "unit_created": return id + " · " + d.title + " · attempt " + d.attempt + (d.path ? " · depth " + d.depth : "");
    case "cancel_propagated": return [d.by, d.reason, d.units.join(", "), d.killed + " processes killed"].join(" · ");
    case "parent_context": return [id, d.purpose, d.children + " children", d.prompt_tokens + " estimated tokens",
      d.tokens_in == null ? "usage unavailable" : d.tokens_in + " input tokens"].join(" · ");
    case "alarm_raised": return [d.alarm_id, id, d.type, d.source, d.text, d.suppressed && "suppressed"].filter(Boolean).join(" · ");
    case "alarm_routed": return d.alarm_id + " · " + d.to_unit + " · level " + (d.level ?? "human");
    case "alarm_resolved": return [d.alarm_id, d.by, d.action].join(" · ");
    case "s4_triggered": return id + " · " + d.trigger;
    case "s4_proposal": return [id, "#" + d.n, d.action, d.why].join(" · ");
    case "s5_decision": return [id, d.subject, d.decision, d.rule, d.detail].join(" · ");
    case "functions_table": return "v" + d.version + " · " + d.rows.length + " units";
    case "unit_status": return id + " · " + d.status;
    case "budget_carved": return id + " · $" + d.usd + " · attempt " + d.attempt;
    case "budget_returned": return id + " · spent $" + d.spent + " · " + (d.returned < 0 ? "overspent" : "returned") + " $" + Math.abs(d.returned)
      + (d.over_usd > 0 ? " · overspent $" + d.over_usd : "");
    case "over_carve": return id + " · " + overText(d);
    case "child_decision": return [id, decisionText(d), d.reason].join(" · ");
    case "parent_fix": return fixText(d);
    case "integration_round": return "Round " + d.round + " · " + d.fix_units.map((f: { unit_id: string; paths?: string[] }) =>
      f.unit_id === unit_id ? "Parent fix · " + f.paths?.join(", ") : f.unit_id).join(" · ");
    case "orggraph_version": return [d.version != null && "v" + d.version, d.orggraph?.units && d.orggraph.units.length + " units", d.op, d.reason, d.approved_by].filter(Boolean).join(" · ");
    case "unit_paused": return [id, d.safe === false ? "Pause failed" : "Paused", d.reason].join(" · ");
    case "unit_resumed": return [id, d.reason, d.lost?.length && d.lost.length + " files changed"].filter(Boolean).join(" · ");
    case "activities_proposed": return "Round " + d.round + " · " + (d.activities?.length ?? 0) + " activities · " + (d.errors?.length ?? 0) + " errors";
    case "activities_accepted": return d.activities.map((a: {name: string}) => a.name).join(" · ");
    case "drivers_set": return d.drivers.length + " activities · " + d.coupling.total + " coupling links";
    case "unfold_decision": return d.reason;
    case "registry_version": return "v" + d.version + " · " + d.reason;
    case "interface_notified": return d.interface + " v" + d.version + " · " + d.units.join(", ") + (d.pushed?.length ? " · Pushed to " + d.pushed.join(", ") : "");
    case "commitment_sample": return id + " · " + d.done + "/" + d.total + " done · " + Math.round(100 * d.spend) + "% spent";
    case "renegotiation": return [id, d.action, triggerText(d), d.usd == null ? null : "$" + d.usd, d.reason].filter(Boolean).join(" · ");
    case "child_report": return id + " · " + d.status + " · " + (d.detail || d.report?.summary || "");
    case "spot_check": return id + (d.passed ? " · Pass · " : " · MISMATCH · ") + [checkText(d), d.detail].filter(Boolean).join(" · ");
    default: return decisionStep(event) ?? summary;
  }
}

function TimelineRow({ row, t0 }: { row: Row; t0?: string }) {
  const [open, setOpen] = useState(false);
  const { ev, result } = row;
  const known = isKnown(ev);
  const err = ev.type === "permission_denied" || ev.data?.is_error || result?.data.is_error ||
    (ev.type === "spot_check" && !ev.data.passed) || ev.type === "over_carve" ||
    (ev.type === "child_decision" && ev.data.action === "fail") ||
    (ev.type === "parent_fix" && ev.data.status !== "done") ||
    (ev.type === "budget_returned" && (ev.data.returned < 0 || ev.data.over_usd > 0)) ||
    ["guard_blocked", "report_mismatch", "infra_error", "auth_error", "usage_limited", "config_file_written"].includes(ev.type);
  const summary = known ? eventSummary(ev) : `${ev.summary ? ev.summary + " · " : ""}${jsonPreview(ev.data)}`;
  return (
    <div className={`trow ${open ? "open" : ""} ${err ? "is-err" : ""}`}>
      <button className="trow-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className={err ? "fail" : result ? "pass" : "muted"}>{err ? "!" : result ? "✓" : open ? "⌄" : "›"}</span>
        <span className="t-turn">{ev.turn ? (ev.call_id ? "t" : "+") + ev.turn : ""}</span>
        <span className={`t-src src-${ev.src}`}>{ev.src}</span>
        <span className={`t-act ${known ? "" : "generic"}`} title={ev.type}>
          {known ? action(ev) : ev.type}
        </span>
        <span className={`t-sum ${ev.type === "tool_call" && ev.data.tool === "Bash" ? "mono" : ""}`}>{summary}</span>
        {result?.data.is_error && <span className="t-flag">error</span>}
        {!known && <span className="t-flag new">new type</span>}
        <span className="t-time">{elapsed(t0, ev.time)}</span>
      </button>
      {open && <div className="trow-body"><Detail row={row} /></div>}
    </div>
  );
}

export function Timeline({ events }: { events: VsmEvent[] }) {
  const [showAll, setShowAll] = useState(false);
  const rows = buildRows(events, showAll);
  const groups = groupByUnit(rows);
  const t0 = events[0]?.time;
  const hidden = buildRows(events, true).length - rows.length;
  return (
    <div className="timeline">
      <div className="tl-bar">
        <span className="muted">{rows.length} steps{hidden > 0 ? ` · ${hidden} hidden` : ""}</span>
        <label className="toggle">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          show all events (thinking, notices, tool results)
        </label>
      </div>
      {groups.map((g) => (
        <div key={g.unit ?? "_run"} className={g.unit ? "unit-group" : ""} style={{ marginLeft: Math.max(0, g.depth - 1) * 16 }}>
          {groups.length > 1 && (
            <div className="unit-head">
              <span className="unit-tag">{g.unit ? "unit" : "run"}</span>
              <span className="mono">{g.unit ?? "run-level events"}</span>
              {g.parent && <span className="muted"> ↳ parent <span className="mono">{g.parent}</span></span>}
              <span className="muted"> · {g.rows.length} steps</span>
            </div>
          )}
          {g.rows.map(({ev}, i) => <Fragment key={ev.seq}>
            {ev.call_id && ev.call_id !== g.rows[i-1]?.ev.call_id && <div className="call-head">
              {ev.data.purpose} · Round {ev.data.round} · {ev.data.engine} {ev.data.model}
            </div>}
            {!ev.call_id && g.rows[i-1]?.ev.call_id && <div className="call-head">Unit events</div>}
            <TimelineRow row={g.rows[i]} t0={t0} />
          </Fragment>)}
        </div>
      ))}
    </div>
  );
}
