// Frontend smoke test: the whole app renders (server-side, no browser needed).
import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";
import { App, NAV } from "./App";

test("app shell renders the nav sections and keeps future stages hidden", () => {
  const html = renderToString(<App />);
  for (const label of ["Overview", "Runs", "Tasks", "Architecture", "New run"]) expect(html).toContain(label);
  // Future-stage sections stay listed in NAV but are not rendered until the kernel has them.
  expect(NAV.filter((n) => !n.enabled).map((n) => ("stage" in n ? n.stage : 0))).toEqual([6]);
  expect(html).not.toContain("Learning");
});
