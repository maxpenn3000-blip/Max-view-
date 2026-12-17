import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import type { StreamInfo } from "../hooks/useEventStream";
import { ErrorBoundary } from "./ErrorBoundary";
import { SymbolSearch } from "./SymbolSearch";
import { Toasts } from "./Toasts";

export const NAV = [
  { to: "/", label: "Dashboard", icon: "M3 3h8v8H3zM13 3h8v5h-8zM13 10h8v11h-8zM3 13h8v8H3z" },
  { to: "/charts", label: "Charts", icon: "M4 20V10M10 20V4M16 20v-8M22 20H2" },
  { to: "/markets", label: "Markets", icon: "M3 12h4l3-8 4 16 3-8h4" },
  { to: "/heatmaps", label: "Heatmaps", icon: "M3 3h11v9H3zM16 3h5v5h-5zM16 10h5v11h-5zM3 14h11v7H3z" },
  { to: "/screener", label: "Screener", icon: "M3 5h18M6 12h12M10 19h4" },
  { to: "/news", label: "News", icon: "M4 4h13v16H4zM17 8h3v10a2 2 0 0 1-2 2M7 8h7M7 12h7M7 16h4" },
  { to: "/paper", label: "Paper Trading", icon: "M12 2v20M17 6H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" },
  { to: "/journal", label: "Trade Journal", icon: "M5 3h12l2 2v16H5zM9 8h6M9 12h6M9 16h3" },
  { to: "/settings", label: "Settings", icon: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 12l2-1-2-4-2 .5-1.5-1L15 4h-4l-.5 2.5-1.5 1L7 7 5 11l2 1v0l-2 1 2 4 2-.5 1.5 1L11 20h4l.5-2.5 1.5-1 2 .5 2-4z" },
] as const;

function Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
         strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={d} />
    </svg>
  );
}

function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  const fmt = (tz: string) =>
    now.toLocaleTimeString("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit" });
  return (
    <div className="clock" title="Clock only, not a market-hours indicator">
      <span>UTC {fmt("UTC")}</span>
      <span>NY {fmt("America/New_York")}</span>
    </div>
  );
}

const STREAM_LABEL = { connecting: "Connecting", live: "Live link", reconnecting: "Reconnecting", offline: "Offline" };

export function AppShell({ stream, children }: { stream: StreamInfo; children: ReactNode }) {
  const location = useLocation();
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden>
            <path d="M6 22l6-7 5 4 9-11" fill="none" stroke="var(--up)" strokeWidth="3"
                  strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span>TraderView</span>
        </div>
        <nav aria-label="Main">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"}
                     className={({ isActive }) => (isActive ? "nav-item active" : "nav-item")}>
              <Icon d={n.icon} />
              <span>{n.label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="paper-only" title="Execution is paper-only. No live broker exists in this build.">
          PAPER TRADING ONLY
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <SymbolSearch />
          <div className="topbar-right">
            <span className={`stream-pill ${stream.state}`} data-testid="stream-state">
              <span className="pulse" /> {STREAM_LABEL[stream.state]}
            </span>
            <Clock />
          </div>
        </header>
        <main className="content"><ErrorBoundary resetKey={location.pathname}>{children}</ErrorBoundary></main>
        <Toasts />
      </div>
    </div>
  );
}
