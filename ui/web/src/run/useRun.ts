// Run loading + live following over SSE. Moved verbatim from the v1 src/pages/RunPage.tsx
// (only `export` was added). Don't change the logic: src/stage.test.tsx covers resume and
// early-ending streams.
import { useEffect, useState } from "react";
import { api, type RunDetail, type VsmEvent } from "../api";

/** Loads the run, then follows it over SSE until run_closed (works for terminal-started runs too). */
export function useRun(id: string) {
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<VsmEvent[]>([]);
  const [live, setLive] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const [after, setAfter] = useState<number>();
  useEffect(() => {
    let cancelled = false;
    let es: EventSource | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let refresh: ReturnType<typeof setTimeout>;
    let latest = -1;
    let endedStream = false;
    function follow(seq: number) {
      setLive(true);
      es = new EventSource(api.streamUrl(id, seq));
      es.addEventListener("event", (m) => {
        const e = JSON.parse((m as MessageEvent).data) as VsmEvent;
        latest = Math.max(latest, e.seq);
        setEvents((prev) => (prev.some((p) => p.seq === e.seq) ? prev : [...prev, e]));
        if (e.src === "ours") {
          clearTimeout(refresh);
          refresh = setTimeout(
            () =>
              api
                .run(id)
                .then((d) => {
                  if (!cancelled && !endedStream && (d.events.at(-1)?.seq ?? -1) >= latest) setDetail(d);
                })
                .catch(() => {}),
            150,
          );
        }
      });
      es.addEventListener("end", () => {
        endedStream = true;
        es?.close();
        clearTimeout(refresh);
        load(true);
      });
    }
    async function load(ended = false) {
      try {
        const d = await api.run(id);
        if (cancelled) return;
        setDetail(d);
        setEvents(d.events);
        setErr(null);
        const seq = d.events.at(-1)?.seq ?? -1;
        const waitingForResume = after != null && seq <= after;
        const running = waitingForResume || d.events.at(-1)?.type !== "run_closed";
        setLive(running);
        // Older servers stop on the first close even when it predates the cursor.
        if (running && ended) timer = setTimeout(() => load(true), 1000);
        else if (running) follow(after ?? seq);
      } catch (e) {
        if (cancelled) return;
        setErr(String(e));
        timer = setTimeout(() => load(ended), 1500);
      }
    }
    if (after != null) follow(after);
    else load();
    return () => {
      cancelled = true;
      es?.close();
      clearTimeout(timer);
      clearTimeout(refresh);
    };
  }, [id, after]);
  return { detail, events, live, err, resume: () => setAfter(events.at(-1)?.seq ?? -1) };
}
