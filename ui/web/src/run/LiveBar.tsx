// Live bar (DESIGN.md §3 "Live runs"): shown while the run is live or needs an answer, in the
// sticky slot above the run tabs. Answer (needs_human), Add requirement (`vsm require`), Cancel
// (confirm → POST /cancel), toasts, and a "paused at checkpoint" badge from unit_paused /
// unit_resumed. The kernel has no human pause/resume, so there is no such control here.
import { useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ListPlus, MessageCircleQuestion, OctagonX, PauseCircle } from "lucide-react";
import { api, type VsmEvent } from "../api";
import { Badge, Button, Dialog, Dot, Icon, Kbd, Textarea, toast, Tooltip } from "../ui";
import { shortUnit } from "./lib/events";
import type { RunTabProps } from "./types";
import "./rd-livebar.css";

/** Units paused by the safe-change protocol and not yet resumed (in pause order). */
export function pausedUnits(events: VsmEvent[]): { unit: string; reason: string; seq: number }[] {
  const paused = new Map<string, { unit: string; reason: string; seq: number }>();
  for (const e of events) {
    const u = e.data?.unit_id ?? e.unit_id;
    if (!u) continue;
    if (e.type === "unit_paused" && e.data?.safe !== false) paused.set(u, { unit: u, reason: String(e.data?.reason ?? ""), seq: e.seq });
    if (e.type === "unit_resumed") paused.delete(u);
  }
  return [...paused.values()];
}

type Mode = null | "answer" | "require";

export function LiveBar({ id, detail, events, live, resume }: RunTabProps) {
  const waiting = detail.unit?.status === "needs_human";
  const [mode, setMode] = useState<Mode>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const paused = useMemo(() => pausedUnits(events), [events]);
  if (!live && !waiting) return null;

  const answered = detail.unit?.answers?.length ?? 0;
  const question = detail.unit?.questions?.[answered]?.question ?? detail.unit?.questions?.at(-1)?.question;
  const open = (m: Mode) => {
    setMode(mode === m ? null : m);
    setText("");
    requestAnimationFrame(() => field.current?.focus());
  };

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    const value = text.trim();
    if (!value || busy) return;
    setBusy(true);
    try {
      if (mode === "answer") {
        await api.answer(id, value);
        toast({ title: "Answer sent", description: "The run continues from where it stopped.", tone: "ok" });
        resume();
      } else {
        await api.require(id, value);
        toast({ title: "Requirement added", description: "The kernel reads it at its next check (S4).", tone: "ok" });
      }
      setMode(null);
      setText("");
    } catch (err) {
      toast({ title: mode === "answer" ? "Couldn’t send the answer" : "Couldn’t add the requirement", description: String((err as Error).message ?? err), tone: "err" });
    } finally {
      setBusy(false);
    }
  }

  async function cancelRun() {
    setCancelling(true);
    try {
      await api.cancel(id, reason.trim() || undefined);
      toast({ title: "Cancelling the run", description: "Every unit stops and its processes are killed.", tone: "warn" });
      setConfirm(false);
      setReason("");
    } catch (err) {
      toast({ title: "Couldn’t cancel the run", description: String((err as Error).message ?? err), tone: "err" });
    } finally {
      setCancelling(false);
    }
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit();
    if (e.key === "Escape") { e.stopPropagation(); setMode(null); }
  };

  return (
    <div className="rd-live" role="region" aria-label="Live run controls">
      <div className="rd-live-row">
        <div className="rd-live-state" role="status">
          <Dot tone={waiting ? "warn" : "live"} />
          {waiting ? (
            <span className="rd-live-text"><b>Waiting for your answer</b>{question && <span className="rd-live-q" title={question}> · {question}</span>}</span>
          ) : (
            <span className="rd-live-text"><b>Running</b><span className="ui-faint"> · new events stream in as they happen</span></span>
          )}
          {paused.length > 0 && (
            <Tooltip content={paused.map((p) => `${p.unit}: ${p.reason}`).join("\n")}>
              <Badge tone="warn" className="rd-live-paused">
                <Icon icon={PauseCircle} size={12} /> Paused at checkpoint · {paused.map((p) => shortUnit(p.unit)).join(", ")}
              </Badge>
            </Tooltip>
          )}
        </div>
        <div className="rd-live-actions">
          {waiting && (
            <Button size="sm" variant={mode === "answer" ? "secondary" : "primary"} icon={<Icon icon={MessageCircleQuestion} size={14} />}
              aria-expanded={mode === "answer"} onClick={() => open("answer")}>Answer</Button>
          )}
          {live && (
            <Button size="sm" icon={<Icon icon={ListPlus} size={14} />} aria-expanded={mode === "require"} onClick={() => open("require")}>
              Add requirement
            </Button>
          )}
          {live && (
            <Button size="sm" variant="ghost" className="rd-live-cancel" icon={<Icon icon={OctagonX} size={14} />} onClick={() => setConfirm(true)}>
              Cancel
            </Button>
          )}
        </div>
      </div>
      {mode && (
        <form className="rd-live-form" onSubmit={submit}>
          <Textarea ref={field} rows={3} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} maxLength={mode === "require" ? 2000 : undefined}
            aria-label={mode === "answer" ? "Your answer" : "New requirement"}
            placeholder={mode === "answer" ? "Answer the question above. The unit resumes with it." : "A requirement the run must also meet, e.g. “Amounts must round half up.”"} />
          <div className="rd-live-formbar">
            <span className="ui-faint rd-live-hint"><Kbd keys={["Mod", "Enter"]} /> to send · <Kbd>Esc</Kbd> to close</span>
            <Button size="sm" variant="ghost" onClick={() => setMode(null)}>Close</Button>
            <Button size="sm" variant="primary" type="submit" loading={busy} disabled={!text.trim()}>
              {mode === "answer" ? "Send answer" : "Add requirement"}
            </Button>
          </div>
        </form>
      )}
      <Dialog open={confirm} onClose={() => !cancelling && setConfirm(false)} size="sm" title="Cancel this run?"
        description="Every running unit stops and its processes are killed. Work done so far stays in the log; the run can’t be resumed."
        footer={<>
          <Button variant="secondary" onClick={() => setConfirm(false)} disabled={cancelling}>Keep running</Button>
          <Button variant="danger" onClick={cancelRun} loading={cancelling}>Cancel run</Button>
        </>}>
        <Textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} label="Reason (optional)" placeholder="Logged with the cancellation" />
      </Dialog>
    </div>
  );
}
