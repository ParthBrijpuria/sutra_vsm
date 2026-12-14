// v1 run summary + details panel (the old run page sidebar), kept so nothing is lost while
// parts C/D rebuild the tabs. Moved verbatim from src/pages/RunPage.tsx.
import type { RunDetail, VsmEvent } from "../api";
import { fmtCost, fmtDur, fmtNum } from "../components/common";
import { runOutcome } from "../lib/timeline";

/** Old sidebar: cost, tokens, turns, agent time, diff, acceptance + run details (engine, permissions, versions…). */
export function RunContext({ detail, events }: { detail: RunDetail; events: VsmEvent[] }) {
  const h = detail.header;
  const o = runOutcome(events);
  const commits = h.commits ?? {};
  const sha = (c: any) => (c?.commit ? String(c.commit).slice(0, 7) : "uncommitted") + (c?.dirty ? "*" : "");
  return (
    <>
      <h2>Run summary</h2>
      <div className="stats">
        <div>
          <b>{fmtCost(o.cost)}</b>
          <span>cost (est.)</span>
        </div>
        <div>
          <b>
            {fmtNum(o.tokens?.input_tokens)} / {fmtNum(o.tokens?.output_tokens)}
          </b>
          <span>tokens in / out</span>
        </div>
        <div>
          <b>{o.turns ?? "–"}</b>
          <span>turns</span>
        </div>
        <div>
          <b>{fmtDur(o.duration)}</b>
          <span>agent time</span>
        </div>
        <div>
          <b>
            {o.diff ? (
              <>
                <span className="add">+{o.diff.add}</span> <span className="del">−{o.diff.del}</span>
              </>
            ) : (
              "–"
            )}
          </b>
          <span>{o.diff ? `${o.diff.files} files` : "diff"}</span>
        </div>
        <div>
          <b className={o.tests ? (o.tests.passed === o.tests.total ? "pass" : "fail") : ""}>
            {h.task === "goal" ? "Unit audit only" : o.tests ? `${o.tests.passed}/${o.tests.total}` : "–"}
          </b>
          <span>acceptance</span>
        </div>
      </div>
      <div className="panel-title">Details</div>
      <div className="kv">
        <div>
          <span>Run ID</span>
          <code>{detail.run_id}</code>
        </div>
        <div>
          <span>role</span>
          {h.role}
        </div>
        <div>
          <span>engine</span>
          {h.engine} <span className="muted">{h.cli_version}</span>
        </div>
        <div>
          <span>model</span>
          {o.model ?? h.model_requested ?? "–"}
        </div>
        <div>
          <span>permissions</span>
          {permissionText(h.permission)}
        </div>
        <div>
          <span>executor</span>
          {h.executor}
          {h.image_digest ? ` · ${h.image_digest}` : ""}
        </div>
        <div>
          <span>versions</span>
          <span className="mono">
            project {sha(commits.project)} · task {sha(commits.task)} · roles {sha(commits.roles)}
          </span>
        </div>
        <div>
          <span>host</span>python {h.host?.python} · {h.host?.platform}
        </div>
        {h.retry_of && (
          <div>
            <span>attempt</span>
            {h.attempt} (retry of <a href={`#/runs/${h.retry_of}`}>{String(h.retry_of).slice(0, 8)}</a>)
          </div>
        )}
      </div>
    </>
  );
}

/** Each adapter describes its own permission setup; show the parts that exist. */
export function permissionText(p: Record<string, unknown> | undefined): string {
  if (!p) return "–";
  if (p.mode) return [p.mode, ((p.tools as string[] | undefined) ?? []).join(", ")].filter(Boolean).join(" · ");
  if (p.sandbox)
    return [
      `sandbox ${p.sandbox}`,
      p.network ? `network ${p.network}` : "",
      p.approval_policy ? `approvals ${p.approval_policy}` : "",
    ]
      .filter(Boolean)
      .join(" · ");
  return "–";
}
