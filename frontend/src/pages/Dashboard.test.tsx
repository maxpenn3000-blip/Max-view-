import { screen, within } from "@testing-library/react";
import { AppShell, NAV } from "../components/AppShell";
import { instruments, meta, mockFetch, providers, status } from "../test/fixtures";
import { renderWithProviders } from "../test/render";
import { Dashboard } from "./Dashboard";
import { Placeholder } from "./Placeholder";

const stream = { state: "live" as const, lastHeartbeat: null, heartbeatSeq: 3, reconnects: 0 };

beforeEach(() => {
  vi.stubGlobal("fetch", mockFetch({
    "/api/system/status": status, "/api/meta": meta,
    "/api/instruments": instruments, "/api/providers": providers,
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe("AppShell", () => {
  it("offers all nine sections and the paper-only marker", () => {
    renderWithProviders(<AppShell stream={stream}><p>x</p></AppShell>);
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("link")).toHaveLength(9);
    for (const n of NAV) expect(within(nav).getByText(n.label)).toBeInTheDocument();
    expect(screen.getByText("PAPER TRADING ONLY")).toBeInTheDocument();
    expect(screen.getByTestId("stream-state")).toHaveTextContent("Live link");
  });
});

describe("Dashboard", () => {
  it("shows real component health, including failures", async () => {
    renderWithProviders(<Dashboard stream={stream} />);
    const panel = await screen.findByTestId("system-panel");
    expect(await within(panel).findByText(/schema 0001_foundation/)).toBeInTheDocument();
    expect(within(panel).getByText("no heartbeat")).toBeInTheDocument(); // worker down is shown
    expect(within(panel).getByText("Execution: PAPER only")).toBeInTheDocument();
  });

  it("gives every asset class an equal tile and never shows prices", async () => {
    renderWithProviders(<Dashboard stream={stream} />);
    const cov = await screen.findByTestId("coverage-panel");
    for (const ac of meta.asset_classes) expect(within(cov).getByText(ac.label)).toBeInTheDocument();
    expect(within(cov).getByText("Paid feed only")).toBeInTheDocument(); // futures
    expect(within(cov).getByText(/never displays invented prices/)).toBeInTheDocument();
  });

  it("labels paid providers as not enabled", async () => {
    renderWithProviders(<Dashboard stream={stream} />);
    expect(await screen.findByText("Paid · not enabled")).toBeInTheDocument();
  });
});

describe("Placeholder", () => {
  it("states plainly that the section is not built", () => {
    renderWithProviders(<Placeholder title="Heatmaps" milestone="Milestone 5" items={["a"]} />);
    expect(screen.getByText("Not built yet · Milestone 5")).toBeInTheDocument();
  });
});
