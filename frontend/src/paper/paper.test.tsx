import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { Detection, OrderResult, PaperAccountPayload } from "../api/types";
import { planTradeHref } from "../charts/AnalysisPanel";
import { Journal } from "../pages/Journal";
import { Paper } from "../pages/Paper";
import { renderWithProviders } from "../test/render";
import { toSeries } from "./EquityCurve";

vi.mock("lightweight-charts", () => ({
  BaselineSeries: "b",
  createChart: () => ({
    addSeries: () => ({ setData: () => undefined, applyOptions: () => undefined }),
    timeScale: () => ({ fitContent: () => undefined }),
    remove: () => undefined,
  }),
}));

const settings = {
  max_risk_per_trade_pct: "1.0", max_daily_loss_pct: "3.0", max_open_positions: 5, require_stop_loss: true,
  max_exposure_pct: { crypto: "100" }, allow_delayed_quotes: false, max_quote_age_seconds: 30,
  slippage_bps: "2", model_spread_bps: "10", fee_bps: "0", session_reset: "17:00", session_timezone: "America/New_York",
};

const account: PaperAccountPayload = {
  execution: { mode: "paper", live_trading_available: false },
  account: { id: 1, currency: "USD", starting_balance: "100000", cash: "100000", unrealized: "-16.0010",
             equity: "99983.999", created_at: "2026-12-19T10:00:00Z" },
  valuation_note: null, stale_marks: [], exposure: { crypto: "29995" }, open_count: 1,
  session: { start: "2026-12-18T22:00:00Z", end: "2026-12-19T22:00:00Z", start_equity: "100000", recorded: true,
             loss: "16.001", loss_limit: "3000", realized: "0" },
  lockout: { reason: "daily_loss", message: "Session loss $3,100 reached the 3% daily limit.", created_at: "2026-12-19T12:00:00Z",
             until: "2026-12-19T22:00:00Z" },
  settings: { values: settings, pending: null, pending_from: null, defaults: settings },
  positions: [{
    id: "p1", symbol: "BTC/USD", asset_class: "crypto", side: "long", qty: "0.5", initial_qty: "0.5",
    entry_price: "60022.002", avg_exit: null, multiplier: "1", currency: "USD", initial_stop: "59000",
    initial_risk: "511", realized_pnl: "0", fees: "0", net_pnl: "0", r_multiple: null, status: "open",
    opened_at: "2026-12-19T11:00:00Z", closed_at: null, detection_id: null, note: null,
    mark: "59990", mark_at: new Date().toISOString(), mark_source: "coinbase", mark_stale: false, fx: "1",
    fx_basis: "live", unrealized: "-16.001", notional: "29995", open_r: "-0.03", stop_loss: "59000",
    stop_loss_order: "o2", take_profit: "63000", take_profit_order: "o3",
  }],
};

const rejected: OrderResult = {
  ok: false, message: "Rejected: Locked out", duplicate: false, position: null, order: null,
  checks: [
    { name: "not_locked_out", passed: false, message: "Locked out: daily loss", value: null, limit: null },
    { name: "risk_per_trade", passed: true, message: "Risk $500", value: "$500.00", limit: "$999.84" },
  ],
};

let posted: { url: string; body: Record<string, unknown> }[] = [];

function serve(extra: Record<string, unknown> = {}) {
  posted = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (init?.method && init.method !== "GET") {
      posted.push({ url, body: init.body ? JSON.parse(String(init.body)) : {} });
    }
    const routes: Record<string, unknown> = {
      "/api/paper/account": account, "/api/paper/stats": { trades: 0 }, "/api/paper/orders": [],
      "/api/paper/equity": { points: [], starting_balance: "100000" }, "/api/quotes/last": {},
      "/api/journal/stats": [], "/api/journal/tags": [], ...extra,
    };
    if (url.startsWith("/api/paper/orders") && init?.method === "POST") {
      return new Response(JSON.stringify(rejected), { status: 200 });
    }
    const key = Object.keys(routes).sort((a, b) => b.length - a.length).find((k) => url.startsWith(k));
    return new Response(JSON.stringify(key ? routes[key] : {}), { status: key ? 200 : 404 });
  }));
}

afterEach(() => vi.unstubAllGlobals());

test("paper page shows the account, the lockout and the server's decision with every check", async () => {
  serve();
  renderWithProviders(<Paper />, "/paper");
  expect(await screen.findByTestId("lockout-banner")).toHaveTextContent("Daily-loss lockout");
  expect(screen.getByTestId("equity")).toHaveTextContent("$99,984.00");
  const row = await screen.findByText("BTC/USD", { selector: "a" });
  expect(row.closest("tr")).toHaveTextContent("−$16.00");
  fireEvent.change(screen.getByLabelText("Stop-loss"), { target: { value: "59000" } });
  fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "0.5" } });
  fireEvent.click(screen.getByRole("button", { name: /^Buy 0\.5 BTC\/USD/ }));
  const decision = await screen.findByTestId("order-decision");
  expect(decision).toHaveTextContent("Rejected");
  const checks = within(decision).getAllByRole("listitem");
  expect(checks[0]).toHaveAttribute("data-check", "not_locked_out");
  expect(checks[0]).toHaveClass("fail");
  expect(checks[1]).toHaveTextContent("$500.00 / limit $999.84");
  const order = posted.find((p) => p.url === "/api/paper/orders")!;
  expect(order.body).toMatchObject({ symbol: "BTC/USD", side: "buy", type: "market", qty: "0.5", stop_loss: "59000" });
  expect(String(order.body.client_order_id).length).toBeGreaterThanOrEqual(8);
});

test("ticket prefills from a detection link", async () => {
  serve();
  renderWithProviders(<Paper />, "/paper?symbol=ETH/USD&side=sell&sl=3100&detection=det-1&note=BOS%2015m");
  expect(await screen.findByLabelText("Ticket symbol")).toHaveValue("ETH/USD");
  expect(screen.getByLabelText("Stop-loss")).toHaveValue("3100");
  expect(screen.getByRole("button", { name: "Sell" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("det-1")).toBeInTheDocument();
});

test("journal saves notes with parsed tags for a trade", async () => {
  serve({
    "/api/journal": { trades: [{ position: { ...account.positions[0], status: "closed", avg_exit: "58800",
      net_pnl: "-611", r_multiple: "-1.2", closed_at: "2026-12-19T12:00:00Z" }, entry: null }], notes: [] },
  });
  renderWithProviders(<Journal />, "/journal");
  fireEvent.click(await screen.findByRole("button", { name: "Write" }));
  fireEvent.change(screen.getByLabelText("Entry title"), { target: { value: "Late entry" } });
  fireEvent.change(screen.getByLabelText("Tags"), { target: { value: "fomo,  late , " } });
  fireEvent.click(screen.getByRole("button", { name: "4" }));
  fireEvent.click(screen.getByRole("button", { name: "Save entry" }));
  await waitFor(() => expect(posted.some((p) => p.url === "/api/journal/trade-notes/p1")).toBe(true));
  const body = posted.find((p) => p.url === "/api/journal/trade-notes/p1")!.body;
  expect(body).toEqual({ title: "Late entry", body: "", setup: null, rating: 4, tags: ["fomo", "late"] });
  expect(screen.getByText("-1.2R")).toBeInTheDocument();
});

test("equity points become strictly increasing chart times", () => {
  const s = toSeries([
    { ts: "2026-12-19T10:00:00.100Z", equity: "100", cash: "100", unrealized: "0", stale_marks: 0 },
    { ts: "2026-12-19T10:00:00.900Z", equity: "101", cash: "100", unrealized: "1", stale_marks: 0 },
    { ts: "2026-12-19T10:00:05Z", equity: "99", cash: "100", unrealized: "-1", stale_marks: 0 },
  ]);
  expect(s.map((p) => p.value)).toEqual([101, 99]);
  expect(s[1]!.time).toBeGreaterThan(s[0]!.time);
});

test("plan-trade link carries direction and the invalidation level, never for neutral", () => {
  const d = { id: "x", kind: "bos", symbol: "BTC/USD", timeframe: "15m", direction: "bearish", status: "confirmed",
              invalidation_level: "61000" } as unknown as Detection;
  const href = planTradeHref(d)!;
  const qs = new URLSearchParams(href.split("?")[1]);
  expect(qs.get("side")).toBe("sell");
  expect(qs.get("sl")).toBe("61000");
  expect(planTradeHref({ ...d, direction: "neutral" })).toBeNull();
  expect(planTradeHref({ ...d, status: "invalidated" })).toBeNull();
});

describe("check value formatting", () => {
  it("trims trailing zeros from prices only", async () => {
    const { trim } = await import("./Checks");
    expect(trim("44989.6261260000")).toBe("44989.626126");
    expect(trim("45000.0000000000")).toBe("45000");
    expect(trim("$1000.00")).toBe("$1000.00");
    expect(trim("1E-8")).toBe("1E-8");
    expect(trim(null)).toBe(null);
  });
});

describe("trailing stops", () => {
  it("labels the distance", async () => {
    const { trailText, trailBody } = await import("./Trail");
    expect(trailText({ kind: "amount", value: "1000.0000000000" })).toBe("trails 1,000");
    expect(trailText({ kind: "percent", value: "1.5000000000" })).toBe("trails 1.5%");
    expect(trailBody("percent", " 2 ")).toEqual({ kind: "percent", value: "2" });
    expect(trailBody("amount", "  ")).toBeNull();
  });

  it("ticket sends a trailing stop instead of a fixed one", async () => {
    serve();
    renderWithProviders(<Paper />, "/paper");
    await screen.findByLabelText("Ticket symbol");
    fireEvent.change(screen.getByLabelText("Stop-loss"), { target: { value: "59000" } });
    const group = screen.getByRole("group", { name: "Stop-loss stop type" });
    fireEvent.click(within(group).getByRole("button", { name: "Trailing" }));
    fireEvent.change(screen.getByLabelText("Stop-loss trail distance"), { target: { value: "1.5" } });
    fireEvent.change(screen.getByLabelText("Stop-loss trail unit"), { target: { value: "percent" } });
    expect(screen.getByTestId("trail-hint")).toHaveTextContent("trails 1.5% behind the highest bid");
    fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "0.5" } });
    fireEvent.click(screen.getByRole("button", { name: /^Buy 0\.5 BTC\/USD/ }));
    await screen.findByTestId("order-decision");
    const order = posted.find((p) => p.url === "/api/paper/orders")!;
    expect(order.body).toMatchObject({ stop_loss: null, trailing_stop: { kind: "percent", value: "1.5" } });
  });

  it("an open trailing position shows its trail and keeps it when only the target is edited", async () => {
    const pos = { ...account.positions[0]!, stop_loss: "59600",
                  trailing_stop: { kind: "amount" as const, value: "800.0000000000", best_price: "60400" } };
    serve({ "/api/paper/account": { ...account, positions: [pos] } });
    renderWithProviders(<Paper />, "/paper");
    expect(await screen.findByTestId("trail-tag")).toHaveTextContent("trails 800");
    const row = screen.getByTestId("trail-tag").closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Edit" }));
    expect(screen.getByLabelText("Stop-loss for BTC/USD trail distance")).toHaveValue("800");
    fireEvent.change(screen.getByLabelText("Take-profit for BTC/USD"), { target: { value: "64000" } });
    fireEvent.click(screen.getByRole("button", { name: "Save levels" }));
    await waitFor(() => expect(posted.some((p) => p.url === "/api/paper/positions/p1")).toBe(true));
    expect(posted.find((p) => p.url === "/api/paper/positions/p1")!.body).toEqual({
      trailing_stop: { kind: "amount", value: "800" }, take_profit: "64000" });
  });
});
