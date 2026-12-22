# TraderView: security review (Milestone 7)

Scope: the whole stack as shipped (FastAPI API, worker, nginx, PostgreSQL/TimescaleDB, Redis,
Docker Compose, CI) for its intended use: **one owner, on their own machine or a private
server, paper trading only**. Reviewed 2026-12-22. Each finding below was reproduced against
the running stack or with a failing test *before* it was fixed, and re-checked after.

## Findings fixed

| # | Finding | Impact | Fix | Evidence |
|---|---|---|---|---|
| 1 | **Provider key written to logs.** FRED takes its key as a query parameter, and httpx logs every request URL at INFO, so `api_key=…` reached stdout and `docker compose logs`. | Key disclosure to anyone with log access or a shared log file | Every log record is redacted before any handler sees it (record factory + redacting formatter): key/token/secret/password parameters, `Authorization`, vendor key headers, `user:password@` in URLs | `test_provider_keys_in_request_urls_are_redacted_from_logs` failed on the old code (key present), passes now |
| 2 | **Cross-origin writes from other local ports.** The cookie is `SameSite=Strict`, but browsers treat every port on a host as the same *site*. A page on any other localhost port could send "simple" (`text/plain`/body-less) requests with your cookie. | A malicious or compromised local web page could add journal screenshots, trigger body-less actions, open the event socket | Middleware refuses state-changing requests unless `Sec-Fetch-Site` is `same-origin`/`none`, or `Origin` matches `Host`; the WebSocket handshake checks the same. nginx forwards the port in `Host` | Live probe: text/plain image upload from `Origin: http://127.0.0.1:3000` returned **201** before, **403** after; `test_hardening.py` |
| 3 | **Logout didn't end the session.** Tokens were stateless; logout only deleted the cookie, so a copied cookie worked for up to 12 h. | Session theft outlives logout | Logout revokes the token in Redis until its expiry; new **Sign out everywhere** invalidates every earlier token; checks fail closed if Redis is unreachable | Live: copied cookie after logout **200 → 401**; e2e check; integration tests |
| 4 | **One global login limit.** 10 attempts/min shared by everyone: on a reachable server anyone could keep you locked out. | Denial of the owner's login | Per-client bucket (10/min) plus a global ceiling (120/min) that bounds password-hashing CPU. Client address resolved by nginx from trusted private hops only (client-sent `X-Forwarded-For`/`X-Real-IP` are ignored) | Unit test; live behind Caddy: spoofed headers ignored, real peer recorded in the audit log |
| 5 | **nginx header inheritance.** `add_header` in the `/assets/` block silently dropped all security headers from JavaScript responses. | No `nosniff`/CSP on scripts | Headers moved to one snippet included at server level and in every location that adds headers | Live: asset response now carries `nosniff` + CSP |
| 6 | **CSP allowed sockets to any host** (`connect-src 'self' ws: wss:`). | Weaker exfiltration barrier if script injection ever happened | `connect-src 'self'`; added `script-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `form-action 'self'`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; HSTS on the VPS front | e2e: 53/53, no console (CSP) errors |
| 7 | **Journal screenshots over 1 MB failed** (nginx default body limit) although the API promises 5 MB. | Functional bug | 6 MB allowed on the upload route only; 1 MB everywhere else | Live: 2 MB upload **413 → 201** |
| 8 | **Containers ran with more privilege than needed.** nginx ran as root; no capability limits; writable filesystems; unbounded logs. | Larger blast radius if a service were compromised | Unprivileged nginx (uid 101); `cap_drop: ALL` and `no-new-privileges` everywhere; read-only root filesystems for api, worker and web; log rotation (10 MB × 5) | Live: `id` → uid 101 / 999; writes to `/app` fail with "Read-only file system" |
| 9 | **Unpinned Python dependencies** in the image (version ranges). | Unreviewed versions on rebuild | `backend/constraints.txt` pins the audited set; the image and CI install with it; CI runs `pip-audit` and `npm audit` | pip-audit: no known vulnerabilities (47 packages); npm audit: 0 |
| 10 | **Journal unusable on a fresh install** until the Paper page had been opened (409). Found by the new tests. | Functional bug | Journal routes create the paper account on first use, like the paper routes | `test_hardening.py` failed on it |

## Reviewed, no change needed

- **Passwords**: scrypt (n=2¹⁴, r=8, p=1) with a random salt; constant-time comparison.
  Minimum 10 characters at setup.
- **Sessions**: HMAC-SHA256-signed, constant-time verification, 12 h expiry, cookie
  `HttpOnly; SameSite=Strict` (+ `Secure` in VPS mode).
- **Every API route requires the session** except health and login (checked per router;
  integration test `auth required`). OpenAPI docs are disabled in production.
- **SQL**: all queries go through SQLAlchemy with bound parameters; no SQL is built from strings.
- **Errors** never return stack traces; provider errors carry exception *type names*, not URLs.
- **Uploads**: type decided by magic bytes (PNG/JPEG/WebP only), 5 MB and 12 per entry, served
  back with `Content-Security-Policy: sandbox` and `nosniff`.
- **Credentials** stay server-side; `scripts/check-bundle-secrets.sh` scans the built frontend
  (passes). Settings shows only *whether* a key is set.
- **Paper only**: no broker code; tests fail the build if an order route appears outside
  `/api/paper` and `/api/risk`, or if `execution/`/`risk/` gain a network client. The risk
  audit table is append-only at the database level (trigger), and survives backup/restore.
- **Network exposure** (local mode): only nginx (`127.0.0.1:8080`) and Postgres
  (`127.0.0.1:5432`, for local tools) are published, both loopback-only. Redis, the API and
  the worker have no published ports. VPS mode publishes only Caddy (80/443).

## Residual risks (accepted or yours to decide)

- **Single factor.** One owner password, no 2FA. On a server, put TraderView on a private
  network (Tailscale/WireGuard) rather than the open internet: that is also what the free
  market-data terms expect (personal, non-redistributed use). See `docs/DEPLOYMENT.md`.
- **Redis has no password.** It is reachable only inside the Compose network.
- **Local HTTP.** In local mode traffic is plain HTTP over loopback; nothing leaves the
  machine. Use VPS mode (HTTPS) for any remote access.
- **Someone already on your computer** (same user account) is out of scope: they can read
  `.env` and the database directly.
- **Backups are not encrypted** by the script (it sets 0600/0700 permissions). Encrypt them
  if they leave the machine (e.g. `age` or `gpg`).
- **Session lifetime** is 12 h (`TV_SESSION_TTL_HOURS`). Shorter is safer, longer is more
  convenient.
- Browser support: the `connect-src 'self'` WebSocket rule needs a current browser (all
  current Chrome, Edge, Firefox and Safari releases).

## How to re-check

```bash
cd backend && .venv/bin/pytest tests/unit/test_security.py tests/integration/test_hardening.py
.venv/bin/lint-imports && ../scripts/check-bundle-secrets.sh
pip-audit -r constraints.txt --no-deps --disable-pip ; (cd ../frontend && npm audit)
```
