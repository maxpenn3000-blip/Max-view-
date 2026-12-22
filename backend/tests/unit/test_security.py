from app.core.security import hash_password, issue_session, verify_password, verify_session

SECRET = "x" * 40


def test_password_roundtrip():
    h = hash_password("correct horse battery")
    assert h.startswith("scrypt$")
    assert verify_password("correct horse battery", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", "garbage")


def test_hashes_are_salted():
    assert hash_password("same") != hash_password("same")


def test_session_valid_until_expiry():
    tok = issue_session(SECRET, 60, now=1000)
    assert verify_session(tok, SECRET, now=1059)
    assert not verify_session(tok, SECRET, now=1061)


def test_session_rejects_tampering_and_wrong_key():
    tok = issue_session(SECRET, 60, now=1000)
    payload, sig = tok.split(".")
    assert not verify_session(f"{payload}x.{sig}", SECRET, now=1000)
    assert not verify_session(tok, "y" * 40, now=1000)
    assert not verify_session("not-a-token", SECRET)


# ---------------------------------------------------------------- secrets never reach logs
async def test_provider_keys_in_request_urls_are_redacted_from_logs(caplog) -> None:
    """FRED takes its key as a query parameter, and httpx logs every request URL at INFO."""
    import logging
    from datetime import UTC, datetime

    import httpx

    from app.core.logging import configure_logging
    from app.domain import Timeframe
    from app.marketdata.adapters.fred import FredProvider

    configure_logging()
    secret = "f00dfeedcafe0123456789abcdef0123"
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"observations": []}))
    p = FredProvider(secret, transport=transport)
    with caplog.at_level(logging.DEBUG):
        await p.get_line_series("DGS10", Timeframe("1D"), datetime(2026, 1, 1, tzinfo=UTC),
                                datetime(2026, 2, 1, tzinfo=UTC))
        logging.getLogger("anything").warning("Authorization: Bearer %s token=%s", secret, secret)
    await p.aclose()
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "series/observations" in text  # the request is still logged, just redacted
    assert secret not in text


def test_redaction_covers_common_secret_shapes() -> None:
    from app.core.logging import redact

    assert redact("GET https://x/y?series_id=A&api_key=abc123&file_type=json") == \
        "GET https://x/y?series_id=A&api_key=***&file_type=json"
    assert redact("Authorization: Bearer abc.def") == "Authorization: Bearer ***"
    assert redact("APCA-API-SECRET-KEY: s3cr3t") == "APCA-API-SECRET-KEY: ***"
    assert redact("postgresql+asyncpg://traderview:pw@db:5432/x") == \
        "postgresql+asyncpg://traderview:***@db:5432/x"
    assert redact("plain message, BTC/USD 45000") == "plain message, BTC/USD 45000"


def test_origin_rule() -> None:
    from app.api.origin import cross_origin_reason as why

    assert why("GET", {"sec-fetch-site": "cross-site"}) is None  # reads change nothing
    assert why("POST", {"sec-fetch-site": "same-origin"}) is None
    assert why("POST", {"sec-fetch-site": "none"}) is None
    assert why("POST", {"sec-fetch-site": "same-site", "origin": "http://localhost:3000"})
    assert why("DELETE", {"sec-fetch-site": "cross-site"})
    assert why("WEBSOCKET", {"origin": "http://localhost:3000", "host": "localhost:8080"})
    assert why("WEBSOCKET", {"origin": "http://localhost:8080", "host": "localhost:8080"}) is None
    assert why("POST", {"origin": "null", "host": "x"})
    assert why("POST", {}) is None  # not a browser page: still needs the session cookie
    allowed = frozenset({"http://localhost:5173"})
    assert why("POST", {"sec-fetch-site": "same-site", "origin": "http://localhost:5173"},
               allowed) is None


def test_one_client_cannot_lock_the_owner_out() -> None:
    from app.api.ratelimit import LoginLimiter

    lim = LoginLimiter(per_client_per_minute=3, global_per_minute=5)
    assert all(lim.try_acquire("203.0.113.9") for _ in range(3))
    assert not lim.try_acquire("203.0.113.9")  # the attacker is throttled...
    assert lim.try_acquire("198.51.100.7")  # ...the owner, elsewhere, is not
    assert lim.try_acquire("198.51.100.8")
    assert not lim.try_acquire("198.51.100.9")  # global ceiling bounds hashing work
