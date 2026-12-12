"""Migrations must round-trip (downgrade then upgrade) on a scratch database."""

import asyncio
import os
import subprocess
import sys

import asyncpg

from .conftest import BACKEND, DB_URL


def test_downgrade_and_upgrade_roundtrip():
    scratch = DB_URL.rsplit("/", 1)[0] + "/traderview_migtest"
    admin = DB_URL.replace("+asyncpg", "")

    async def recreate():
        conn = await asyncpg.connect(admin)
        await conn.execute("DROP DATABASE IF EXISTS traderview_migtest")
        await conn.execute("CREATE DATABASE traderview_migtest")
        await conn.close()

    asyncio.run(recreate())
    env = os.environ | {"ALEMBIC_DATABASE_URL": scratch}
    for args in (["upgrade", "head"], ["downgrade", "base"], ["upgrade", "head"]):
        subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                       check=True, capture_output=True, timeout=120)
