// Tasks (#/tasks), DESIGN.md §4 (v3: neutral tags; "Run this task" is the sheet's one blue button): the demo gallery. A card opens a sheet (kept in the hash
// query, #/tasks?task=demo-01) with the prompt, notes, follow-up, limits, latest runs and
// "Run this task" (#/new/<task>).
import { useEffect, useRef, useState } from "react";
import { FolderOpen, Play } from "lucide-react";
import { api, type TaskInfo } from "../api";
import { href, runHref, useQuery } from "../lib/router";
import {
  Badge, Button, Callout, Card, Dot, EmptyState, Icon, Id, KeyValue, Loading, Money, Page, PageHeader, RelTime, Section, Sheet,
  Skeleton, SkeletonText, StatusBadge, Tooltip, statusLabel, statusTone,
} from "../ui";
import { excerpt, Prose } from "./Prose";
import { TestsCell } from "./runInfo";
import "./pages.css";

type LatestRun = TaskInfo["latest_runs"][number];

export function TasksPage({ onRun }: { onRun?: (task: string) => void }) {
  const [tasks, setTasks] = useState<TaskInfo[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useQuery();
  useEffect(() => {
    let alive = true;
    api.tasks().then((t) => { if (alive) { setTasks(t); setErr(null); } })
      .catch((e) => { if (alive) setErr(e instanceof Error ? e.message : String(e)); });
    return () => { alive = false; };
  }, [attempt]);

  const openId = query.get("task");
  const open = tasks?.find((t) => t.id === openId) ?? null;
  const runRef = useRef<HTMLButtonElement>(null); // focus the action, so the sheet opens at the top
  const run = (id: string) => (onRun ? onRun(id) : (window.location.hash = `/new/${encodeURIComponent(id)}`));

  return (
    <Page className="pg-tasks">
      <PageHeader title="Tasks" description="Demo tasks in tasks/, each with a prompt, notes and hidden acceptance tests." />
      {err && (
        <Callout tone="err" title="Couldn’t load tasks" action={<Button size="sm" onClick={() => { setErr(null); setAttempt(attempt + 1); }}>Retry</Button>}>
          {err}
        </Callout>
      )}
      {tasks == null && !err && (
        <Loading label="Loading tasks…">
          <div className="pg-card-grid">
            {Array.from({ length: 6 }, (_, i) => (
              <Card key={i} className="pg-taskcard">
                <div className="pg-taskcard-head"><Skeleton width={72} height={14} /><Skeleton width={48} height={20} /></div>
                <SkeletonText lines={3} />
              </Card>
            ))}
          </div>
        </Loading>
      )}
      {tasks?.length === 0 && (
        <EmptyState icon={FolderOpen} title="No demo tasks in tasks/ yet."
          action={<Button href="#/new" icon={<Icon icon={Play} size={14} />}>New run from a goal</Button>} />
      )}
      {tasks && tasks.length > 0 && (
        <div className="pg-card-grid">
          {tasks.map((t) => <TaskCard key={t.id} task={t} />)}
        </div>
      )}
      <Sheet open={!!open} onClose={() => setQuery({ task: null })} title={open?.id ?? ""} width={600} className="pg-tasksheet" initialFocus={runRef}
        footer={open && (
          <>
            <Button variant="ghost" onClick={() => setQuery({ task: null })}>Close</Button>
            <Button ref={runRef} variant="primary" icon={<Icon icon={Play} size={14} />} onClick={() => run(open.id)}>Run this task</Button>
          </>
        )}>
        {open && <TaskDetail task={open} />}
      </Sheet>
    </Page>
  );
}

function TaskBadges({ task }: { task: TaskInfo }) {
  return (
    <span className="pg-badges">
      <Badge>{task.size}</Badge>
      <Badge>{task.language}</Badge>
      {/* v3: tags are neutral chips; state colour is only for run state (the dots below). */}
      {task.has_acceptance
        ? <Badge title="Hidden acceptance tests grade every run">Hidden tests</Badge>
        : <Badge title="No acceptance tests yet">Tests TODO</Badge>}
      {task.change && <Badge title="change.md: a follow-up request">Follow-up</Badge>}
    </span>
  );
}

function RunDots({ runs }: { runs: LatestRun[] }) {
  if (!runs.length) return <span className="ui-faint pg-dots-none">No runs yet</span>;
  return (
    <span className="pg-dots" aria-label={`Latest runs: ${runs.map((r) => statusLabel(r.status)).join(", ")}`}>
      {runs.slice(0, 8).map((r) => (
        <Tooltip key={r.run_id} content={<>{statusLabel(r.status)} · {r.run_id.slice(0, 8)}{r.tests_total != null ? ` · ${r.tests_passed}/${r.tests_total}` : ""}</>} mono>
          <span className="pg-dot-hit"><Dot tone={statusTone(r.status)} /></span>
        </Tooltip>
      ))}
    </span>
  );
}

function TaskCard({ task }: { task: TaskInfo }) {
  return (
    <Card href={href("/tasks", { task: task.id })} className="pg-taskcard" aria-label={`Task ${task.id}`}>
      <div className="pg-taskcard-head">
        <span className="pg-taskcard-id ui-mono">{task.id}</span>
        <TaskBadges task={task} />
      </div>
      <p className="pg-taskcard-excerpt">{excerpt(task.prompt)}</p>
      <div className="pg-taskcard-foot">
        <RunDots runs={task.latest_runs} />
        {task.latest_runs[0] && <RelTime value={task.latest_runs[0].started_at} className="ui-faint" />}
      </div>
    </Card>
  );
}

function TaskDetail({ task }: { task: TaskInfo }) {
  const limits = Object.entries(task.limits ?? {}).filter(([, v]) => v != null);
  const notes = task.notes.replace(/^# .*\n+/, "");
  return (
    <div className="pg-taskdetail">
      <div className="pg-taskdetail-badges"><TaskBadges task={task} /><span className="ui-faint">role {task.role}</span></div>
      <Section title="Prompt" level={3}><Prose text={task.prompt} className="pg-prose-box" /></Section>
      {notes.trim() && <Section title="Notes" level={3}><Prose text={notes} /></Section>}
      {task.change && (
        <Section title="Follow-up" description="change.md: asked after the first run finishes." level={3}>
          <Prose text={task.change} className="pg-prose-box" />
        </Section>
      )}
      {limits.length > 0 && (
        <Section title="Limits" level={3}>
          <KeyValue items={limits.map(([k, v]) => ({ label: k.replace(/_/g, " "), value: String(v), mono: true }))} />
        </Section>
      )}
      <Section title="Latest runs" level={3}>
        {task.latest_runs.length === 0 ? <EmptyState compact title="Not run yet." /> : (
          <ul className="pg-latest">
            {task.latest_runs.map((r) => (
              <li key={r.run_id}>
                <a href={runHref(r.run_id)} className="pg-latest-row">
                  <StatusBadge status={r.status} />
                  <Id value={r.run_id} copy={false} />
                  <span className="ui-faint pg-ellipsis">{r.model ?? r.engine ?? ""}</span>
                  <TestsCell row={{ task: task.id, tests_passed: r.tests_passed, tests_total: r.tests_total }} />
                  <Money value={r.cost_usd} />
                  <RelTime value={r.started_at} className="ui-faint" />
                </a>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
