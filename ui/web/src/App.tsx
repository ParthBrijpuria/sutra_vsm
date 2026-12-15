import { useRef } from "react";
import { FileQuestion } from "lucide-react";
import { NewRunDialog } from "./components/NewRunDialog";
import { go, useRoute, type Location } from "./lib/router";
import { ArchitecturePage } from "./pages/ArchitecturePage";
import { OverviewPage } from "./pages/OverviewPage";
import { RunsPage } from "./pages/RunsPage";
import { SourcePage } from "./pages/SourcePage";
import { StyleguidePage } from "./pages/StyleguidePage";
import { TasksPage } from "./pages/TasksPage";
import { RunPage } from "./run/RunPage";
import { Button, Dialog, EmptyState, ErrorBoundary, Page, useTheme } from "./ui";
import { AppShell } from "./ui/shell";

// Sidebar page links (icons at the sidebar's foot; named links in the narrow-screen menu).
// Disabled entries are future stages: listed here, not rendered, until the
// kernel has them (Stage 6 "Learning" stays hidden). Organisation and Health from v1 are now run
// tabs (Organisation, Regulation).
export const NAV = [
  { id: "overview", label: "Overview", href: "#/", enabled: true },
  { id: "runs", label: "Runs", href: "#/runs", enabled: true },
  { id: "tasks", label: "Tasks", href: "#/tasks", enabled: true },
  { id: "architecture", label: "Architecture", href: "#/architecture", enabled: true },
  { id: "learning", label: "Learning", href: "#/learning", stage: 6, enabled: false,
    note: "Experience records and the similar past runs behind each decision." },
] as const;

const SHOWN = NAV.filter((n) => n.enabled).map(({ id, label, href }) => ({ id, label, href }));

function activeSection(loc: Location): string | null {
  switch (loc.route.name) {
    case "overview": return "overview";
    case "runs": case "run": return "runs";
    case "tasks": return "tasks";
    case "architecture": case "source": return "architecture";
    default: return null;
  }
}

function Page404({ path }: { path: string }) {
  return (
    <Page>
      <EmptyState icon={FileQuestion} title={`No page at #/${path}`} action={<Button href="#/">Go to Overview</Button>} />
    </Page>
  );
}

function PageFor({ loc }: { loc: Location }) {
  const { resolved } = useTheme();
  const r = loc.route;
  switch (r.name) {
    case "overview": return <OverviewPage />;
    case "runs": return <RunsPage />;
    case "run": return <RunPage key={r.id} id={r.id} tab={r.rawTab} />;
    case "tasks": return <TasksPage onRun={(task) => go("/new/" + encodeURIComponent(task))} />;
    case "architecture": return <ArchitecturePage theme={resolved} />;
    case "source": return <SourcePage path={r.path} />;
    case "styleguide": return <StyleguidePage />;
    case "notfound": return <Page404 path={r.path} />;
    case "new": return <OverviewPage />;
  }
}

export function App() {
  const loc = useRoute();
  // #/new opens the New run dialog over the page you came from (Overview on a fresh load).
  const under = useRef<Location | null>(null);
  if (loc.route.name !== "new") under.current = loc;
  const base = under.current;
  const closeNew = () => go(base ? base.hash.replace(/^#/, "") || "/" : "/");
  const shown = base ?? loc;
  const pageKey = shown.route.name === "run" ? `run-${shown.route.id}` : shown.route.name;

  return (
    <AppShell nav={SHOWN} active={activeSection(shown)} runId={shown.route.name === "run" ? shown.route.id : null}>
      <div key={pageKey} className="sh-page">
        <ErrorBoundary title="This page failed to render">
          <PageFor loc={shown.route.name === "new" ? loc : shown} />
        </ErrorBoundary>
      </div>
      {loc.route.name === "new" && (
        <Dialog open onClose={closeNew} title="New run" hideTitle size="lg" className="sh-newrun-dialog">
          <NewRunDialog key={loc.route.task} initialTask={loc.route.task} onCancel={closeNew} />
        </Dialog>
      )}
    </AppShell>
  );
}
