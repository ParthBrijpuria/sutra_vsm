// Live bar (DESIGN.md §3 "Live runs", §4 "Live bar"): shown while the run is live or needs an
// answer, in the sticky slot above the run tabs. v3: answering moved to the QuestionCard at the top
// of the run page (./cards/RunQuestions); the bar keeps Add requirement (`vsm require`) and Cancel
// (confirm → POST /cancel), both outlined, toasts, and a "paused at checkpoint" badge from
// unit_paused / unit_resumed. Stop (confirm → POST /cancel) keeps a resume point; a stopped run
// (out of budget, stopped, timed out) shows Continue (POST /continue, optionally with more money).
import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ListPlus, OctagonX, PauseCircle, PlayCircle } from "lucide-react";
import { api, type VsmEvent } from "../api";
import { Badge, Button, Dialog, Dot, Icon, Input, Kbd, Textarea, toast, Tooltip } from "../ui";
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

/** kernel/unit_runner.py RESUMABLE: a run stopped with one of these can be continued. */
export const RESUMABLE = ["budget_short", "over_budget", "timed_out", "cancelled"];

/** "2.5" → 2.5; empty → 0; anything else (or outside 0..20) → null. */
export function parseAdd(text: string): number | null {
  const t = text.trim().replace(/^\$/, "");
  if (!t) return 0;
  const n = Number(t);
  return Number.isFinite(n) && n >= 0 && n <= 20 ? n : null;
}

/** Another part of the page (the DecisionCard) asks the bar to open its form or its dialog.
 *  `n` changes on every request, so the same request twice opens it twice. */
export interface LiveBarRequest { mode: "require" | "cancel"; n: number }

export function LiveBar({ id, detail, events, live, request, resume }: RunTabProps & { request?: LiveBarRequest | null }) {
  const waiting = detail.unit?.status === "needs_human";
  const [requiring, setRequiring] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const paused = useMemo(() => pausedUnits(events), [events]);
  const status = detail.unit?.status ?? "";
  const stopped = !live && RESUMABLE.includes(status);
  const [add, setAdd] = useState("");
  const [continuing, setContinuing] = useState(false);
  const addUsd = parseAdd(add);

  useEffect(() => {
    if (!request || !live) return;
    if (request.mode === "cancel") setConfirm(true);
    else { setRequiring(true); requestAnimationFrame(() => field.current?.focus()); }
  }, [request?.n]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!live && !waiting && !stopped) return null;

  async function continueRun() {
    if (addUsd == null) return;
    setContinuing(true);
    try {
      await api.continueRun(id, addUsd);
      resume?.();
      toast({ title: "Continuing the run", description: "Finished work is kept; only what wasn’t finished runs.", tone: "ok" });
      setAdd("");
    } catch (err) {
      toast({ title: "Couldn’t continue the run", description: String((err as Error).message ?? err), tone: "err" });
    } finally {
      setContinuing(false);
    }
  }

  if (stopped) {
    const short = status === "budget_short" || status === "over_budget";
    return (
      <div className="rd-live" role="region" aria-label="Stopped run controls">
        <div className="rd-live-row">
          <div className="rd-live-state" role="status">
            <Dot tone="warn" />
            <span className="rd-live-text"><b>Stopped · {status.replace("_", " ")}</b>
              <span className="rd-live-q"> · continue from where it left off{short ? ", with more money if it ran short" : ""}</span></span>
          </div>
          <div className="rd-live-actions">
            <Input aria-label="Add money (USD)" inputMode="decimal" size="sm" className="rd-live-add" value={add}
              placeholder={short ? "+$ more" : "+$ (optional)"} onChange={(e) => setAdd(e.target.value)} />
            <Button size="sm" variant="primary" icon={<Icon icon={PlayCircle} size={14} />} loading={continuing}
              disabled={addUsd == null} onClick={continueRun}>
              Continue
            </Button>
          </div>
        </div>
      </div>
    );
  }

  const toggleRequire = () => {
    setRequiring(!requiring);
    setText("");
    requestAnimationFrame(() => field.current?.focus());
  };

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    const value = text.trim();
    if (!value || busy) return;
    setBusy(true);
    try {
      await api.require(id, value);
      toast({ title: "Requirement added", description: "The run reads it at its next check.", tone: "ok" });
      setRequiring(false);
      setText("");
    } catch (err) {
      toast({ title: "Couldn’t add the requirement", description: String((err as Error).message ?? err), tone: "err" });
    } finally {
      setBusy(false);
    }
  }

  async function cancelRun() {
    setCancelling(true);
    try {
      await api.cancel(id, reason.trim() || undefined);
      toast({ title: "Stopping the run", description: "Every unit stops; finished work is kept and the run can be continued.", tone: "warn" });
      setConfirm(false);
      setReason("");
    } catch (err) {
      toast({ title: "Couldn’t stop the run", description: String((err as Error).message ?? err), tone: "err" });
    } finally {
      setCancelling(false);
    }
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit();
    if (e.key === "Escape") { e.stopPropagation(); setRequiring(false); }
  };

  return (
    <div className="rd-live" role="region" aria-label="Live run controls">
      <div className="rd-live-row">
        <div className="rd-live-state" role="status">
          <Dot tone={waiting ? "warn" : "live"} attention={waiting} />
          {waiting ? (
            <span className="rd-live-text"><b>Waiting for your answer</b><span className="rd-live-q"> · the question is below</span></span>
          ) : (
            <span className="rd-live-text"><b>Running</b><span className="rd-live-q"> · new steps show up as they happen</span></span>
          )}
          {paused.length > 0 && (
            <Tooltip content={paused.map((p) => `${p.unit}: ${p.reason}`).join("\n")}>
              <Badge className="rd-live-paused">
                <Icon icon={PauseCircle} size={12} /> Paused at checkpoint · {paused.map((p) => shortUnit(p.unit)).join(", ")}
              </Badge>
            </Tooltip>
          )}
        </div>
        <div className="rd-live-actions">
          {live && (
            <Button size="sm" icon={<Icon icon={ListPlus} size={14} />} aria-expanded={requiring} onClick={toggleRequire}>
              Add requirement
            </Button>
          )}
          {live && (
            <Button size="sm" icon={<Icon icon={OctagonX} size={14} />} onClick={() => setConfirm(true)}>
              Stop
            </Button>
          )}
        </div>
      </div>
      {requiring && (
        <form className="rd-live-form" onSubmit={submit}>
          <Textarea ref={field} rows={3} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} maxLength={2000}
            aria-label="New requirement"
            placeholder="A requirement the run must also meet, e.g. “Amounts must round half up.”" />
          <div className="rd-live-formbar">
            <span className="rd-live-hint"><Kbd keys={["Mod", "Enter"]} /> to send · <Kbd>Esc</Kbd> to close</span>
            <Button size="sm" variant="ghost" onClick={() => setRequiring(false)}>Close</Button>
            <Button size="sm" variant="primary" type="submit" loading={busy} disabled={!text.trim()}>Add requirement</Button>
          </div>
        </form>
      )}
      <Dialog open={confirm} onClose={() => !cancelling && setConfirm(false)} size="sm" title="Stop this run?"
        description="Every running unit stops and its processes are killed. Finished tasks and files are kept: press Continue later to go on from there (unfinished tasks run again)."
        footer={<>
          <Button variant="secondary" onClick={() => setConfirm(false)} disabled={cancelling}>Keep running</Button>
          <Button variant="danger" onClick={cancelRun} loading={cancelling}>Stop run</Button>
        </>}>
        <Textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} label="Reason (optional)" placeholder="Logged with the stop" />
      </Dialog>
    </div>
  );
}
