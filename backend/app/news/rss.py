"""Official RSS/Atom feeds (no key): central bank and statistical agency releases.

Only feeds from public institutions are catalogued. Items carry categories, never invented
ticker tags. XML is parsed with defusedxml: entity expansion, external entities and DTD
retrieval are refused.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree.ElementTree import ParseError

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from app.marketdata.adapters._util import parse_rfc3339
from app.marketdata.http import ProviderError, ProviderHTTP
from app.marketdata.resilience import TokenBucket
from app.news.base import NewsProvider, NewsRecord, clean_text

ATOM = "{http://www.w3.org/2005/Atom}"
ACCEPT = "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.5"
USER_AGENT = "TraderView/0.5 (personal research terminal; RSS reader)"


@dataclass(frozen=True)
class Feed:
    id: str
    name: str
    url: str
    categories: tuple[str, ...]


FEEDS: dict[str, Feed] = {f.id: f for f in (
    Feed("fed_press", "Federal Reserve press releases",
         "https://www.federalreserve.gov/feeds/press_all.xml", ("macro", "central_bank")),
    Feed("eia_today", "EIA Today in Energy",
         "https://www.eia.gov/rss/todayinenergy.xml", ("energy", "macro")),
)}


def _date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        d = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            d = parse_rfc3339("rss", raw)
        except ProviderError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def parse_feed(feed: Feed, xml: str) -> list[NewsRecord]:
    try:
        root = fromstring(xml)
    except (ParseError, DefusedXmlException) as exc:
        raise ProviderError(f"rss:{feed.id}", "invalid XML") from exc
    out: list[NewsRecord] = []
    items = root.findall("./channel/item") or root.findall(f"{ATOM}entry")
    for it in items:
        if it.tag == "item":
            title, link = it.findtext("title"), it.findtext("link")
            when = _date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"))
            guid, summary = it.findtext("guid") or link, it.findtext("description")
            cats = tuple(c.text.strip().lower() for c in it.findall("category") if c.text)
        else:
            title = it.findtext(f"{ATOM}title")
            el = it.find(f"{ATOM}link")
            link = el.get("href") if el is not None else None
            when = _date(it.findtext(f"{ATOM}updated") or it.findtext(f"{ATOM}published"))
            guid, summary = it.findtext(f"{ATOM}id") or link, it.findtext(f"{ATOM}summary")
            cats = ()
        link = (link or "").strip()
        if not title or not link or when is None or urlsplit(link).scheme not in ("http", "https"):
            continue  # an item without a date or link is skipped, never back-filled
        ext = (guid or link).strip()
        if len(ext) > 200:
            ext = hashlib.sha256(ext.encode()).hexdigest()
        out.append(NewsRecord(source=f"rss:{feed.id}", external_id=ext, published_at=when,
                              headline=clean_text(title, 400) or "", url=link,
                              summary=clean_text(summary), publisher=feed.name,
                              categories=tuple(dict.fromkeys(feed.categories + cats))))
    return out


class RssNews(NewsProvider):
    terms_note = "Public-domain U.S. government releases; headline, summary and link stored."

    def __init__(self, feed: Feed, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.feed = feed
        self.id, self.name = f"rss:{feed.id}", feed.name
        parts = urlsplit(feed.url)
        self._path = parts.path + (f"?{parts.query}" if parts.query else "")
        self.http = ProviderHTTP(self.id, f"{parts.scheme}://{parts.netloc}", transport=transport,
                                 headers={"User-Agent": USER_AGENT,
                                          "Accept": ACCEPT},
                                 limiter=TokenBucket.per_minute(6))

    async def fetch(self, since: datetime | None) -> list[NewsRecord]:
        items = parse_feed(self.feed, await self.http.get_text(self._path))
        return [i for i in items if since is None or i.published_at > since]

    async def aclose(self) -> None:
        await self.http.aclose()
