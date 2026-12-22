# TraderView: deployment guide

TraderView is a private, single-user terminal. Run it **on your own computer** (simplest), or
on a **server you reach over a private network**. A public HTTPS setup is included for
completeness. All execution is paper-only in every mode.

Requirements: Docker with the Compose plugin (Docker Desktop on macOS/Windows, Docker Engine on
Linux), about 2 GB RAM and 2 GB disk to start. On Windows, run the commands in WSL2.

---

## 1. Local (your computer)

```bash
git clone <your repo> traderview && cd traderview
./scripts/init-env.sh            # random secrets + your owner password (stored as a hash) in .env
docker compose up -d --build     # db, redis, api (runs migrations), worker, web
open http://127.0.0.1:8080       # or type it in your browser
```

- Everything binds to `127.0.0.1`: nothing is reachable from other machines.
- Market-data keys (all optional, free tiers) go in `.env` on this machine only, then
  `docker compose up -d`. Settings shows which ones are active. Crypto works without keys.
- `.env` is created with permissions 600 and is git-ignored. Never commit it or paste it.

**Status / health**

```bash
docker compose ps                      # all services "Up", api "healthy"
curl -s http://127.0.0.1:8080/api/health/ready    # {"status":"ready",...}
docker compose logs -f worker          # quotes, scanner, news (secrets are redacted in logs)
```

The Dashboard shows the worker heartbeat and each data source's state.

## 2. Updating

```bash
./scripts/backup.sh                    # always back up first
git pull
docker compose up -d --build           # the api applies new database migrations on start
```

To roll back: check out the previous version, rebuild, and if a migration changed the data,
restore the backup you just took (section 3).

## 3. Backups and restore

What matters lives in PostgreSQL: paper account, orders, fills, risk audit, journal (including
screenshots), layouts, alerts and the detection audit. Redis holds only caches and live state.

```bash
./scripts/backup.sh                    # -> backups/traderview-<UTC time>.dump (+ .sha256)
./scripts/backup.sh --skip-candles     # smaller: leaves out the candle cache (re-fetchable)
KEEP=30 BACKUP_DIR=/path/to/disk ./scripts/backup.sh

./scripts/restore.sh --verify backups/traderview-….dump   # test-restore into a scratch DB
./scripts/restore.sh --yes    backups/traderview-….dump   # replace the live DB
```

- Each backup is checked with `pg_restore --list` before it is kept, and gets a SHA-256 file.
  The newest 14 are kept by default.
- `--yes` stops the api and worker, restores into a new database, then swaps it in. The
  previous database is kept as `traderview_previous` until the next restore.
- Run `--verify` now and then: a backup is only proven once it has been restored.
- Backups contain your journal. Keep them private; encrypt them if they leave the machine
  (e.g. `age -p backups/….dump > ….dump.age`).

**Schedule daily backups**

- Linux/macOS (`crontab -e`): `15 3 * * * cd /path/to/traderview && ./scripts/backup.sh --skip-candles >> backups/backup.log 2>&1`
- Windows: Task Scheduler running `wsl -e bash -lc "cd ~/traderview && ./scripts/backup.sh --skip-candles"`.
- On a server, also copy `backups/` off the machine (another disk, NAS, or encrypted cloud storage).

## 4. Password and secrets

- **Change the owner password:** `./scripts/set-password.sh && docker compose up -d api`, then
  Settings → **Sign out everywhere** to end existing sessions.
- **Sign out everywhere** (Settings) revokes every session on every device immediately.
- **Rotate the session key** (also signs everyone out): replace `TV_SECRET_KEY` in `.env` with
  the output of `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`, then
  `docker compose up -d api worker`.
- **Rotate a provider key:** create a new key at the provider, put it in `.env`,
  `docker compose up -d api worker`, then revoke the old key at the provider.
- The database password (`POSTGRES_PASSWORD`) is only used inside the Compose network; changing
  it on an existing database also needs `ALTER USER traderview PASSWORD '…'` in psql.

## 5. Server (VPS)

Pick a small Linux VPS (2 vCPU / 4 GB is plenty), install Docker, create a non-root user in the
`docker` group, and keep the OS updated (`unattended-upgrades` on Debian/Ubuntu). Then choose
**one** of these:

### 5a. Private network: recommended

Reach the server only over Tailscale (or WireGuard). Nothing is exposed to the internet, which
also fits the free data providers' personal-use terms.

```bash
# on the server, after installing Tailscale and joining your tailnet:
TV_BIND=$(tailscale ip -4) docker compose up -d --build
# from your devices on the same tailnet: http://<server-tailscale-ip>:8080
```

Traffic is encrypted by WireGuard. For an HTTPS URL as well, use `tailscale serve`:
`tailscale serve --bg 8080` (keep `TV_BIND=127.0.0.1`), then set `TV_COOKIE_SECURE=true` in `.env`
and `docker compose up -d api`.

Firewall: allow only SSH (and Tailscale) inbound, e.g. `ufw default deny incoming && ufw allow OpenSSH && ufw enable`.

### 5b. Public HTTPS

Only if you need access from devices you can't put on a private network. Point a DNS record
(`trader.example.com`) at the server, then:

```bash
TV_DOMAIN=trader.example.com \
  docker compose -f docker-compose.yml -f deploy/compose.vps.yml up -d --build
```

This adds Caddy, which gets and renews certificates automatically, redirects HTTP to HTTPS and
sends HSTS. It also turns on `Secure` cookies and removes the published database and web ports,
so only 80/443 are reachable. Firewall: `ufw allow OpenSSH && ufw allow 80,443/tcp && ufw allow 443/udp && ufw enable`.

What protects it: a long owner password (use a password manager), per-client login limiting
(10/min) with an audit log of attempts (`audit_log` table), server-side session revocation, and
same-origin checks on every state-changing request. There is no 2FA. Read
`docs/SECURITY.md` → *Residual risks* before choosing this option.

Verified in this milestone with Caddy's internal certificate on `localhost`: HTTP→HTTPS
redirect, HSTS, `Secure; HttpOnly; SameSite=Strict` cookie, API and live WebSocket quotes over
HTTPS, cross-origin writes refused, spoofed client-address headers ignored.

## 6. Troubleshooting

| Symptom | Check |
|---|---|
| Dashboard: worker heartbeat stale | `docker compose logs worker`; `docker compose restart worker` |
| A market shows "no connected source" | its key isn't in `.env` or the free tier doesn't cover it (Settings lists sources) |
| "too many login attempts" | wait a minute (10 attempts per minute per address) |
| Logged out after a restart | expected after rotating `TV_SECRET_KEY` or "Sign out everywhere" |
| Disk filling | `docker system df`; logs are capped at 50 MB per service; prune old images with `docker image prune` |
| Restore refused: checksum mismatch | the dump is damaged; use an older backup |
