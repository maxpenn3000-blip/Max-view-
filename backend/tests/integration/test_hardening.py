"""M7 hardening against a real uvicorn server: same-origin enforcement (HTTP + WebSocket),
server-side session revocation."""

from __future__ import annotations

import httpx
import pytest
import websockets

from .conftest import PASSWORD

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _note(client) -> int:
    r = client.post("/api/journal/notes", json={"title": "origin test", "body": "x"})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_cross_origin_writes_are_refused_even_with_the_cookie(server, client):
    """Regression: a page on another port of the same host is 'same-site', so the
    SameSite=Strict cookie was attached and a text/plain image upload succeeded (201)."""
    entry = _note(client)
    url = f"/api/journal/entries/{entry}/images"
    other_port = {"Origin": "http://127.0.0.1:3000", "Sec-Fetch-Site": "same-site",
                  "Content-Type": "text/plain"}
    r = client.post(url, content=PNG, headers=other_port)
    assert r.status_code == 403 and "cross-origin" in r.json()["detail"]
    # older browsers without Sec-Fetch-*: the Origin must match the Host
    r = client.post(url, content=PNG, headers={"Origin": "http://evil.example",
                                               "Content-Type": "image/png"})
    assert r.status_code == 403
    r = client.post(url, content=PNG, headers={"Origin": "null", "Content-Type": "image/png"})
    assert r.status_code == 403
    # body-less state changes are covered too
    assert client.post("/api/risk/lockout", json={"note": "x"},
                       headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    # the app's own page, and non-browser clients, still work
    host = server.removeprefix("http://")
    same = {"Origin": server, "Sec-Fetch-Site": "same-origin", "Content-Type": "image/png",
            "Host": host}
    assert client.post(url, content=PNG, headers=same).status_code == 201
    assert client.post(url, content=PNG,
                       headers={"Origin": server, "Content-Type": "image/png"}).status_code == 201
    assert client.post(url, content=PNG, headers={"Content-Type": "image/png"}).status_code == 201
    # reads are unaffected (they change nothing)
    assert client.get("/api/journal", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


async def test_cross_origin_websocket_is_refused(server, client):
    url = server.replace("http", "ws") + "/ws/events"
    cookie = f"tv_session={client.cookies['tv_session']}"
    with pytest.raises(websockets.InvalidStatus) as exc:
        async with websockets.connect(url, additional_headers={
                "Cookie": cookie, "Origin": "http://127.0.0.1:3000"}):
            pass
    assert exc.value.response.status_code == 403
    async with websockets.connect(url, additional_headers={"Cookie": cookie,
                                                           "Origin": server}) as ws:
        assert '"hello"' in await ws.recv()


def _login(server) -> httpx.Client:
    c = httpx.Client(base_url=server, timeout=10)
    assert c.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
    return c


def test_logout_revokes_the_session_server_side(server):
    c = _login(server)
    stolen = c.cookies["tv_session"]
    assert c.post("/api/auth/logout").status_code == 200
    thief = httpx.Client(base_url=server, cookies={"tv_session": stolen}, timeout=10)
    assert thief.get("/api/paper/account").status_code == 401
    assert thief.get("/api/auth/me").json() == {"authenticated": False}
    c.close()
    thief.close()


def test_sign_out_everywhere_invalidates_every_existing_session(server):
    a, b = _login(server), _login(server)
    assert b.get("/api/paper/account").status_code == 200
    assert a.post("/api/auth/logout-all").status_code == 200
    assert b.get("/api/paper/account").status_code == 401
    fresh = _login(server)  # signing in again works
    assert fresh.get("/api/paper/account").status_code == 200
    for c in (a, b, fresh):
        c.close()


def test_journal_works_on_a_fresh_install(server):
    """Found in M7: a note before the Paper page had ever been opened returned 409."""
    c = _login(server)
    assert c.get("/api/journal").status_code == 200
    _note(c)  # first request of the install touches only the journal
    c.close()
