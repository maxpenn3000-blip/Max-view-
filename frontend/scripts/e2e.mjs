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

const mobile = await browser.newContext({ ...devices["iPhone 15"] });
await mobile.addCookies(await ctx.cookies());
const m = await mobile.newPage();
await m.goto(BASE);
await m.getByText(/heartbeat #\d+/).waitFor({ timeout: 10000 });
await m.screenshot({ path: `${OUT}/m2-09-mobile-dashboard.png` });
check("mobile layout renders", await m.getByRole("navigation", { name: "Main" }).isVisible());

check("no browser console errors", consoleErrors.length === 0, consoleErrors.join(" | "));
await page.getByRole("link", { name: "Settings" }).click();
await page.getByRole("button", { name: "Sign out" }).click();
await page.getByLabel("Owner password").waitFor({ timeout: 5000 });
check("sign out returns to login", true);

await browser.close();
const failed = results.filter((r) => !r.ok).length;
console.log(`\n${results.length - failed}/${results.length} checks passed`);
process.exit(failed ? 1 : 0);
