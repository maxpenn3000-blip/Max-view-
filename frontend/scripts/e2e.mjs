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
await page.getByRole("tab", { name: /Futures/, selected: true }).waitFor();
check("search result opens its market", true);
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
await page.getByRole("link", { name: "Charts" }).click();
await page.getByText(/Not built yet/).waitFor({ timeout: 5000 });
check("unbuilt sections say so", true);
await page.screenshot({ path: `${OUT}/m2-08-charts-placeholder.png` });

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
