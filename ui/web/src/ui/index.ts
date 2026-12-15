// Workbench v2 design system. Import everything from "src/ui" (DESIGN.md §2).
// CSS: tokens.css, base.css and components.css are imported once in src/main.tsx.
export { Button, IconButton, buttonClass, type ButtonProps, type ButtonVariant, type ButtonSize, type IconButtonProps } from "./Button";
export { Badge, StatusBadge, Dot } from "./Badge";
export { Card, Stat } from "./Card";
export { Section, PageHeader, Page, KeyValue, type KeyValueItem } from "./Layout";
export { Callout, EmptyState, Skeleton, SkeletonText, Loading, type CalloutTone } from "./Feedback";
export { Table, type Column, type SortState } from "./Table";
export { Tabs, Segmented, type TabItem, type SegmentedOption } from "./Tabs";
export { Input, SearchInput, Select, Textarea, Checkbox, Field } from "./Inputs";
export { Tooltip } from "./Tooltip";
export { Money, Duration, Tokens, Id, RelTime, useNow, copyText } from "./Atoms";
export { Meter } from "./Meter";
export { Toaster, toast, dismissToast, type ToastTone } from "./Toast";
export { Dialog, Sheet, useFocusTrap } from "./Dialog";
export { Menu, MenuItem, MenuLabel, MenuSeparator, type MenuTriggerProps } from "./Menu";
export { Kbd, IS_MAC, modKey } from "./Kbd";
export { CodeBlock, DiffView, parseUnifiedDiff, type DiffLine } from "./Code";
export { TreeView, type TreeNode } from "./TreeView";
export { Icon } from "./Icon";
export { STag, VsmGlyph } from "./STag";
export { ErrorBoundary } from "./ErrorBoundary";
export {
  statusTone, statusLabel, statusHint, ALL_STATUSES, fmtCost, fmtDur, fmtNum, fmtTokens, relTime, exactTime, isoTime, secondsBetween,
  type Tone,
} from "./format";
export { useTheme, setThemePref, cycleTheme, getTheme, type ThemePref, type ResolvedTheme } from "./theme";
// The command palette and shell live in ./shell (also re-exported here for convenience).
export { CommandPalette, AppShell, openCommandPalette, onUnitStep, useActiveRun } from "./shell";
