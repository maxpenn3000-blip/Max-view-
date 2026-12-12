import { render, screen } from "@testing-library/react";
import { FeedBadge } from "./FeedBadge";

describe("FeedBadge", () => {
  it.each([
    ["realtime", "REAL-TIME"], ["delayed", "DELAYED"],
    ["historical", "HISTORICAL"], ["simulated", "SIMULATED"],
  ] as const)("labels %s data distinctly", (feed, label) => {
    render(<FeedBadge feed={feed} />);
    const el = screen.getByText(label);
    expect(el).toHaveAttribute("data-feed", feed);
    expect(el).toHaveClass(`feed-${feed}`);
  });

  it("shows the delay in minutes for delayed data", () => {
    render(<FeedBadge feed="delayed" delaySeconds={900} />);
    expect(screen.getByText("DELAYED 15m")).toBeInTheDocument();
  });
});
