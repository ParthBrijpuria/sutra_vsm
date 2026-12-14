# `src/ui`: the v2 design system (part A)

Spec: `ui/DESIGN.md`. Live demo of every piece: `#/styleguide` (reachable from ⌘K).
Screenshots: `docs/screenshots/ui-v2/styleguide-{light,dark}.png`.

## Rules for parts B, C and D

- **Import from `src/ui`** (`import { Button, Table } from "../ui"`). Icons: `import { X } from "lucide-react"`, rendered as `<Icon icon={X} />` (16px, 1.5 stroke). No other icon sets.
- **Tokens only.** No raw hex in CSS or inline styles. Use `var(--fg)`, `var(--border)`, `var(--s-4)`, `var(--r-md)`, `var(--text-13)` and so on (see `tokens.css`). Extra tokens beyond DESIGN.md §1: `--accent-bg`, `--on-danger`, `--overlay`, `--skeleton`, `--skeleton-hi`, `--gutter`, `--content-max`, `--topbar-h`, `--h-sm`, `--h-md`, `--font-sans`, `--font-mono`, `--text-*`, `--weight-*`, `--focus-ring`, `--ease`, `--dur`.
- **Class prefixes.** `ui-` belongs to components, `sh-` to the shell, `rp-` to the run page shell and `sg-` to the style guide. Give your own files a prefix of their own (for example `ov-` Overview, `runs-`, `org-x-`, `tl-x-`) and keep the CSS file next to the component.
- **Don't reuse legacy v1 class names** in new markup. `styles.css` and `stage.css` style them globally: `.badge .dot .card .chip .grid .switch .seg .kv .stats .bar .page .page-head .empty .live .pulse .toggle .actions .options .primary .ghost .sm .danger .prose .code .label .muted .pass .fail .warn .error .add .del .workspace .run .run-content .run-page .unit-card .unit-view .org-* .reg-* .tl-bar .trow* .timeline .deliverable .output-row .composer* .flow-* .lane-* .load-* .call-*`, plus `st-<status>` and the element selectors `h1`/`h2`, `details summary`, `.actions kbd`. When you replace a v1 component, delete the legacy rules it alone used.
- Legacy CSS variables (`--panel --panel-2 --line --line-2 --text --muted --faint --st-* --mono`) are aliases of the tokens, set at the top of `styles.css`. New code uses the real token names.
- `:where(button, select, input, textarea)` gives bare v1 controls a look at zero specificity. Any class wins, so v2 components set every property they need.

## Pieces

| Area | Exports | File |
|---|---|---|
| Buttons | `Button` (variant primary/secondary/ghost/danger, size sm/md, `loading`, `icon`, `iconRight`, `kbd`, `href`), `IconButton` (required `label` = tooltip + aria-label, `badge`), `buttonClass()` | `Button.tsx` |
| Status | `Badge` (tone), `StatusBadge` (`status` → tone + plain label, `data-status`), `Dot` | `Badge.tsx` |
| Surfaces | `Card` (`href`, `title`, `padding={false}`), `Stat` | `Card.tsx` |
| Layout | `Page` (max 1200 + gutter, `wide`), `PageHeader`, `Section`, `KeyValue` | `Layout.tsx` |
| Feedback | `Callout` (info/ok/warn/err, `action`), `EmptyState` (`compact`), `Skeleton`, `SkeletonText`, `Loading` | `Feedback.tsx` |
| Data | `Table<T>` (columns with `numeric`/`mono`/`sortValue`/`hideOnMobile`, `rowHref`, `loading`, `empty`, `defaultSort`, controlled `sort`) | `Table.tsx` |
| Nav | `Tabs` (routed, `href` per tab, `count`, `trailing`), `Segmented` | `Tabs.tsx` |
| Forms | `Input`, `SearchInput` (`shortcut`), `Select`, `Textarea`, `Checkbox`, `Field` (`label`/`hint`/`error` on any input) | `Inputs.tsx` |
| Atoms | `Money`, `Duration`, `Tokens`, `Id` (copies + toast), `RelTime` (30s tick, exact time tooltip), `useNow(ms)`, `copyText()` | `Atoms.tsx` |
| Pure helpers | `statusTone`, `statusLabel`, `ALL_STATUSES`, `fmtCost/fmtDur/fmtNum` (from `components/common`), `fmtTokens`, `relTime`, `exactTime`, `isoTime`, `secondsBetween` | `format.ts` |
| Misc | `Meter`, `Tooltip`, `Kbd`, `Menu`/`MenuItem`/`MenuLabel`/`MenuSeparator`, `Dialog`, `Sheet`, `useFocusTrap`, `toast()`/`Toaster`, `CodeBlock`, `DiffView` (unified `diff` or `before`/`after`), `parseUnifiedDiff`, `TreeView`, `ErrorBoundary`, `Icon` | one file each |
| Theme | `useTheme()` → `{ pref, resolved }`, `setThemePref`, `cycleTheme` | `theme.ts` |
| Shell | `AppShell`, `TopBar`, `CommandPalette`, `ShortcutsSheet`, `useActiveRun`, `openCommandPalette()`, `onUnitStep(fn)`, `SHELL_EVENTS` | `shell/` |

Utilities: `.ui-mono`, `.ui-muted`, `.ui-faint`, `.ui-stat-grid` (a KPI row), `.ui-inline` (an inline cluster), `.ui-hide-mobile`, `.sr-only`.

## Routing (`src/lib/router.ts`)

- `useRoute()` returns `{ segments, query, route, hash }`. `route.name` is one of `overview | runs | run | tasks | architecture | source | styleguide | new | notfound`.
- `go(path, query?)`, `href(path, query?)`, `runHref(id, tab?, query?)`.
- `useQuery()` returns `[URLSearchParams, setQuery]`. `setQuery({ status: "done", q: null })` merges into the hash query; a null or empty value removes the key. It replaces the history entry by default, or pushes with `{ replace: false }`.
- Run tabs: `RUN_TABS`, `RUN_TAB_LABELS`, `resolveRunTab()`. The v1 tab `unit` maps to `overview`, and `canvas` maps to `timeline` plus `?view=canvas`.
- `useHash()` and `currentHash()` are kept for v1 code.

## Shell hooks

- **Keyboard:** global shortcuts ignore keys while you type in an input or while any `.ui-overlay` is open. ⌘K / Ctrl+K always works.
- **`[` and `]`** dispatch `vsm:unit-step` (`detail.delta` is -1 or 1). The unit inspector (part C) subscribes with `useEffect(() => onUnitStep((d) => …), [])`.
- **`1`–`7` and the palette's "Run tabs" group** come from `setActiveRun()`, which `src/run/RunPage.tsx` calls.
