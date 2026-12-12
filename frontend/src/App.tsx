import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Route, Routes } from "react-router-dom";
import { api } from "./api/client";
import { AppShell } from "./components/AppShell";
import { useEventStream } from "./hooks/useEventStream";
import { Dashboard } from "./pages/Dashboard";
import { Login } from "./pages/Login";
import { Markets } from "./pages/Markets";
import { Placeholder } from "./pages/Placeholder";
import { Settings } from "./pages/Settings";

export function App() {
  const qc = useQueryClient();
  const auth = useQuery({
    queryKey: ["me"],
    queryFn: () => api<{ authenticated: boolean }>("/api/auth/me"),
    retry: false,
  });
  const authed = auth.data?.authenticated === true;
  const stream = useEventStream(authed);
  const refreshAuth = () => qc.invalidateQueries({ queryKey: ["me"] });

  if (auth.isLoading) return <div className="boot">Loading…</div>;
  if (auth.isError) return <div className="boot error">Cannot reach the TraderView API.</div>;
  if (!authed) return <Login onSuccess={refreshAuth} />;

  return (
    <AppShell stream={stream}>
      <Routes>
        <Route path="/" element={<Dashboard stream={stream} />} />
        <Route path="/markets" element={<Markets />} />
        <Route path="/charts" element={<Placeholder title="Charts" milestone="Milestones 3–4" items={[
          "Candlestick charts on all 8 timeframes (1m–1W) with zoom, pan and crosshair",
          "1, 2, 3 and 4-pane layouts; saved chart configurations (storage API already live)",
          "Volume, moving averages, RSI, MACD, ATR overlays",
          "Drawing tools: trendline, ray, rectangle, Fibonacci, measure",
          "Price alerts and historical bar-by-bar playback (clearly labelled as replay)",
        ]} />} />
        <Route path="/heatmaps" element={<Placeholder title="Heatmaps" milestone="Milestone 5" items={[
          "Square-based market map across all asset classes",
          "Sort by % change, $ change, volume, volatility, relative strength, sector, asset class",
          "Click any square to open its chart",
        ]} />} />
        <Route path="/screener" element={<Placeholder title="Screener" milestone="Milestone 5" items={[
          "Filters on stored market data and technical detections (FVG, BOS, CHoCH, order blocks…)",
        ]} />} />
        <Route path="/news" element={<Placeholder title="News" milestone="Milestone 5" items={[
          "Headlines (Alpaca/Benzinga, Finnhub, official EIA/Fed/BLS feeds) and economic calendar",
        ]} />} />
        <Route path="/paper" element={<Placeholder title="Paper Trading" milestone="Milestone 6" items={[
          "Market, limit and stop orders with stop-loss / take-profit, filled from real quotes",
          "Server-side risk engine with daily-loss lockout; P&L, equity curve, statistics",
          "Paper only: no live broker exists in this codebase",
        ]} />} />
        <Route path="/journal" element={<Placeholder title="Trade Journal" milestone="Milestone 6" items={[
          "Notes, tags and screenshots for every paper trade; performance review",
        ]} />} />
        <Route path="/settings" element={<Settings onLogout={refreshAuth} />} />
        <Route path="*" element={<Placeholder title="Not found" milestone="—" items={[]} />} />
      </Routes>
    </AppShell>
  );
}
