import { useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { Icon } from "./Icon";
import { Dot } from "./Badge";
import { Meter } from "./Meter";
import { statusLabel, statusTone } from "./format";

export interface TreeNode {
  id: string;
  label: ReactNode;
  /** Status → dot tone (null = running). Omit for no dot. */
  status?: string | null;
  /** The unit's choice tag ("itself", "hands out", "divides"; lib/choice.ts choiceTag). */
  mode?: string | null;
  /** Mini meter: spent vs budget. */
  meter?: { value: number | null | undefined; max: number | null | undefined };
  /** Extra right-aligned content (badges, "paused at checkpoint"). */
  meta?: ReactNode;
  children?: TreeNode[];
}

type Flat = { node: TreeNode; depth: number; parent: string | null; hasKids: boolean };

/** Indented org tree: expand/collapse, status dot, choice tag and mini meter per node.
 *  Selecting a node calls onSelect (open the inspector). WAI-ARIA tree keyboard support:
 *  ↑/↓ move, → expand / first child, ← collapse / parent, Enter/Space select, Home/End. */
export function TreeView({ nodes, selected, onSelect, defaultExpanded = "all", label = "Tree", className }: {
  nodes: TreeNode[];
  selected?: string | null;
  onSelect?: (id: string) => void;
  /** "all", or the ids expanded initially. */
  defaultExpanded?: "all" | string[];
  label?: string;
  className?: string;
}) {
  const [expanded, setExpanded] = useState<Set<string>>(() => {
    if (defaultExpanded !== "all") return new Set(defaultExpanded);
    const all = new Set<string>();
    const walk = (ns: TreeNode[]) => ns.forEach((n) => { if (n.children?.length) { all.add(n.id); walk(n.children); } });
    walk(nodes);
    return all;
  });
  const [focus, setFocus] = useState<string | null>(selected ?? nodes[0]?.id ?? null);
  const ref = useRef<HTMLUListElement>(null);

  const flat = useMemo(() => {
    const out: Flat[] = [];
    const walk = (ns: TreeNode[], depth: number, parent: string | null) => ns.forEach((n) => {
      const hasKids = !!n.children?.length;
      out.push({ node: n, depth, parent, hasKids });
      if (hasKids && expanded.has(n.id)) walk(n.children!, depth + 1, n.id);
    });
    walk(nodes, 0, null);
    return out;
  }, [nodes, expanded]);

  const toggle = (id: string, open?: boolean) => setExpanded((prev) => {
    const next = new Set(prev);
    if (open ?? !next.has(id)) next.add(id); else next.delete(id);
    return next;
  });
  const focusId = (id: string) => {
    setFocus(id);
    requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>(`[data-node="${CSS.escape(id)}"]`)?.focus());
  };

  const onKey = (e: KeyboardEvent) => {
    const i = flat.findIndex((f) => f.node.id === focus);
    if (i < 0) return;
    const cur = flat[i];
    const keys: Record<string, () => void> = {
      ArrowDown: () => flat[i + 1] && focusId(flat[i + 1].node.id),
      ArrowUp: () => flat[i - 1] && focusId(flat[i - 1].node.id),
      Home: () => flat[0] && focusId(flat[0].node.id),
      End: () => flat.length && focusId(flat[flat.length - 1].node.id),
      ArrowRight: () => {
        if (!cur.hasKids) return;
        if (!expanded.has(cur.node.id)) toggle(cur.node.id, true);
        else if (flat[i + 1]) focusId(flat[i + 1].node.id);
      },
      ArrowLeft: () => {
        if (cur.hasKids && expanded.has(cur.node.id)) toggle(cur.node.id, false);
        else if (cur.parent) focusId(cur.parent);
      },
      Enter: () => onSelect?.(cur.node.id),
      " ": () => onSelect?.(cur.node.id),
    };
    const fn = keys[e.key];
    if (fn) { e.preventDefault(); fn(); }
  };

  return (
    <ul className={"ui-tree" + (className ? ` ${className}` : "")} role="tree" aria-label={label} ref={ref} onKeyDown={onKey}>
      {flat.map(({ node: n, depth, hasKids }) => {
        const open = expanded.has(n.id);
        const isSel = selected === n.id;
        return (
          <li
            key={n.id}
            role="treeitem"
            aria-level={depth + 1}
            aria-expanded={hasKids ? open : undefined}
            aria-selected={isSel}
            tabIndex={focus === n.id ? 0 : -1}
            data-node={n.id}
            className={"ui-tree-item" + (isSel ? " is-selected" : "")}
            style={{ paddingLeft: 8 + depth * 16 }}
            onClick={() => { setFocus(n.id); onSelect?.(n.id); }}
            onFocus={() => setFocus(n.id)}
          >
            <span
              className={"ui-tree-chevron" + (hasKids ? "" : " is-leaf") + (open ? " is-open" : "")}
              onClick={(e) => { if (hasKids) { e.stopPropagation(); toggle(n.id); } }}
              aria-hidden
            >
              {hasKids && <Icon icon={ChevronRight} size={14} />}
            </span>
            {n.status !== undefined && <Dot tone={statusTone(n.status)} label={statusLabel(n.status)} />}
            <span className="ui-tree-label">{n.label}</span>
            {n.mode && <span className="ui-tree-mode ui-mono">{n.mode}</span>}
            {n.meta}
            {n.meter && <Meter value={n.meter.value} max={n.meter.max} width={40} className="ui-tree-meter" />}
          </li>
        );
      })}
    </ul>
  );
}
