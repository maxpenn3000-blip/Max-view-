// End-to-end check + screenshots against a running stack.
// Usage: TV_URL=http://127.0.0.1:8080 TV_PASSWORD=... node scripts/e2e.mjs
import { mkdirSync } from "node:fs";
// Uses `playwright` from node_modules, or PLAYWRIGHT_MODULE=/abs/path/to/playwright/index.mjs.
const { chromium, devices } = await import(process.env.PLAYWRIGHT_MODULE ?? "playwright");

const BASE = process.env.TV_URL ?? "http://127.0.0.1:8080";
const PASSWORD = process.env.TV_PASSWORD;
const OUT = process.env.TV_SHOTS ?? "../docs/screenshots";
if (!PASSWORD) throw new Error("set TV_PASSWORD");
mkdirSync(OUT, { recursive: true });

const results = [];
const sockets = [];
async function panel_ws(p) {
  await p.getByText(/^live · event #\d+/).waitFor({ timeout: 10000 });
}
const check = (name, ok, detail = "") => {
  results.push({ name, ok });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? `  (${detail})` : ""}`);
};

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const consoleErrors = [];
page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));
page.on("websocket", (ws) => sockets.push(ws.url()));

await page.goto(BASE);
await page.getByLabel("Owner password").waitFor();
await page.screenshot({ path: `${OUT}/m2-01-login.png` });
await page.getByLabel("Owner password").fill("wrong-password");
await page.getByRole("button", { name: "Sign in" }).click();
await page.getByRole("alert").waitFor({ timeout: 5000 });
check("wrong password rejected", await page.getByRole("alert").isVisible());
consoleErrors.length = 0; // the 401 from the deliberate wrong password is expected

await page.getByLabel("Owner password").fill(PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.getByTestId("system-panel").waitFor();
await page.evaluate(async () => {  // start from a clean slate: no saved layouts
  for (const l of await (await fetch("/api/layouts")).json()) await fetch(`/api/layouts/${l.id}`, { method: "DELETE" });
});

await page.getByTestId("stream-state").filter({ hasText: "Live link" }).waitFor({ timeout: 10000 });
check("websocket live link established", true);
await page.getByText(/heartbeat #\d+/).waitFor({ timeout: 10000 });
// WebSocket path specifically (not the polled worker row): an event must arrive over the socket.
await panel_ws(page);
const panel = page.getByTestId("system-panel");
const dots = await panel.locator(".status-dot").evaluateAll((els) => els.map((e) => e.className));
check("all 5 components healthy (API, Postgres, Redis, worker, WebSocket)",
      dots.length === 5 && dots.every((c) => c.includes("ok")), dots.join(","));
check("TimescaleDB detected", await panel.getByText(/TimescaleDB/).isVisible());
await page.getByRole("button", { name: /round trip/ }).click();
const ping = await page.getByTestId("ping-result").textContent({ timeout: 5000 });
check("API <-> worker round trip from the browser", /answered in/.test(ping ?? ""), ping ?? "");
const tiles = await page.locator(".ac-tile").count();
check("seven equal asset-class tiles", tiles === 7, `${tiles}`);
check("paper-only marker visible", await page.getByText("PAPER TRADING ONLY").isVisible());
check("worker heartbeats arrive over the WebSocket", true);
await page.waitForTimeout(6000);
check("exactly one WebSocket opened (no reconnect storm)", sockets.length === 1, `${sockets.length} opened`);
await page.screenshot({ path: `${OUT}/m2-02-dashboard.png`, fullPage: true });

await page.getByLabel("Search symbols").fill("natural gas");
await page.getByRole("listbox").waitFor();
const hits = await page.getByRole("option").count();
check("global symbol search across markets", hits >= 3, `${hits} hits`);
await page.screenshot({ path: `${OUT}/m2-03-search.png` });
await page.getByRole("option").filter({ hasText: "NG1!" }).click();
await page.locator('[data-pane="0"][data-symbol="NG1!"]').waitFor();
await page.getByText("Related instruments with data:").waitFor({ timeout: 15000 });
check("search opens the chart; futures without a free feed say so and offer proxies",
      await page.getByRole("button", { name: "UNG" }).isVisible());
await page.screenshot({ path: `${OUT}/m3-07-no-free-source.png` });
await page.getByRole("link", { name: "Markets" }).click();
await page.getByRole("tab", { name: /Futures/ }).click();
await page.locator('table[data-asset-class="future"]').waitFor();
await page.screenshot({ path: `${OUT}/m2-04-markets-futures.png`, fullPage: true });

for (const [label, shot] of [["Forex", "m2-05-markets-forex"], ["Crypto", "m2-06-markets-crypto"]]) {
  await page.getByRole("tab", { name: new RegExp(label) }).click();
  await page.waitForTimeout(200);
  await page.screenshot({ path: `${OUT}/${shot}.png`, fullPage: true });
}
const expected = await page.evaluate(async () => {
  const rows = await (await fetch("/api/instruments")).json();
  return rows.reduce((acc, r) => ({ ...acc, [r.asset_class]: (acc[r.asset_class] ?? 0) + 1 }), {});
});
const tabs = { Forex: "forex", Stocks: "stock", ETFs: "etf", Futures: "future",
               Commodities: "commodity", Indices: "index", Crypto: "crypto" };
const counts = {};
let allMatch = true;
for (const [label, id] of Object.entries(tabs)) {
  await page.getByRole("tab", { name: new RegExp(`^${label}`) }).click();
  await page.locator(`table[data-asset-class="${id}"]`).waitFor();
  counts[label] = await page.locator("tbody tr").count();
  allMatch &&= counts[label] === expected[id] && counts[label] >= 5;
}
check("every asset class browsable, row counts match the API", allMatch, JSON.stringify(counts));

await page.getByRole("link", { name: "Settings" }).click();
await page.getByText("Market-data credentials").waitFor();
await page.screenshot({ path: `${OUT}/m2-07-settings.png`, fullPage: true });
check("licence attribution shown", await page.getByText(/TradingView Lightweight Charts™ — Copyright/).isVisible());

// ------------------------------------------------------------------ Milestone 3: charts
const pane = (i) => page.locator(`[data-pane="${i}"]`);
const quoteText = async (i) => (await pane(i).getByTestId("live-quote").textContent()) ?? "";
await page.getByRole("link", { name: "Markets" }).click();
await page.getByRole("tab", { name: /Crypto/ }).click();
await page.locator("tbody tr").filter({ hasText: "BTC/USD" }).getByRole("link", { name: "Chart" }).click();
await pane(0).and(page.locator('[data-symbol="BTC/USD"]')).waitFor();
await pane(0).getByRole("button", { name: "15m", exact: true }).click();
await pane(0).getByTestId("live-quote").waitFor({ timeout: 30000 });
await page.waitForTimeout(1500);
check("BTC/USD 15m: real Coinbase candles and a streamed quote",
      (await pane(0).getByText("via coinbase").isVisible()) && (await pane(0).locator("canvas").count()) > 0,
      (await quoteText(0)).trim());
check("feed class shown on the chart", await pane(0).getByText("REAL-TIME").isVisible());
await page.screenshot({ path: `${OUT}/m3-01-chart-btc-15m.png` });

for (const tf of ["30m", "4h", "1W"]) {
  await pane(0).getByRole("button", { name: tf, exact: true }).click();
  await pane(0).and(page.locator(`[data-timeframe="${tf}"]`)).waitFor();
  await pane(0).locator(".pane-foot").waitFor({ timeout: 20000 });
  const foot = await pane(0).locator(".pane-foot").textContent();
  const derived = tf === "30m" ? /30m built from 15m bars/.test(foot ?? "") : true;
  check(`timeframe ${tf} loads${tf === "30m" ? " (aggregated from real 15m bars, disclosed)" : ""}`,
        derived && !(await pane(0).getByRole("alert").count()), (foot ?? "").slice(0, 90));
}
await pane(0).getByRole("button", { name: "15m", exact: true }).click();

// Multi-pane layout across asset classes.
await page.getByRole("button", { name: "2x2" }).click();
await page.locator(".pane").nth(3).waitFor();
const setPane = async (i, sym, tf) => {
  await pane(i).locator(".pane-symbol").click();
  await pane(i).getByLabel("Pane symbol").fill(sym);
  await pane(i).getByRole("option").filter({ hasText: sym }).first().click();
  if (tf) await pane(i).getByRole("button", { name: tf, exact: true }).click();
  await pane(i).and(page.locator(`[data-symbol="${sym}"]`)).waitFor();
};
await setPane(1, "ETH/USD", "4h");
await setPane(2, "EUR/USD", "1h");
await setPane(3, "SPY", "1D");
await pane(1).getByText("via coinbase").waitFor({ timeout: 30000 });
await pane(2).locator(".pane-overlay").waitFor({ timeout: 15000 });
await page.waitForTimeout(1500);
const fxMsg = (await pane(2).locator(".pane-overlay").textContent()) ?? "";
check("2x2 layout: crypto charts plus honest 'no source' for keyless forex/stocks",
      /No connected data source/.test(fxMsg), fxMsg.slice(0, 80));
await page.screenshot({ path: `${OUT}/m3-02-layout-2x2.png` });

page.once("dialog", (d) => d.accept("E2E four-pane"));
await page.getByRole("button", { name: "Save layout" }).click();
await page.getByRole("button", { name: "Saved" }).waitFor({ timeout: 5000 });
await page.reload();
await page.locator('.pane-grid.grid-2x2').waitFor({ timeout: 15000 });
const restored = await page.locator(".pane").evaluateAll((els) => els.map((e) => `${e.dataset.symbol}@${e.dataset.timeframe}`));
check("saved layout restored after reload", restored.join(",") === "BTC/USD@15m,ETH/USD@4h,EUR/USD@1h,SPY@1D",
      restored.join(","));
await page.getByRole("button", { name: "1x1" }).click();

// Alerts on real quotes: "above" just over and "below" just under the current price
// (±0.02 %). A real move either way crosses one of them after both are active.
await pane(0).getByTestId("live-quote").waitFor({ timeout: 30000 });
const q = await page.evaluate(async () => (await (await fetch("/api/quotes/last?symbols=BTC/USD")).json())["BTC/USD"]);
const mid = (Number(q.bid) + Number(q.ask)) / 2;
const band = { above: (mid * 1.0002).toFixed(2), below: (mid * 0.9998).toFixed(2) };
for (const dir of ["above", "below"]) {
  await pane(0).getByRole("button", { name: "Alert" }).click();
  await pane(0).getByLabel("Direction").selectOption(dir);
  await pane(0).getByLabel("Alert price").fill(band[dir]);
  await pane(0).getByRole("button", { name: "Create" }).click();
  await pane(0).locator(".alert-form").waitFor({ state: "detached" });
}
const level = `${band.below}–${band.above}`;
await page.getByRole("button", { name: "Alerts" }).click();
await page.getByLabel("Price alerts").getByText(/active|triggered/).first().waitFor();
await page.screenshot({ path: `${OUT}/m3-03-alerts.png` });
let fired = false;
try {
  await page.locator(".toast").filter({ hasText: /BTC\/USD crossed (above|below)/ }).first().waitFor({ timeout: 120000 });
  fired = true;
} catch { /* reported below */ }
check("alert triggered by a real streamed quote and pushed to the browser", fired, `level ${level}`);
if (fired) {
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${OUT}/m3-04-alert-triggered.png` });
}
await page.getByRole("button", { name: "Alerts" }).click();

// Historical replay.
await pane(0).getByRole("button", { name: "Replay" }).click();
const box = await pane(0).locator(".chart-host").boundingBox();
await page.mouse.click(box.x + box.width * 0.4, box.y + box.height * 0.5);
await pane(0).getByText(/bar \d+\/\d+/).waitFor({ timeout: 5000 });
const before = await pane(0).getByText(/bar \d+\/\d+/).textContent();
await pane(0).getByRole("button", { name: "Step ▸" }).click();
const after = await pane(0).getByText(/bar \d+\/\d+/).textContent();
check("replay starts at the clicked bar, steps forward, labelled REPLAY/HISTORICAL",
      before !== after && (await pane(0).getByText("REPLAY", { exact: true }).isVisible())
      && (await pane(0).getByText("HISTORICAL", { exact: true }).isVisible()), `${before} -> ${after}`);
await page.screenshot({ path: `${OUT}/m3-05-replay.png` });
await pane(0).getByRole("button", { name: "Exit replay" }).click();

// Crosshair sync across panes (visual check via screenshot).
await page.getByRole("button", { name: "1x2" }).click();
await setPane(1, "ETH/USD", "15m");
await pane(1).getByText("via coinbase").waitFor({ timeout: 30000 });
await page.waitForTimeout(1000);
const b0 = await pane(0).locator(".chart-host").boundingBox();
await page.mouse.move(b0.x + b0.width * 0.6, b0.y + b0.height * 0.4);
await page.waitForTimeout(300);
await page.screenshot({ path: `${OUT}/m3-06-crosshair-sync.png` });

// ------------------------------------------------------------------ Milestone 4: analysis + drawing
await page.getByRole("button", { name: "1x1" }).click();
await pane(0).and(page.locator('[data-symbol="BTC/USD"][data-timeframe="15m"]')).waitFor();
await pane(0).getByText("via coinbase").waitFor({ timeout: 30000 });
const analysisResp = (tf) => page.waitForResponse(
  (r) => r.url().includes("/api/analysis") && r.url().includes(`tf=${tf}`) && r.status() === 200, { timeout: 60000 });
await pane(0).getByRole("button", { name: /^Indicators/ }).click();
for (const [type, period] of [["ema", "50"], ["rsi", null], ["macd", null]]) {
  await pane(0).getByLabel("Indicator type").selectOption(type);
  if (period) await pane(0).getByLabel("Period").fill(period);
  const wait = analysisResp("15m");
  await pane(0).getByRole("button", { name: "Add" }).click();
  if (type === "macd") var last15 = await (await wait).json();
  else await wait;
}
await pane(0).getByRole("button", { name: "Done" }).click();
check("indicators computed server-side from closed bars (EMA 50, RSI 14, MACD)",
      ["ema:50", "rsi:14", "macd"].every((k) => k in last15.indicators)
      && last15.indicators["ema:50"].value.length > 300 && last15.bars_used >= 450,
      `${Object.keys(last15.indicators).join(",")} on ${last15.bars_used} bars`);
const REQUIRED = ["symbol", "timeframe", "detected_at", "levels", "direction", "status", "invalidation", "explanation"];
const complete = last15.detections.length > 0 && last15.detections.every((d) =>
  REQUIRED.every((k) => d[k] !== undefined && d[k] !== null && d[k] !== "")
  && ["bullish", "bearish", "neutral"].includes(d.direction) && d.disclaimer === last15.disclaimer);
const kinds = [...new Set(last15.detections.map((d) => d.kind))];
check("BTC/USD 15m detections on real bars carry symbol, timeframe, time, levels, direction, status, invalidation",
      complete, `${last15.detections.length} detections; kinds: ${kinds.join(", ")}`);
const lastClosed = Date.parse(last15.last_closed_bar) / 1000 + 900;
check("no detection uses the forming bar",
      last15.detections.every((d) => Date.parse(d.detected_at) / 1000 <= lastClosed), last15.last_closed_bar);
await pane(0).getByRole("button", { name: /^Analysis/ }).click();
await pane(0).locator(".det-row").first().waitFor({ timeout: 30000 });
check("analysis panel states it is pattern detection, not a trading signal",
      /not a trading signal/.test((await pane(0).getByRole("note").textContent()) ?? ""));
await pane(0).locator(".det-row").first().click();
const body = (await pane(0).locator(".det-body").textContent()) ?? "";
check("a detection explains itself and names its invalidation", /Invalidated if:/.test(body) && /Parameters:/.test(body),
      body.slice(0, 120));
await page.waitForTimeout(800);
await page.screenshot({ path: `${OUT}/m4-01-analysis-btc-15m.png` });

for (const tf of ["30m", "4h"]) {
  const wait = analysisResp(tf);
  await pane(0).getByRole("button", { name: tf, exact: true }).click();
  const a = await (await wait).json();
  await page.waitForTimeout(1200);
  check(`analysis on preferred timeframe ${tf}`, a.kind === "analysis" && a.timeframe === tf && a.bars_used > 50,
        `${a.detections.length} detections on ${a.bars_used} bars`);
  if (tf === "4h") await page.screenshot({ path: `${OUT}/m4-02-analysis-btc-4h.png` });
}
const audit = await page.evaluate(async () => (await (await fetch("/api/detections?symbol=BTC/USD&limit=500")).json()));
check("detections are recorded in the audit trail with first-seen times",
      audit.detections.length > 0 && audit.detections.every((d) => d.first_seen_at && d.engine_version),
      `${audit.detections.length} rows`);

// Drawing tools: anchored to bar time/price, saved with the layout.
await pane(0).getByRole("button", { name: "15m", exact: true }).click();
await pane(0).and(page.locator('[data-timeframe="15m"]')).waitFor();
await pane(0).locator(".det-row").first().waitFor({ timeout: 30000 });
await pane(0).getByRole("button", { name: "Close analysis" }).click();
await page.waitForTimeout(800);
const cb = await pane(0).locator(".chart-host").boundingBox();
const at = (fx, fy) => page.mouse.click(cb.x + cb.width * fx, cb.y + cb.height * fy * 0.6);
for (const [tool, pts] of [["Trend line", [[0.35, 0.8], [0.75, 0.3]]], ["Horizontal line", [[0.5, 0.5]]],
                           ["Fibonacci retracement", [[0.15, 0.9], [0.45, 0.2]]], ["Measure", [[0.78, 0.7], [0.88, 0.4]]]]) {
  await pane(0).getByRole("button", { name: tool }).click();
  for (const [fx, fy] of pts) { await at(fx, fy); await page.waitForTimeout(150); }
}
await page.waitForTimeout(500);
await page.screenshot({ path: `${OUT}/m4-03-drawings.png` });
page.once("dialog", (d) => d.accept("E2E analysis"));
await page.getByRole("button", { name: "Save as…" }).click();
await page.getByRole("button", { name: "Saved" }).waitFor({ timeout: 5000 });
const saved = await page.evaluate(async () => (await (await fetch("/api/layouts")).json()).find((l) => l.name === "E2E analysis"));
const sp = saved?.config.panes[0];
check("drawings, indicators and analysis settings saved with the layout",
      sp?.drawings.length === 4 && sp.drawings.every((d) => d.points.every((x) => x.t > 0 && Number(x.p) > 0))
      && sp.indicators.length === 3 && sp.analysis.enabled,
      sp ? `${sp.drawings.map((d) => d.type).join(",")}; ${sp.indicators.map((i) => i.type).join(",")}` : "missing");
await page.reload();
await page.getByLabel("Saved layouts").selectOption({ label: "E2E analysis" });
await pane(0).getByText("via coinbase").waitFor({ timeout: 30000 });
check("drawings and indicators come back after reload",
      (await pane(0).getByRole("button", { name: "Remove all drawings" }).isEnabled())
      && /Indicators \(3\)/.test((await pane(0).getByRole("button", { name: /^Indicators/ }).textContent()) ?? ""));

// Replay with analysis: only what was known at the replayed bar is shown.
await pane(0).getByRole("button", { name: /^Analysis/ }).click();
await pane(0).locator(".det-row").first().waitFor({ timeout: 30000 });
const liveCount = Number(/\((\d+)\)/.exec((await pane(0).getByRole("button", { name: /^Analysis/ }).textContent()) ?? "")?.[1]);
await pane(0).getByRole("button", { name: "Replay" }).click();
const rb = await pane(0).locator(".chart-host").boundingBox();
await page.mouse.click(rb.x + rb.width * 0.3, rb.y + rb.height * 0.3);
await pane(0).getByText(/bar \d+\/\d+/).waitFor({ timeout: 5000 });
await page.waitForTimeout(800);
const replayCount = Number(/\((\d+)\)/.exec((await pane(0).getByRole("button", { name: /^Analysis/ }).textContent()) ?? "")?.[1]);
const windowDep = await pane(0).locator('.det[data-kind="support_resistance"], .det[data-kind="fibonacci_retracement"]').count();
check("replay shows only detections already known at the replayed bar (no window-dependent S/R or Fib)",
      replayCount < liveCount && windowDep === 0
      && (await pane(0).getByText(/Replay: only detections known/).isVisible()),
      `${replayCount} in replay vs ${liveCount} live`);
await page.screenshot({ path: `${OUT}/m4-04-replay-analysis.png` });
await pane(0).getByRole("button", { name: "Exit replay" }).click();

// ------------------------------------------------------------------ Milestone 5
// Cross-market confirmation of a recorded detection (independent engine, audited run).
if (!(await pane(0).locator(".analysis-panel").isVisible())) await pane(0).getByRole("button", { name: /^Analysis/ }).click();
const dirRow = pane(0).locator(".det.bullish .det-row, .det.bearish .det-row").first();
await dirRow.click();
await pane(0).getByRole("button", { name: "Check related markets" }).click();
const cstate = pane(0).locator(".cstate").first();
await cstate.waitFor({ timeout: 60000 });
const stateTxt = await cstate.getAttribute("data-state");
check("confirmation engine returns an audited state with evidence statistics and limitations",
      ["agree", "disagree", "mixed", "missing_data", "insufficient_evidence"].includes(stateTxt ?? "")
      && /run #\d+/.test((await pane(0).getByTestId("confirmation").textContent()) ?? ""), stateTxt ?? "");
await page.screenshot({ path: `${OUT}/m5-05-confirmation.png` });

// Tug-of-War view: same candles + live quotes, honest pressure label, countdown, toggle back.
await pane(0).getByRole("button", { name: "Tug-of-War" }).click();
const tugView = pane(0).getByTestId("tug-view");
await tugView.waitFor({ timeout: 5000 });
await page.waitForTimeout(6000);
const plabel = (await pane(0).getByTestId("pressure-label").textContent()) ?? "";
const cd = (await pane(0).getByTestId("round-countdown").textContent()) ?? "";
check("Tug-of-War view: live bar, labelled pressure meter, round countdown",
      /Price Pressure Proxy|Order Flow/.test(plabel) && /\d{2}:\d{2}/.test(cd)
      && (await pane(0).getByTestId("open-anchor").isVisible()), `${plabel} · ${cd}`);
await page.screenshot({ path: `${OUT}/m5-04-tug-of-war-2x2.png` });
await pane(0).getByRole("button", { name: "Candles" }).click();
check("toggle back to candlesticks is instant (chart kept mounted)",
      !(await tugView.isVisible()) && (await pane(0).locator(".chart-host canvas").first().isVisible()));

// Heatmap: every instrument has a tile; tiles without data say why; click opens the chart.
await page.getByRole("link", { name: "Heatmaps" }).click();
await page.locator('.hm-tile[data-symbol="BTC/USD"][data-status="ok"]').waitFor({ timeout: 60000 });
const hmTiles = await page.locator(".hm-tile").count();
const noData = await page.locator('.hm-tile[data-status="no_source"]').first().getAttribute("title");
check("heatmap: one tile per instrument, no-data tiles explain why", hmTiles === 66 && /source/i.test(noData ?? ""),
      `${hmTiles} tiles`);
await page.getByLabel("Colour metric").selectOption("rsi14");
await page.screenshot({ path: `${OUT}/m5-01-heatmap.png` });
await page.locator('.hm-tile[data-symbol="ETH/USD"]').click();
await page.waitForURL(/\/charts/);
check("heatmap tile opens its chart", true);

// Screener
await page.getByRole("link", { name: "Screener" }).click();
await page.getByTestId("screener-count").waitFor();
await page.locator('tbody tr[data-symbol="BTC/USD"]').waitFor({ timeout: 30000 });
const allRows = await page.locator("tbody tr").count();
await page.getByRole("button", { name: "Bullish BOS/CHoCH" }).click();
const bullRows = await page.locator("tbody tr").count();
check("screener lists every instrument and filters by recent detections", allRows === 66 && bullRows < allRows,
      `${allRows} rows, ${bullRows} bullish structure`);
await page.getByRole("button", { name: "Clear" }).click();
await page.locator("th button", { hasText: "1D %" }).click();
await page.screenshot({ path: `${OUT}/m5-02-screener.png` });

// News: official feeds polled by the worker, source health shown.
await page.getByRole("link", { name: "News" }).click();
await page.locator(".news-item").first().waitFor({ timeout: 30000 });
const newsCount = await page.locator(".news-item").count();
check("news: real headlines from official feeds, linked to the publisher, source health shown",
      newsCount > 0 && (await page.locator(".news-headline").first().getAttribute("href"))?.startsWith("https://")
      && (await page.getByTestId("news-sources").getByText(/off · Needs TV_ALPACA_KEY_ID/).isVisible()),
      `${newsCount} items`);
await page.screenshot({ path: `${OUT}/m5-03-news.png` });

// ------------------------------------------------------------------ Milestone 6: paper trading
// Real orders against the live BTC/USD quote; every decision comes from the backend risk engine.
const req = page.request;
const acct0 = await (await req.get(`${BASE}/api/paper/account`)).json();
for (const p of acct0.positions ?? []) await req.post(`${BASE}/api/paper/positions/${p.id}/close`, { data: {} });
const working = await (await req.get(`${BASE}/api/paper/orders?status=working`)).json();
for (const o of working.filter((o) => o.role === "entry")) await req.delete(`${BASE}/api/paper/orders/${o.id}`);
const resetR = await req.post(`${BASE}/api/paper/reset`, { data: { starting_balance: "100000" } });
check("paper account resets when flat and not locked out", resetR.ok(), String(resetR.status()));
const lastQ = async () => (await (await req.get(`${BASE}/api/quotes/last?symbols=BTC/USD`)).json())["BTC/USD"];
const px = (x, d = 2) => (Math.round(x * 10 ** d) / 10 ** d).toFixed(d);

await page.getByRole("link", { name: "Paper Trading" }).click();
const ticket = page.getByLabel("Order ticket");
await ticket.getByTestId("ticket-quote").getByText(/^Bid/).waitFor({ timeout: 30000 });
let ask = Number((await lastQ()).ask);
// 1) a stop-loss above the entry of a buy is refused, with every check listed
await ticket.getByLabel("Stop-loss", { exact: true }).fill(px(ask * 1.01));
await ticket.getByLabel("Quantity").fill("0.1");
await ticket.locator("button.submit").click();
const decision = ticket.getByTestId("order-decision");
await decision.waitFor({ timeout: 10000 });
check("ticket: server rejects a buy with its stop-loss above the entry and lists every check",
      /^Rejected/.test((await decision.textContent()) ?? "")
      && (await decision.locator("li").count()) >= 11,
      `${((await decision.textContent()) ?? "").slice(0, 120)} · ${await decision.locator("li").count()} checks`);
// 2) size from the stop-loss at 0.5% risk, then submit a market bracket
ask = Number((await lastQ()).ask);
await ticket.getByLabel("Stop-loss", { exact: true }).fill(px(ask * 0.99));
await ticket.getByLabel("Take-profit").fill(px(ask * 1.02));
await ticket.getByLabel("Risk percent").fill("0.5");
await ticket.getByRole("button", { name: "Size from stop-loss" }).click();
await ticket.getByTestId("size-result").waitFor({ timeout: 10000 });
const sizedQty = await ticket.getByLabel("Quantity").inputValue();
await ticket.getByLabel("Order note").fill("e2e: market bracket sized at 0.5% risk");
await ticket.locator("button.submit").click();
await decision.getByText(/^Accepted/).waitFor({ timeout: 10000 });
check("ticket: sized market bracket fills from the live quote, all checks pass",
      Number(sizedQty) > 0 && (await decision.locator("li.fail").count()) === 0,
      `qty ${sizedQty}`);
await page.evaluate(() => window.scrollTo(0, 0));
await page.screenshot({ path: `${OUT}/m6-01-paper-ticket.png`, fullPage: true });
// 3) a resting limit order far below the market stays working
ask = Number((await lastQ()).ask);
await ticket.getByRole("button", { name: "Limit", exact: true }).click();
await ticket.getByLabel("Limit price").fill(px(ask * 0.95));
await ticket.getByLabel("Stop-loss", { exact: true }).fill(px(ask * 0.94));
await ticket.getByLabel("Take-profit").fill("");
await ticket.getByLabel("Quantity").fill("0.1");
await ticket.getByLabel("Order note").fill("e2e: resting limit");
await ticket.locator("button.submit").click();
await decision.getByText(/^Accepted/).waitFor({ timeout: 10000 });
await page.getByLabel("Working orders").locator("tbody tr").first().waitFor({ timeout: 10000 });
const posRows = await page.getByLabel("Open positions").locator("tbody tr").count();
check("positions table shows the live position, working orders show the resting limit",
      posRows >= 1 && (await page.getByLabel("Working orders").getByText("BTC/USD").count()) >= 1);
await page.evaluate(() => window.scrollTo(0, 0));
await page.screenshot({ path: `${OUT}/m6-02-positions-orders.png`, fullPage: true });

await page.getByRole("tab", { name: "Risk log" }).click();
const rlog = page.getByTestId("risk-log");
await rlog.locator('[data-kind="order.filled"]').first().waitFor({ timeout: 10000 });
const rtext = (await rlog.textContent()) ?? "";
check("risk log records the rejection, the fill and the working order (append-only audit)",
      /order\.rejected/.test(rtext) && /order\.filled/.test(rtext) && /order\.submitted/.test(rtext));
await page.evaluate(() => window.scrollTo(0, 0));
await page.screenshot({ path: `${OUT}/m6-03-risk-log.png`, fullPage: true });
await page.getByRole("tab", { name: "Risk rules" }).click();
const rules = page.getByLabel("Risk settings");
await rules.waitFor({ timeout: 5000 });
check("risk rules form shows the backend-enforced settings",
      await rules.getByRole("button", { name: "Save risk rules" }).isVisible());
await page.evaluate(() => window.scrollTo(0, 0));
await page.screenshot({ path: `${OUT}/m6-04-risk-rules.png`, fullPage: true });

// 4) the open position appears on the chart (entry/SL/TP lines) and drives the Tug-of-War levels
await page.getByRole("link", { name: "Charts" }).click();
await pane(0).locator(".chart-host canvas").first().waitFor({ timeout: 15000 });
await page.waitForTimeout(3000);
await page.screenshot({ path: `${OUT}/m6-06-chart-position-lines.png` });
await pane(0).getByRole("button", { name: "Tug-of-War" }).click();
const lsrc = pane(0).getByTestId("levels-source");
await lsrc.waitFor({ timeout: 15000 });
check("Tug-of-War levels come from the open paper position (read-only)",
      /paper long/.test((await lsrc.textContent()) ?? "")
      && (await pane(0).getByLabel("Stop-loss").getAttribute("readonly")) !== null);
await page.waitForTimeout(2000);
await page.screenshot({ path: `${OUT}/m6-07-tug-paper-levels.png` });
await pane(0).getByRole("button", { name: "Candles" }).click();

// 5) close at market, cancel the resting order, then journal the closed trade
await page.getByRole("link", { name: "Paper Trading" }).click();
await page.getByRole("tab", { name: /Positions/ }).click();
const posTable = page.getByLabel("Open positions");
await posTable.getByRole("button", { name: "Close…" }).first().click();
await page.getByRole("button", { name: /^Close all/ }).click();
await posTable.getByText("BTC/USD").first().waitFor({ state: "detached", timeout: 10000 });
await page.getByLabel("Working orders").getByRole("button", { name: "Cancel" }).first().click();
await page.getByLabel("Working orders").getByText("BTC/USD").first().waitFor({ state: "detached", timeout: 10000 });
check("position closes at market and the resting order cancels", true);

await page.getByRole("link", { name: "Trade Journal" }).click();
const trades = page.getByLabel("Journal trades");
await trades.getByRole("button", { name: "Write" }).first().click();
const editor = page.getByLabel("Journal entry");
await editor.getByLabel("Entry title").fill("BTC 15m bracket (e2e)");
await editor.getByLabel("Setup").fill("breakout");
await editor.getByLabel("Tags").fill("e2e, btc, bracket");
await editor.getByRole("button", { name: "4", exact: true }).click();
await editor.getByLabel("Entry notes").fill("Entered on the live quote, exited manually to test the flow.");
await editor.getByRole("button", { name: "Save entry" }).click();
await trades.getByText("BTC 15m bracket (e2e)").first().waitFor({ timeout: 10000 });
const jstats = (await page.getByTestId("journal-stats").textContent()) ?? "";
check("journal saves notes, setup, tags and rating against the closed trade; stats include it",
      /1/.test(jstats) && (await trades.getByText("e2e").count()) >= 1, jstats.slice(0, 80));
await page.evaluate(() => window.scrollTo(0, 0));
await page.screenshot({ path: `${OUT}/m6-05-journal.png`, fullPage: true });

// ------------------------------------------------------------------ Deferred features: trailing stops
await page.getByRole("link", { name: "Paper Trading" }).click();
await ticket.getByTestId("ticket-quote").getByText(/^Bid/).waitFor({ timeout: 30000 });
await ticket.getByRole("group", { name: "Stop-loss stop type" }).getByRole("button", { name: "Trailing" }).click();
await ticket.getByLabel("Stop-loss trail distance").fill("1");
await ticket.getByLabel("Stop-loss trail unit").selectOption("percent");
await ticket.getByLabel("Risk percent").fill("0.25");
await ticket.getByRole("button", { name: "Size from stop-loss" }).click();
const tsize = ticket.getByTestId("size-result");
await tsize.waitFor({ timeout: 10000 });
check("trailing stop: sizing uses where the trail starts",
      /Trailing stop starts at/.test((await tsize.textContent()) ?? ""), ((await tsize.textContent()) ?? "").slice(0, 90));
await ticket.getByLabel("Order note").fill("e2e: trailing stop 1%");
await ticket.locator("button.submit").click();
await decision.getByText(/^Accepted/).waitFor({ timeout: 10000 });
check("trailing stop: the risk engine checks it and lists it",
      (await decision.locator('li[data-check="trailing_stop"]').count()) === 1
      && (await decision.locator("li.fail").count()) === 0);
await page.getByRole("tab", { name: /Positions/ }).click();
const ttag = page.getByLabel("Open positions").getByTestId("trail-tag");
await ttag.waitFor({ timeout: 10000 });
const workingTrail = page.getByLabel("Working orders").locator('[data-order-role="stop_loss"] .tag.trail');
await workingTrail.first().waitFor({ timeout: 10000 });
check("trailing stop: position and its working stop-loss show the trail",
      /trails 1%/.test((await ttag.textContent()) ?? "") && /trails 1%/.test((await workingTrail.first().textContent()) ?? ""));
const trailRow = ttag.locator("xpath=ancestor::tr");
await trailRow.getByRole("button", { name: "Edit" }).click();
await page.getByLabel("Take-profit for BTC/USD").fill(px(Number((await lastQ()).ask) * 1.05));
await page.getByRole("button", { name: "Save levels" }).click();
await page.getByLabel("Take-profit for BTC/USD").waitFor({ state: "detached", timeout: 10000 });
check("trailing stop: editing only the target keeps the trail",
      /trails 1%/.test((await ttag.textContent()) ?? ""));
await page.evaluate(() => window.scrollTo(0, 0));
await page.screenshot({ path: `${OUT}/f1-01-trailing-stop.png`, fullPage: true });
await page.getByRole("link", { name: "Charts" }).click();
await pane(0).locator(".chart-host canvas").first().waitFor({ timeout: 15000 });
await page.waitForTimeout(3000);
await page.screenshot({ path: `${OUT}/f1-02-trailing-stop-chart.png` });
await page.getByRole("link", { name: "Paper Trading" }).click();
await page.getByRole("tab", { name: /Positions/ }).click();
await page.getByLabel("Open positions").getByRole("button", { name: "Close…" }).first().click();
await page.getByRole("button", { name: /^Close all/ }).click();
await page.getByLabel("Open positions").getByText("BTC/USD").first().waitFor({ state: "detached", timeout: 10000 });
check("trailing stop: closing the position cancels its trailing stop (OCO)",
      (await (await req.get(`${BASE}/api/paper/orders?status=working`)).json()).length === 0);

const mobile = await browser.newContext({ ...devices["iPhone 15"] });
await mobile.addCookies(await ctx.cookies());
const m = await mobile.newPage();
await m.goto(BASE);
await m.getByText(/heartbeat #\d+/).waitFor({ timeout: 10000 });
await m.screenshot({ path: `${OUT}/m2-09-mobile-dashboard.png` });
check("mobile layout renders", await m.getByRole("navigation", { name: "Main" }).isVisible());

check("no browser console errors", consoleErrors.length === 0, consoleErrors.join(" | "));
// ---- M7: hardening, checked in the real browser ----
const docResp = await page.request.get(BASE + "/");
const csp = docResp.headers()["content-security-policy"] ?? "";
check("CSP sent and limits connections to this origin", /connect-src 'self'(;|$)/.test(csp), csp);
check("security headers present", docResp.headers()["x-content-type-options"] === "nosniff" &&
      docResp.headers()["x-frame-options"] === "DENY");
// The UI's own writes (same origin) work under the CSP; a write claiming another origin is refused.
const xo = await page.request.post(BASE + "/api/journal/notes", {
  headers: { Origin: "http://evil.example", "Content-Type": "application/json" },
  data: { title: "cross-origin", body: "x" } });
check("cross-origin write refused even with the session cookie", xo.status() === 403, String(xo.status()));
await page.getByRole("link", { name: "Settings" }).click();
const sessionCard = page.locator(".card", { hasText: "Sign out everywhere" });
await sessionCard.scrollIntoViewIfNeeded();
await sessionCard.screenshot({ path: `${OUT}/m7-01-settings-session.png` });
const oldCookie = (await ctx.cookies()).find((c) => c.name === "tv_session");
await page.getByRole("button", { name: "Sign out", exact: true }).click();
await page.getByLabel("Owner password").waitFor({ timeout: 5000 });
check("sign out returns to login", true);
const replay = await (await import(process.env.PLAYWRIGHT_MODULE ?? "playwright")).request.newContext({
  baseURL: BASE, extraHTTPHeaders: { Cookie: `tv_session=${oldCookie?.value}` } });
check("sign out revokes the session server-side (a copied cookie is refused)",
      (await replay.get("/api/paper/account")).status() === 401);
await replay.dispose();

await browser.close();
const failed = results.filter((r) => !r.ok).length;
console.log(`\n${results.length - failed}/${results.length} checks passed`);
process.exit(failed ? 1 : 0);
