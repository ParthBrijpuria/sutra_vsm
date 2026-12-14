// PLACEHOLDER (part A). Part D replaces this with the v2 Raw tab (DESIGN.md §4.9).
// Until then: the old run details panel, the calls with raw-log links, and the run header JSON.
import { ExternalLink } from "lucide-react";
import type { Call } from "../../api";
import { CodeBlock, Duration, Icon, Money, Section, StatusBadge, Table, type Column } from "../../ui";
import { RunContext } from "../RunDetails";
import type { RunTabProps } from "../types";

export function RawTab({ id, detail, events }: RunTabProps) {
  const calls = detail.unit?.calls ?? [];
  const cols: Column<Call>[] = [
    { key: "purpose", header: "Purpose", cell: (c) => `${c.purpose} · R${c.round}`, sortValue: (c) => c.purpose },
    { key: "vsm", header: "VSM role", cell: (c) => c.vsm },
    { key: "model", header: "Model", cell: (c) => `${c.engine} · ${c.model}`, mono: true, hideOnMobile: true },
    { key: "status", header: "Status", cell: (c) => <StatusBadge status={c.status} /> },
    { key: "turns", header: "Turns", cell: (c) => c.turns ?? "–", numeric: true, sortValue: (c) => c.turns },
    { key: "cost", header: "Cost", cell: (c) => <Money value={c.cost_usd} />, numeric: true, sortValue: (c) => c.cost_usd },
    { key: "dur", header: "Time", cell: (c) => <Duration seconds={c.duration_s} />, numeric: true, sortValue: (c) => c.duration_s },
    { key: "raw", header: "", cell: (c) => (
      <a href={`/api/runs/${id}/raw?call_id=${encodeURIComponent(c.call_id)}`} target="_blank" rel="noreferrer" aria-label={`Raw log for ${c.call_id}`}>
        <Icon icon={ExternalLink} size={14} />
      </a>
    ) },
  ];
  return (
    <div className="rp-stack">
      {calls.length > 0 && (
        <Section title="Calls" description={`${calls.length} model calls`}>
          <Table columns={cols} rows={calls} rowKey={(c) => c.call_id} caption="Calls" />
        </Section>
      )}
      <Section title="Run details"><div className="rp-legacy-box"><RunContext detail={detail} events={events} /></div></Section>
      <Section title="Header" description="Engine versions, permissions and paths as recorded.">
        <CodeBlock code={JSON.stringify(detail.header ?? {}, null, 2)} title="header.json" />
      </Section>
    </div>
  );
}
