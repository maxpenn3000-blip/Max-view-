import type { FeedClass } from "../api/types";

const LABEL: Record<FeedClass, string> = {
  realtime: "REAL-TIME",
  delayed: "DELAYED",
  historical: "HISTORICAL",
  simulated: "SIMULATED",
};

export function FeedBadge({ feed, delaySeconds }: { feed: FeedClass; delaySeconds?: number }) {
  const suffix = feed === "delayed" && delaySeconds ? ` ${Math.round(delaySeconds / 60)}m` : "";
  return (
    <span className={`feed-badge feed-${feed}`} data-feed={feed} title={`Data class: ${feed}`}>
      {LABEL[feed]}
      {suffix}
    </span>
  );
}
