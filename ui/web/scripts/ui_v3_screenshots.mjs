// UI v3 screenshots: every page in dark and light, into docs/screenshots/ui-v3/.
// Serves ui/web/dist with a mock /api over the recorded fixtures in src/fixtures/v2 (the same mock as
// vsm_screenshots.mjs), launches its OWN headless Chromium, never touches :8787 or an open browser.
//
//   cd ui/web && npm run build
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core CHROME=/path/to/chrome.exe node scripts/ui_v3_screenshots.mjs [name-filter]
//
// playwright-core is not a dependency of the workbench: point PLAYWRIGHT_CORE at any install.
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import { dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const web = resolve(here, "..");
const dist = resolve(web, process.env.DIST || "dist"); // DIST=dist-v3 keeps the served dist/ untouched
const out = resolve(web, "../../docs/screenshots/ui-v3");
const filter = process.argv[2] ?? "";
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "playwright-core");

const runs = new Map();
for (const dir of [join(web, "src/fixtures/v2"), join(web, "src/fixtures/v2/contract-sample")]) {
  for (const f of readdirSync(dir)) {
    if (!f.endsWith(".json")) continue;
    try {
      const j = JSON.parse(readFileSync(join(dir, f), "utf-8"));
      if (j && j.run_id && Array.isArray(j.events)) runs.set(j.run_id, j);
    } catch { /* not a run */ }
  }
}
const v2 = (f) => readFileSync(join(web, "src/fixtures/v2", f), "utf-8");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".woff": "font/woff", ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json" };

const server = createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  const p = url.pathname;
  const json = (body, code = 200) => { res.writeHead(code, { "content-type": "application/json" }); res.end(typeof body === "string" ? body : JSON.stringify(body)); };
  if (p === "/api/runs") return json(v2("runs.json"));
  if (p === "/api/meta") return json(v2("meta.json"));
  if (p === "/api/tasks") return json(v2("tasks.json"));
  if (p === "/api/architecture") return json({ path: "docs/architecture.md", markdown: readFileSync(resolve(web, "../../docs/architecture.md"), "utf-8") });
  let m = /^\/api\/runs\/([^/]+)\/stream$/.exec(p);
  if (m) { res.writeHead(200, { "content-type": "text/event-stream" }); res.end("event: end\ndata: {}\n\n"); return; }
  m = /^\/api\/runs\/([^/]+)\/deliverable$/.exec(p);
  if (m) return json({ available: false, kind: null, entry: null, url: null, zip_url: "", files: [] });
  m = /^\/api\/runs\/([^/]+)$/.exec(p);
  if (m) return runs.has(m[1]) ? json(runs.get(m[1])) : json({ detail: "not found" }, 404);
  if (p.startsWith("/api/")) return json({ detail: "not mocked" }, 404);
  const file = join(dist, p === "/" ? "index.html" : p);
  if (!file.startsWith(dist) || !existsSync(file)) { res.writeHead(200, { "content-type": "text/html" }); res.end(readFileSync(join(dist, "index.html"))); return; }
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const port = server.address().port;
if (port === 8787) throw new Error("refusing port 8787");
const base = `http://127.0.0.1:${port}`;

const U830 = "830da318-3b64-46d5-8c35-4e5d02c02f89";
const LIVE = "4c54ba5d-9f11-4c75-bce6-bf1705913d5a";

// name → hash route (+ optional action before the shot)
const PAGES = [
  ["styleguide", "#/styleguide"],
  ["overview", "#/"],
  ["runs", "#/runs"],
  ["tasks", "#/tasks"],
  ["architecture", "#/architecture"],
  ["new-run", "#/new"],
  ["palette", "#/", async (pg) => { await pg.keyboard.press("Control+K"); await pg.waitForTimeout(300); }],
  ["run-830-overview", `#/runs/${U830}/overview`],
  ["run-830-vsm", `#/runs/${U830}/vsm`],
  ["run-830-organisation", `#/runs/${U830}/organisation`],
  ["run-830-timeline", `#/runs/${U830}/timeline`],
  ["run-830-timeline-canvas", `#/runs/${U830}/timeline?view=canvas`],
  ["run-830-decisions", `#/runs/${U830}/decisions`],
  ["run-830-regulation", `#/runs/${U830}/regulation`],
  ["run-830-deliverable", `#/runs/${U830}/deliverable`],
  ["run-830-raw", `#/runs/${U830}/raw`],
  ["run-live-overview", `#/runs/${LIVE}/overview`],
].filter(([n]) => n.includes(filter));

mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME || undefined });
const errors = [];
for (const theme of ["dark", "light"]) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 960 }, deviceScaleFactor: 1, colorScheme: theme, });
  await ctx.addInitScript((t) => { localStorage.setItem("vsm-theme", t); }, theme);
  const pg = await ctx.newPage();
  pg.on("pageerror", (e) => errors.push(`${theme}: ${e.message}`));
  pg.on("console", (m) => { if (m.type() === "error" && !/404|not mocked/.test(m.text())) errors.push(`${theme} console: ${m.text()}`); });
  for (const [name, hash, act] of PAGES) {
    await pg.goto(`${base}/${hash}`);
    await pg.waitForLoadState("networkidle");
    await pg.waitForTimeout(700);
    if (act) await act(pg);
    const path = join(out, `${name}-${theme}.png`);
    await pg.screenshot({ path, fullPage: !act && !name.startsWith("new") });
    console.log("shot", path.replace(resolve(web, "../.."), ""));
    if (act) { await pg.keyboard.press("Escape"); await pg.waitForTimeout(150); } // hash routes don't reload: close the palette
  }
  await ctx.close();
}
await browser.close();
server.close();
if (errors.length) { console.error("errors:\n" + errors.join("\n")); process.exitCode = 1; }
