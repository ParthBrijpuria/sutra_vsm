// Minimal unified-diff parser (git diff output) for the Diff tab.

export interface DiffLine { kind: "add" | "del" | "ctx"; text: string; oldNo?: number; newNo?: number }
export interface Hunk { header: string; lines: DiffLine[] }
export interface FileDiff { oldPath: string; newPath: string; hunks: Hunk[]; binary: boolean }

export function parseDiff(text: string): FileDiff[] {
  const files: FileDiff[] = [];
  let file: FileDiff | null = null;
  let hunk: Hunk | null = null;
  let o = 0, n = 0;
  for (const line of text.split("\n")) {
    if (line.startsWith("diff --git ")) {
      const m = /^diff --git a\/(.*) b\/(.*)$/.exec(line);
      file = { oldPath: m?.[1] ?? "", newPath: m?.[2] ?? "", hunks: [], binary: false };
      files.push(file);
      hunk = null;
    } else if (!file) {
      continue;
    } else if (line.startsWith("--- ")) {
      if (line === "--- /dev/null") file.oldPath = "/dev/null";
    } else if (line.startsWith("+++ ")) {
      if (line === "+++ /dev/null") file.newPath = "/dev/null";
    } else if (line.startsWith("Binary files") || line.startsWith("GIT binary patch")) {
      file.binary = true;
    } else if (line.startsWith("@@")) {
      const m = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
      o = Number(m?.[1] ?? 0); n = Number(m?.[2] ?? 0);
      hunk = { header: line, lines: [] };
      file.hunks.push(hunk);
    } else if (hunk) {
      if (line.startsWith("+")) hunk.lines.push({ kind: "add", text: line.slice(1), newNo: n++ });
      else if (line.startsWith("-")) hunk.lines.push({ kind: "del", text: line.slice(1), oldNo: o++ });
      else if (line.startsWith(" ")) hunk.lines.push({ kind: "ctx", text: line.slice(1), oldNo: o++, newNo: n++ });
    }
  }
  return files;
}

/** Side-by-side pairs: deletions line up against the additions that follow them. */
export function splitRows(h: Hunk): [DiffLine | null, DiffLine | null][] {
  const rows: [DiffLine | null, DiffLine | null][] = [];
  let i = 0;
  while (i < h.lines.length) {
    const l = h.lines[i];
    if (l.kind === "ctx") { rows.push([l, l]); i++; continue; }
    const dels: DiffLine[] = [], adds: DiffLine[] = [];
    while (i < h.lines.length && h.lines[i].kind === "del") dels.push(h.lines[i++]);
    while (i < h.lines.length && h.lines[i].kind === "add") adds.push(h.lines[i++]);
    for (let k = 0; k < Math.max(dels.length, adds.length); k++) rows.push([dels[k] ?? null, adds[k] ?? null]);
  }
  return rows;
}

export function diffStats(files: FileDiff[]) {
  let add = 0, del = 0;
  for (const f of files) for (const h of f.hunks) for (const l of h.lines) { if (l.kind === "add") add++; if (l.kind === "del") del++; }
  return { files: files.length, add, del };
}
