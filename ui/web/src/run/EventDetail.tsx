// Event detail (Timeline drawer, Canvas inspector, Raw tab): the readable body for the event's
// type, its identifiers, a link to the raw engine log of its call, and the full JSON.
import type { ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import type { VsmEvent } from "../api";
import { stagOf, STAG_NAME, type STag as Tag } from "../lib/stag";
import { Badge, CodeBlock, DiffView, Icon, KeyValue, Money, Duration, STag, Tokens, type KeyValueItem } from "../ui";
import { eventKind, eventSummary, isErrorEvent, KIND_LABELS, shortUnit } from "./lib/events";
import "./rd-event.css";

export function rawCallHref(runId: string, callId: string) {
  return `/api/runs/${runId}/raw?call_id=${encodeURIComponent(callId)}`;
}

function Prose({ children }: { children: ReactNode }) {
  return <div className="rd-ev-prose">{children}</div>;
}

function ToolInput({ ev }: { ev: VsmEvent }) {
  const inp = (ev.data?.input ?? {}) as Record<string, any>;
  switch (ev.data?.tool) {
    case "Bash":
      return <CodeBlock code={"$ " + String(inp.command ?? "")} title="Command" wrap lineNumbers={false} />;
    case "Write":
      return <CodeBlock code={String(inp.content ?? "")} title={inp.file_path} />;
    case "Edit":
      return <DiffView before={String(inp.old_string ?? "")} after={String(inp.new_string ?? "")} title={inp.file_path} />;
    default:
      return <CodeBlock code={JSON.stringify(inp, null, 2)} title={`${ev.data?.tool ?? "tool"} input`} lineNumbers={false} />;
  }
}

/** The readable part for known types; null when the JSON below says it all. */
function Body({ ev, result }: { ev: VsmEvent; result?: VsmEvent }) {
  const d = ev.data ?? {};
  switch (ev.type) {
    case "message":
    case "thinking":
    case "followup_sent":
      return d.text ? <Prose>{String(d.text)}</Prose> : null;
    case "final":
      return d.result ? <Prose>{String(d.result)}</Prose> : null;
    case "tool_call":
      return (
        <div className="rd-ev-stack">
          <ToolInput ev={ev} />
          {result && (
            <CodeBlock code={String(result.data?.output ?? "")} title={result.data?.is_error ? "Result (error)" : "Result"}
              className={result.data?.is_error ? "rd-ev-err" : undefined} />
          )}
        </div>
      );
    case "tool_result":
      return <CodeBlock code={String(d.output ?? "")} title="Output" />;
    case "permission_denied":
      return d.message ? <Prose>{String(d.message)}</Prose> : null;
    case "call_finished":
      return (
        <KeyValue items={[
          ["Status", d.status ?? "–"],
          ["Model", <span className="ui-mono">{d.model ?? "–"}</span>],
          ["Cost", <Money value={d.cost_usd} />],
          ["Turns", <span className="ui-mono">{d.turns ?? "–"}</span>],
          ["Time", <Duration seconds={d.duration_s} />],
          ["Tokens in / out", <span><Tokens value={d.tokens?.input_tokens} /> / <Tokens value={d.tokens?.output_tokens} /></span>],
        ]} />
      );
    default:
      return null;
  }
}

/** `tag` comes from the caller's stagResolver (it knows the call's purpose); else stagOf alone. */
export function EventDetail({ ev, result, runId, t0, tag }: { ev: VsmEvent; result?: VsmEvent; runId: string; t0?: string; tag?: Tag }) {
  const kind = eventKind(ev);
  const sys = tag ?? stagOf(ev);
  const items: KeyValueItem[] = [
    { label: "Seq", value: "#" + ev.seq, mono: true },
    { label: "Type", value: ev.type, mono: true },
    { label: "Time", value: <span className="ui-mono">{ev.time}{t0 ? ` (+${elapsedText(t0, ev.time)})` : ""}</span> },
    { label: "Unit", value: ev.unit_id ? <span className="ui-mono" title={ev.unit_id}>{shortUnit(ev.unit_id)}</span> : "run" },
    ...(ev.parent_unit_id ? [{ label: "Parent", value: shortUnit(ev.parent_unit_id), mono: true }] : []),
    ...(ev.call_id ? [{ label: "Call", value: ev.call_id, mono: true }] : []),
    ...(ev.task_id ? [{ label: "Task", value: ev.task_id + (ev.worker ? " · " + ev.worker : ""), mono: true }] : []),
    { label: "Source", value: ev.src === "ours" ? "kernel" : "agent" },
  ];
  const body = <Body ev={ev} result={result} />;
  return (
    <div className="rd-ev">
      <div className="rd-ev-head">
        <STag tag={sys} />
        <span className="rd-ev-sys ui-faint">{sys === "none" ? "Kernel" : STAG_NAME[sys]}</span>
        <Badge tone={isErrorEvent(ev, result) ? "err" : "neutral"}>{KIND_LABELS[kind]}</Badge>
        {!ev.meaningful && <Badge>hidden by default</Badge>}
      </div>
      <p className="rd-ev-summary">{eventSummary(ev) || ev.summary || ev.type}</p>
      {body}
      <KeyValue items={items} />
      {ev.call_id && (
        <a className="rd-ev-raw" href={rawCallHref(runId, ev.call_id)} target="_blank" rel="noreferrer">
          <Icon icon={ExternalLink} size={14} /> Raw engine log for this call
        </a>
      )}
      <CodeBlock code={JSON.stringify(ev, null, 2)} title="Event JSON" maxHeight={360} />
    </div>
  );
}

/** "mm:ss.s" since t0. */
export function elapsedText(t0: string | undefined, t: string): string {
  if (!t0) return "";
  const s = Math.max(0, (Date.parse(t) - Date.parse(t0)) / 1000);
  if (!Number.isFinite(s)) return "";
  const m = Math.floor(s / 60);
  const rest = s - m * 60;
  return `${String(m).padStart(2, "0")}:${rest.toFixed(1).padStart(4, "0")}`;
}
