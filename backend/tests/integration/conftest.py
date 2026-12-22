"""End-to-end fixtures: a real uvicorn server, a real worker *process*, Postgres and Redis.

Requires TEST_DATABASE_URL and TEST_REDIS_URL; skipped otherwise.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from app.core.config import Settings
from app.core.security import hash_password

BACKEND = Path(__file__).resolve().parents[2]
PASSWORD = "integration-test-password"
FAKE_OANDA_TOKEN = "oanda-token-that-must-never-leak-123"
FAKE_OANDA_ACCOUNT = "101-004-0000000-001"

DB_URL = os.environ.get("TEST_DATABASE_URL")
REDIS_URL = os.environ.get("TEST_REDIS_URL")

pytestmark = pytest.mark.integration


def pytest_collection_modifyitems(items):
    if not (DB_URL and REDIS_URL):
        skip = pytest.mark.skip(reason="TEST_DATABASE_URL / TEST_REDIS_URL not set")
        for item in items:
            if "integration" in str(item.fspath):
                item.add_marker(skip)


def _env() -> dict[str, str]:
    return os.environ | {
        "TV_DATABASE_URL": DB_URL or "", "TV_REDIS_URL": REDIS_URL or "",
        "TV_SECRET_KEY": "s" * 48, "TV_OWNER_PASSWORD_HASH": hash_password(PASSWORD),
        "TV_WORKER_HEARTBEAT_SECONDS": "0.5", "TV_WORKER_STALE_AFTER_SECONDS": "5",
        "TV_LOGIN_ATTEMPTS_PER_MINUTE": "1000",
        # Deterministic tests drive their own QuoteHub; the shared worker stays quiet.
        "TV_WORKER_QUOTES": "false",
        "TV_WORKER_SCANNER": "false",
        "TV_WORKER_NEWS": "false",
        "TV_WORKER_PAPER": "false",
        "TV_OANDA_API_TOKEN": FAKE_OANDA_TOKEN, "TV_OANDA_ACCOUNT_ID": FAKE_OANDA_ACCOUNT,
        "ALEMBIC_DATABASE_URL": DB_URL or "",
    }


def _run(*args: str) -> None:
    subprocess.run([sys.executable, *args], cwd=BACKEND, env=_env(), check=True,
                   capture_output=True, timeout=120)


@pytest.fixture(scope="session")
def migrated_db():
    import asyncio

    import asyncpg

    async def reset():
        conn = await asyncpg.connect(DB_URL.replace("+asyncpg", ""))
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.close()

    asyncio.run(reset())
    _run("-m", "alembic", "upgrade", "head")
    _run("-m", "app.catalog.sync")
    return DB_URL


@pytest.fixture(scope="session")
def worker_process(migrated_db):
    proc = subprocess.Popen([sys.executable, "-m", "app.worker.main"], cwd=BACKEND, env=_env(),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    yield proc
    proc.terminate()
    proc.wait(timeout=10)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def server(migrated_db, worker_process):
    os.environ.update({k: v for k, v in _env().items() if k.startswith("TV_")})
    from app.main import create_app

    settings = Settings()
    app = create_app(settings)
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{base}/api/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        raise RuntimeError("API server did not start")
    yield base
    srv.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def anon(server):
    with httpx.Client(base_url=server, timeout=10) as c:
        yield c


@pytest.fixture
def client(server):
    with httpx.Client(base_url=server, timeout=10) as c:
        r = c.post("/api/auth/login", json={"password": PASSWORD})
        assert r.status_code == 200, r.text
        yield c


@pytest.fixture(autouse=True)
def _fresh_detection_memo():
    """Tests truncate tables; the in-process 'already written' memo must not outlive them."""
    from app.services.detections import forget_written

    forget_written()
    yield
    forget_written()
