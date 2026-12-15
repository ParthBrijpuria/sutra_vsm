// VSM tab screenshots (one mode, part B1). Serves ui/web/dist with a mock /api over the fixtures
// in src/fixtures/v2 (and contract-sample/), launches its OWN headless Chromium and writes
// docs/screenshots/one-mode/vsm-*.png (light + dark), a zoom sequence and the measured zoom timing.
//
//   cd ui/web && npm run build
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core CHROME=/path/to/chrome.exe node scripts/vsm_screenshots.mjs
//
// playwright-core is not a dependency of the workbench: point PLAYWRIGHT_CORE at any install
// (e.g. `npm i playwright-core` in a scratch folder). It never touches port 8787 or an open browser.
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const web = resolve(here, "..");
const dist = join(web, "dist");
const out = resolve(web, "../../docs/screenshots/one-mode");
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "playwright-core");

// --- fixtures by run id ---------------------------------------------------------------------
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

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json" };
const server = createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  const p = url.pathname;
  const json = (body, code = 200) => { res.writeHead(code, { "content-type": "application/json" }); res.end(typeof body === "string" ? body : JSON.stringify(body)); };
  if (p === "/api/runs") return json(v2("runs.json"));
  if (p === "/api/meta") return json(v2("meta.json"));
  if (p === "/api/tasks") return json(v2("tasks.json"));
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
console.log("serving", base, "runs:", [...runs.keys()].map((k) => k.slice(0, 8)).join(" "));

mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME || undefined });
const shots = [];
const timing = [];

async function page(theme) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1, colorScheme: theme });
  await ctx.addInitScript((t) => { localStorage.setItem("vsm-theme", t); }, theme);
  const pg = await ctx.newPage();
  pg.on("pageerror", (e) => console.error("page error:", e.message));
  return pg;
}

async function open(pg, run, query = "") {
  await pg.goto(`${base}/#/runs/${run}/vsm${query}`);
  await pg.waitForSelector('[data-testid="vsm-tab"] .vsm-level', { timeout: 20000 });
  await pg.waitForTimeout(500);
}

async function shot(pg, name, fullPage = true) {
  const path = join(out, name);
  await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.waitForTimeout(100);
  await pg.screenshot({ path, fullPage });
  shots.push(path);
}

const U830 = "830da318-3b64-46d5-8c35-4e5d02c02f89";
const U62 = "62fd9a8d-53ca-4c53-a18c-33032b55b31a";
const LIVE = "4c54ba5d-9f11-4c75-bce6-bf1705913d5a";
const PROMOTE = "8fe92c00-27aa-4358-87bf-6caf894a8dc7";
const CONTRACT = [...runs.keys()].find((k) => runs.get(k).header?.contract_sample);

for (const theme of ["light", "dark"]) {
  const pg = await page(theme);
  await open(pg, U830);
  await shot(pg, `vsm-830da318-level1-${theme}.png`);
  await open(pg, U830, "?unit=u-830da318.c2");
  await shot(pg, `vsm-830da318-level2-c2-${theme}.png`);
  await open(pg, U62);
  await shot(pg, `vsm-62fd9a8d-level1-${theme}.png`);
  // replay mid-run: step back to the moment the alarm was raised
  await open(pg, U62);
  const K = Number((await pg.textContent(".vsm-step")).match(/of (\d+)/)[1]);
  const target = Math.round(K * 0.55);
  for (let i = K; i > target; i--) await pg.click("button:has-text('Previous')");
  await pg.waitForTimeout(400);
  await shot(pg, `vsm-62fd9a8d-replay-mid-${theme}.png`);
  // the one live one-mode run (root worked itself) and the fake-engine mid-work promote recording
  await open(pg, LIVE);
  await shot(pg, `vsm-live-4c54ba5d-level1-${theme}.png`);
  await open(pg, PROMOTE);
  await shot(pg, `vsm-fake-promote-level1-${theme}.png`);
  await open(pg, PROMOTE, "?unit=u-8fe92c00.t1");
  await shot(pg, `vsm-fake-promote-level2-t1-${theme}.png`);
  if (CONTRACT) {
    await open(pg, CONTRACT, "?unit=u-830da318.c2");
    await shot(pg, `vsm-contract-sample-c2-${theme}.png`);
    // hover + side sheet
    await open(pg, CONTRACT);
    await pg.hover('[aria-label="S3 control"]');
    await pg.waitForTimeout(200);
    await shot(pg, `vsm-contract-sample-hover-${theme}.png`);
    await pg.click('[aria-label="S5 identity"]');
    await pg.waitForSelector(".vsm-sheet");
    await pg.waitForTimeout(300);
    await shot(pg, `vsm-contract-sample-sheet-${theme}.png`, false); // the sheet overlay is viewport-sized
  }
  await pg.context().close();
}

// --- the zoom sequence: frames during the animation + measured timing -----------------------
{
  const pg = await page("light");
  await open(pg, U830);
  const circle = '.vsm-s1[data-key="u-830da318.c2"]';
  await pg.click(circle);
  // Frames: the same animation slowed to 3 s (window.__vsmZoomMs) so 6 screenshots land inside it.
  const frames = [];
  const box = await pg.locator(".vsm-canvas").boundingBox();
  const clip = { x: box.x, y: box.y, width: box.width, height: box.height };
  await pg.evaluate(() => { window.__vsmZoomMs = 3000; });
  frames.push(await pg.screenshot({ clip }));
  await pg.click("button:has-text('Zoom in')");
  for (let i = 0; i < 5; i++) { await pg.waitForTimeout(480); frames.push(await pg.screenshot({ clip })); }
  await pg.waitForTimeout(800);
  frames.push(await pg.screenshot({ clip }));
  await pg.evaluate(() => { delete window.__vsmZoomMs; window.__vsmZoomStats = []; });
  frames.forEach((buf, i) => { const p = join(out, `vsm-zoom-${String(i + 1).padStart(2, "0")}.png`); writeFileSync(p, buf); shots.push(p); });
  // timing without screenshot overhead: zoom in and out a few times
  for (let i = 0; i < 3; i++) {
    await pg.click("button:has-text('Zoom out')"); await pg.waitForTimeout(600);
    await pg.click(circle); await pg.click("button:has-text('Zoom in')"); await pg.waitForTimeout(600);
  }
  timing.push(...(await pg.evaluate(() => window.__vsmZoomStats ?? [])));
  await pg.context().close();
}

await browser.close();
server.close();
const report = { shots: shots.map((s) => s.replace(resolve(web, "../.."), "").replace(/\\/g, "/")), zoom: timing };
writeFileSync(join(out, "vsm-zoom-timing.json"), JSON.stringify(report, null, 1));
console.log(JSON.stringify(report, null, 1));
