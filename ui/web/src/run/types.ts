import type { RunDetail, VsmEvent } from "../api";
export type { RunTab } from "../lib/router";

/** The contract every run tab and the live bar receive (from useRun in src/run/RunPage.tsx).
 *  - `id`      run id
 *  - `detail`  the loaded run (header, unit tree, flags). Refreshed ~150ms after our own events.
 *  - `events`  all events so far; grows live over SSE (dedupe by seq is already done)
 *  - `live`    true while the run is still streaming (not yet run_closed, or waiting to resume)
 *  - `resume`  call after POSTing an answer, to follow the same run again from the last seq */
export interface RunTabProps {
  id: string;
  detail: RunDetail;
  events: VsmEvent[];
  live: boolean;
  resume: () => void;
}
