import { useMemo, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { Icon } from "./Icon";
import { Skeleton } from "./Feedback";

export interface Column<T> {
  key: string;
  header: ReactNode;
  cell: (row: T, index: number) => ReactNode;
  /** Right-aligned mono tabular cell (costs, tokens, durations, counts). */
  numeric?: boolean;
  /** Mono cell without right alignment (ids, paths). */
  mono?: boolean;
  /** Makes the column sortable; return the value to sort by (null sorts last). */
  sortValue?: (row: T) => string | number | null | undefined;
  width?: number | string;
  /** Hide this column under 720px. */
  hideOnMobile?: boolean;
  className?: string;
}

export type SortState = { key: string; dir: "asc" | "desc" };

/** Data table: sticky header on --bg-subtle, hairline rows, hover row, client-side sortable
 *  columns, mono numeric cells, rows as links, Skeleton rows while loading. */
export function Table<T>({
  columns, rows, rowKey, rowHref, onRowClick, loading, skeletonRows = 5, empty, sort: controlledSort,
  defaultSort, onSortChange, caption, className, dense, stickyHeader = true,
}: {
  columns: Column<T>[];
  rows: T[] | null | undefined;
  rowKey: (row: T) => string;
  /** Row as link: clicking (or Enter on a focused row) navigates here. */
  rowHref?: (row: T) => string | undefined;
  onRowClick?: (row: T) => void;
  /** Shows skeleton rows (also shown when rows is null/undefined). */
  loading?: boolean;
  skeletonRows?: number;
  /** Shown when rows is an empty array. */
  empty?: ReactNode;
  sort?: SortState | null;
  defaultSort?: SortState;
  onSortChange?: (s: SortState) => void;
  /** Accessible caption (visually hidden). */
  caption?: string;
  className?: string;
  dense?: boolean;
  stickyHeader?: boolean;
}) {
  const [localSort, setLocalSort] = useState<SortState | null>(defaultSort ?? null);
  const sort = controlledSort !== undefined ? controlledSort : localSort;
  const sorted = useMemo(() => {
    if (!rows || !sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    if (!col?.sortValue) return rows;
    const val = col.sortValue;
    const out = [...rows].sort((a, b) => {
      const x = val(a), y = val(b);
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
      return sort.dir === "asc" ? c : -c;
    });
    return out;
  }, [rows, sort, columns]);

  const toggle = (key: string) => {
    const next: SortState = sort?.key === key ? { key, dir: sort.dir === "asc" ? "desc" : "asc" } : { key, dir: "desc" };
    if (controlledSort === undefined) setLocalSort(next);
    onSortChange?.(next);
  };

  const activate = (row: T) => {
    if (onRowClick) onRowClick(row);
    const href = rowHref?.(row);
    if (href) window.location.hash = href.replace(/^#/, "");
  };
  const clickable = !!(rowHref || onRowClick);
  const showSkeleton = loading || rows == null;

  return (
    <div className={"ui-table-wrap" + (className ? ` ${className}` : "")}>
      <table className={"ui-table" + (dense ? " ui-table-dense" : "") + (stickyHeader ? " ui-table-sticky" : "")} aria-busy={showSkeleton || undefined}>
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr>
            {columns.map((c) => {
              const active = sort?.key === c.key;
              return (
                <th
                  key={c.key}
                  scope="col"
                  style={c.width != null ? { width: c.width } : undefined}
                  className={cx(c.numeric && "is-num", c.hideOnMobile && "ui-hide-mobile", c.className)}
                  aria-sort={c.sortValue ? (active ? (sort!.dir === "asc" ? "ascending" : "descending") : "none") : undefined}
                >
                  {c.sortValue ? (
                    <button type="button" className="ui-th-sort" onClick={() => toggle(c.key)}>
                      {c.header}
                      <Icon icon={active ? (sort!.dir === "asc" ? ArrowUp : ArrowDown) : ArrowUpDown} size={12} className={active ? "" : "ui-faint"} />
                    </button>
                  ) : c.header}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {showSkeleton
            ? Array.from({ length: skeletonRows }, (_, i) => (
                <tr key={`sk-${i}`} className="is-skeleton">
                  {columns.map((c, j) => (
                    <td key={c.key} className={cx(c.numeric && "is-num", c.hideOnMobile && "ui-hide-mobile")}>
                      <Skeleton width={c.numeric ? 48 : j === 0 ? "70%" : "50%"} style={c.numeric ? { marginLeft: "auto" } : undefined} />
                    </td>
                  ))}
                </tr>
              ))
            : sorted!.length === 0
              ? (
                <tr className="is-empty">
                  <td colSpan={columns.length}>{empty ?? <span className="ui-faint">Nothing to show.</span>}</td>
                </tr>
              )
              : sorted!.map((row, i) => (
                <tr
                  key={rowKey(row)}
                  className={clickable ? "is-clickable" : undefined}
                  tabIndex={clickable ? 0 : undefined}
                  data-href={rowHref?.(row)}
                  onClick={clickable ? (e: MouseEvent) => {
                    // Let real links/buttons inside the row handle their own clicks.
                    if ((e.target as Element).closest("a,button,input,select,textarea,label")) return;
                    activate(row);
                  } : undefined}
                  onKeyDown={clickable ? (e: KeyboardEvent) => {
                    if (e.key === "Enter" && e.target === e.currentTarget) { e.preventDefault(); activate(row); }
                  } : undefined}
                >
                  {columns.map((c) => (
                    <td key={c.key} className={cx(c.numeric && "is-num", c.mono && "ui-mono", c.hideOnMobile && "ui-hide-mobile", c.className)}>
                      {c.cell(row, i)}
                    </td>
                  ))}
                </tr>
              ))}
        </tbody>
      </table>
    </div>
  );
}

function cx(...parts: (string | false | null | undefined)[]) {
  const s = parts.filter(Boolean).join(" ");
  return s || undefined;
}
