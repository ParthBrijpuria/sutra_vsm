// Frontend smoke test: the whole app renders (server-side, no browser needed).
import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";
import { App, NAV } from "./App";

test("app shell renders nav with the future-stage sections", () => {
  const html = renderToString(<App />);
  for (const label of ["Runs", "Tasks", "Architecture", "Organization", "Health", "Learning", "New run"]) expect(html).toContain(label);
  expect(NAV.filter((n) => !n.enabled).map((n) => ("stage" in n ? n.stage : 0))).toEqual([3, 5, 6]);
});
