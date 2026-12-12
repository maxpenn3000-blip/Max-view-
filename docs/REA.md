# REA (optional engineering tool), local setup

TraderView does **not** depend on REA. It is an optional reverse-engineering MCP server for
Claude Code on your own computer (owner's decision). Version pinned: `rea-agents@7.0.0`
(npm integrity `sha512-aIQx6EVG94lYF0B6CR9LZY0Su+rfhekljIgEdCrAvB/YwIeL9heJYgDDXvKn/2XIbuggNLAs512JmWmAodGMng==`).

Requirements: Node.js `^22.23.4`, `^24.22.1` or `>=26.12.1`.

## Recommended: register for this project only

Run these from a trusted folder **outside** the repository:

```bash
npm install -g rea-agents@7.0.0          # ~200 MB
REA_ENTRY="$(npm root -g)/rea-agents/scripts/rea.mjs"
cd /path/to/Max-view-                     # then register at Claude Code's local scope
claude mcp add --scope local rea -- "$(command -v node)" "$REA_ENTRY" mcp
claude mcp list                           # should list "rea"
```

Restart Claude Code in the project, then ask it to list REA's tools to verify.
Don't use `--scope project`: it writes `.mcp.json` into the repo.

Remove: `claude mcp remove --scope local rea` (from the project folder).

## What we use it for

- `rea audit-release-exposure` on `frontend/dist`, as a second check (after
  `scripts/check-bundle-secrets.sh`) that no credentials or internal hosts ship to the browser.
- Inspecting compiled third-party packages we ship when source isn't available.
- **Not** for TradingView's proprietary app: its terms prohibit reverse engineering.
