import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { NewsItem, NewsSource } from "../api/types";
import { age } from "./Heatmaps";

const CATEGORIES = ["company", "macro", "central_bank", "energy"];
const safeUrl = (u: string) => (/^https?:\/\//i.test(u) ? u : undefined);

export function News() {
  const [params, setParams] = useSearchParams();
  const filters = {
    symbol: params.get("symbol") ?? "", source: params.get("source") ?? "",
    category: params.get("category") ?? "", q: params.get("q") ?? "",
  };
  const set = (k: string, v: string) => {
    if (v) params.set(k, v); else params.delete(k);
    setParams(params, { replace: true });
  };
  const sources = useQuery({
    queryKey: ["news-sources"], queryFn: () => api<{ sources: NewsSource[]; note: string }>("/api/news/sources"),
    refetchInterval: 60_000,
  });
  const news = useInfiniteQuery({
    queryKey: ["news", filters],
    initialPageParam: "",
    queryFn: ({ pageParam }) => {
      const qs = new URLSearchParams(Object.entries(filters).filter(([, v]) => v));
      if (pageParam) qs.set("before", pageParam);
      return api<{ items: NewsItem[]; next_before: string | null }>(`/api/news?${qs}`);
    },
    getNextPageParam: (last) => last.next_before ?? undefined,
    refetchInterval: 60_000,
  });
  const refresh = useMutation({ mutationFn: () => api("/api/news/refresh", { method: "POST" }) });
  const items = news.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <section>
      <h1 className="page-title">News</h1>
      <div className="card" data-testid="news-sources">
        <div className="card-head"><h2>Sources</h2>
          <button className="secondary sm" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
            {refresh.isSuccess ? "Poll requested" : "Poll now"}</button></div>
        <table className="table"><tbody>
          {sources.data?.sources.map((s) => (
            <tr key={s.id} data-source={s.id}>
              <td>{s.name}</td><td className="small muted">{s.kind === "rss" ? "official RSS" : "API"}</td>
              <td className="small">{!s.enabled ? <span className="tag warn">off · {s.reason}</span>
                : !s.last_poll ? <span className="muted">waiting for first poll</span>
                : s.last_poll.ok ? <span className="ok-text">ok · {s.last_poll.fetched} fetched, {s.last_poll.inserted} new · {age(s.last_poll.polled_at)}</span>
                : <span className="error">failed · {s.last_poll.error} · {age(s.last_poll.polled_at)}</span>}</td>
            </tr>
          ))}
        </tbody></table>
      </div>
      <div className="toolbar">
        <input aria-label="Search headlines" placeholder="Search headlines" defaultValue={filters.q}
               onKeyDown={(e) => { if (e.key === "Enter") set("q", (e.target as HTMLInputElement).value); }} />
        <input aria-label="Symbol" placeholder="Symbol (e.g. AAPL)" defaultValue={filters.symbol}
               onKeyDown={(e) => { if (e.key === "Enter") set("symbol", (e.target as HTMLInputElement).value.toUpperCase()); }} />
        <select aria-label="Source" value={filters.source} onChange={(e) => set("source", e.target.value)}>
          <option value="">All sources</option>
          {sources.data?.sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <select aria-label="Category" value={filters.category} onChange={(e) => set("category", e.target.value)}>
          <option value="">All categories</option>
          {CATEGORIES.map((c) => <option key={c} value={c}>{c.replace("_", " ")}</option>)}
        </select>
        {Object.values(filters).some(Boolean) && <button className="secondary sm" onClick={() => setParams({})}>Clear</button>}
      </div>
      {news.isError && <p className="error" role="alert">Could not load news: {String(news.error)}</p>}
      {!news.isLoading && items.length === 0 && (
        <p className="muted">No headlines stored{Object.values(filters).some(Boolean) ? " for these filters" : " yet: the worker polls every 5 minutes"}.</p>
      )}
      <ol className="news-list">
        {items.map((n) => (
          <li key={n.id} className="news-item" data-source={n.source}>
            <div className="muted small">
              <time dateTime={n.published_at} title={n.published_at}>{n.published_at.slice(0, 16).replace("T", " ")} UTC</time>
              {" · "}{n.publisher ?? n.source}{n.author ? ` · ${n.author}` : ""}
            </div>
            <a className="news-headline" href={safeUrl(n.url)} target="_blank" rel="noopener noreferrer nofollow">{n.headline}</a>
            {n.summary && <p className="small">{n.summary}</p>}
            <div className="small">
              {n.symbols.map((s) => (
                <span key={s} className="det-chip"><Link to={`/charts?symbol=${encodeURIComponent(s)}`}>{s}</Link>{" "}
                  <button className="linkish" onClick={() => set("symbol", s)} title={`Only ${s} news`}>filter</button></span>
              ))}
              {n.categories.map((c) => <span key={c} className="tag">{c.replace("_", " ")}</span>)}
            </div>
          </li>
        ))}
      </ol>
      {news.hasNextPage && <button className="secondary" onClick={() => news.fetchNextPage()} disabled={news.isFetchingNextPage}>Older</button>}
      <p className="notice">{sources.data?.note ?? "Headlines link to the publisher."} Tickers are shown as the source tagged them;
        tickers outside the TraderView catalogue have no chart data.</p>
    </section>
  );
}
