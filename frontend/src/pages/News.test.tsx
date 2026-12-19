import { fireEvent, screen, within } from "@testing-library/react";
import type { NewsItem, NewsSource } from "../api/types";
import { renderWithProviders } from "../test/render";
import { News } from "./News";

const item = (i: number, extra: Partial<NewsItem> = {}): NewsItem => ({
  id: `n${i}`, source: "rss:fed_press", publisher: "Federal Reserve press releases",
  published_at: `2026-12-1${i}T20:30:00+00:00`, headline: `Headline ${i}`, summary: "Summary text",
  url: `https://www.federalreserve.gov/${i}.htm`, author: null, symbols: [], categories: ["macro"],
  fetched_at: "2026-12-18T00:00:00Z", ...extra,
});
const sources: NewsSource[] = [
  { id: "alpaca", name: "Alpaca News (Benzinga)", kind: "api", enabled: false, url: null,
    reason: "Needs TV_ALPACA_KEY_ID and TV_ALPACA_SECRET_KEY", last_poll: null },
  { id: "rss:fed_press", name: "Federal Reserve press releases", kind: "rss", enabled: true, reason: null, url: "https://x",
    last_poll: { polled_at: new Date().toISOString(), ok: true, error: null, fetched: 20, inserted: 3 } },
  { id: "rss:eia_today", name: "EIA Today in Energy", kind: "rss", enabled: true, reason: null, url: "https://y",
    last_poll: { polled_at: new Date().toISOString(), ok: false, error: "rss:eia_today: HTTP 503", fetched: 0, inserted: 0 } },
];

let calls: string[] = [];
beforeEach(() => {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    calls.push(url);
    const body = url.startsWith("/api/news/sources") ? { sources, note: "Headlines link to the publisher." }
      : url.includes("before=") ? { items: [item(1)], next_before: null }
      : url.includes("symbol=AAPL") ? { items: [item(3, { symbols: ["AAPL"], headline: "Apple news" })], next_before: null }
      : { items: [item(3, { symbols: ["AAPL"], url: "javascript:alert(1)" }), item(2)], next_before: "2026-12-12T20:30:00+00:00" };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe("News", () => {
  it("shows source health honestly, headlines with safe links, and pages older items", async () => {
    renderWithProviders(<News />);
    const src = await screen.findByTestId("news-sources");
    expect(await within(src).findByText(/off · Needs TV_ALPACA_KEY_ID/)).toBeInTheDocument();
    expect(within(src).getByText(/failed · rss:eia_today: HTTP 503/)).toBeInTheDocument();
    expect(within(src).getByText(/20 fetched, 3 new/)).toBeInTheDocument();
    const h3 = await screen.findByText("Headline 3");
    expect(h3).not.toHaveAttribute("href"); // non-http link is not rendered as a link
    expect(screen.getByText("Headline 2")).toHaveAttribute("href", "https://www.federalreserve.gov/2.htm");
    expect(screen.getByText("Headline 2")).toHaveAttribute("rel", expect.stringContaining("noopener"));
    fireEvent.click(screen.getByRole("button", { name: "Older" }));
    expect(await screen.findByText("Headline 1")).toBeInTheDocument();
  });

  it("filters by a symbol tag", async () => {
    renderWithProviders(<News />);
    await screen.findByText("Headline 3");
    fireEvent.click(screen.getByTitle("Only AAPL news"));
    expect(await screen.findByText("Apple news")).toBeInTheDocument();
    expect(calls.some((c) => c.includes("symbol=AAPL"))).toBe(true);
  });
});
