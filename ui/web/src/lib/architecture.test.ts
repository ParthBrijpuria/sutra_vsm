import { expect, test } from "vitest";
import { linkablePath, splitDoc, toUiLinks } from "./architecture";

test("splitDoc separates markdown and mermaid blocks in order", () => {
  const md = "# T\n\ntext\n\n```mermaid\nflowchart TD\n  a --> b\n```\n\nmore\n\n```python\nx = 1\n```\n";
  const s = splitDoc(md);
  expect(s.map((x) => x.kind)).toEqual(["md", "mermaid", "md"]);
  expect(s[1]).toEqual({ kind: "mermaid", code: "flowchart TD\n  a --> b\n" });
  expect(s[2].kind === "md" && s[2].text).toContain("```python"); // other code blocks stay markdown
});

test("toUiLinks points diagram links at the source viewer", () => {
  expect(toUiLinks('  click r href "../kernel/runner.py" "tip"')).toBe('  click r href "#/source/kernel/runner.py" "tip"');
  expect(toUiLinks("  link R: source @ ../kernel/runner.py")).toBe("  link R: source @ #/source/kernel/runner.py");
  expect(toUiLinks('click x href "https://example.com"')).toBe('click x href "https://example.com"');
});

test("linkablePath only links real-looking repo paths", () => {
  const top = new Set(["kernel", "tasks", "cli.py", "var"]);
  expect(linkablePath("kernel/runner.py", top)).toBe("kernel/runner.py");
  expect(linkablePath("tasks/", top)).toBe("tasks");
  expect(linkablePath("cli.py", top)).toBe("cli.py");
  expect(linkablePath("tasks/<id>/acceptance_tests", top)).toBeNull();
  expect(linkablePath("vsm run", top)).toBeNull();
  expect(linkablePath("%TEMP%\\vsm-runs", top)).toBeNull();
  expect(linkablePath("runner.py", top)).toBeNull();
});
