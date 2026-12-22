"""Same-origin enforcement for state-changing requests and WebSocket handshakes.

The session cookie is SameSite=Strict, but "site" ignores the port: any page served from
another port on the same host (another local dev server, a compromised local tool) is
same-site, so the browser still attaches the cookie. JSON routes are already safe (a
cross-origin page can't send ``application/json`` without a CORS preflight, which this API
never grants), but raw-body and body-less endpoints are reachable with "simple" requests.
This check closes that for every route at once.

Rule, for unsafe methods (and the WebSocket handshake):
* ``Sec-Fetch-Site`` (sent by all current browsers) must be ``same-origin`` or ``none``
  (typed URL / non-page context);
* otherwise, if ``Origin`` is present, its host:port must equal the request's ``Host``;
* requests with neither header are not from a browser page (curl, tests, the worker); they
  still need the session cookie like everything else.
"""

from __future__ import annotations

from collections.abc import Mapping
from urllib.parse import urlsplit

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def cross_origin_reason(method: str, headers: Mapping[str, str],
                        extra_origins: frozenset[str] = frozenset()) -> str | None:
    """Why this request must be refused, or None if it may proceed."""
    if method.upper() in SAFE_METHODS:
        return None
    site = headers.get("sec-fetch-site")
    if site is not None:
        if site in ("same-origin", "none"):
            return None
        origin = headers.get("origin")
        if origin and origin in extra_origins:
            return None
        return f"cross-origin request refused (Sec-Fetch-Site: {site})"
    origin = headers.get("origin")
    if origin is None:
        return None
    if origin in extra_origins:
        return None
    if origin == "null":
        return "cross-origin request refused (opaque origin)"
    host = headers.get("host", "")
    if urlsplit(origin).netloc.lower() != host.lower():
        return f"cross-origin request refused (Origin {origin} does not match {host})"
    return None
