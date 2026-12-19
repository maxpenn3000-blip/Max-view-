"""News contract: each adapter returns headline records; storage and polling live in services."""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from html import unescape

SUMMARY_MAX = 600
_TAGS = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


@dataclass(frozen=True)
class NewsRecord:
    source: str  # adapter id, e.g. "alpaca" or "rss:fed_press"
    external_id: str
    published_at: datetime  # timezone-aware
    headline: str
    url: str
    summary: str | None = None
    author: str | None = None
    publisher: str | None = None  # the original publisher, e.g. "benzinga"
    symbols: tuple[str, ...] = ()  # raw tickers as the source tagged them
    categories: tuple[str, ...] = field(default_factory=tuple)

    @property
    def id(self) -> str:
        return hashlib.sha256(f"{self.source}\x1f{self.external_id}".encode()).hexdigest()


def clean_text(raw: str | None, limit: int = SUMMARY_MAX) -> str | None:
    """Plain text from an HTML fragment: tags dropped, entities decoded, whitespace collapsed."""
    if not raw:
        return None
    text = _WS.sub(" ", unescape(_TAGS.sub(" ", raw))).strip()
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class NewsProvider(ABC):
    id: str
    name: str
    terms_note: str

    @abstractmethod
    async def fetch(self, since: datetime | None) -> list[NewsRecord]:
        """Newest items, optionally only those published after `since`. Raises ProviderError."""

    async def aclose(self) -> None:  # noqa: B027 - optional hook
        pass
