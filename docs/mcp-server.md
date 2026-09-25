# MCP Server

SaturnZap includes a built-in [Model Context Protocol](https://modelcontextprotocol.io/)
(MCP) server that exposes its full functionality as tools for AI agents. Any
MCP-compatible client — Claude Desktop, Cursor, VS Code, or custom agents — can connect
and manage a Lightning wallet directly.

---

## How It Works

The MCP server runs locally over **stdio** (standard input/output). No network ports,
no HTTP, no authentication tokens. The agent process spawns `sz mcp` as a child process
and communicates via JSON-RPC over stdin/stdout.

On startup, the server automatically:

1. Loads the encrypted seed using `SZ_PASSPHRASE`
2. Starts the LDK Lightning node
3. Syncs wallet state via Esplora
4. Exposes 25 tools for the agent to call

On shutdown, the node is stopped gracefully.

---

## Setup

### Claude Desktop

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "saturnzap": {
      "command": "sz",
      "args": ["mcp"],
      "env": {
        "SZ_PASSPHRASE": "your-passphrase"
      }
    }
  }
}
```

### Cursor

Add to Cursor's MCP settings:

```json
{
  "mcpServers": {
    "saturnzap": {
      "command": "sz",
      "args": ["mcp"],
      "env": {
        "SZ_PASSPHRASE": "your-passphrase"
      }
    }
  }
}
```

### VS Code (GitHub Copilot)

Add to `.vscode/mcp.json` in your workspace:

```json
{
  "servers": {
    "saturnzap": {
      "command": "sz",
      "args": ["mcp"],
      "env": {
        "SZ_PASSPHRASE": "your-passphrase"
      }
    }
  }
}
```

### Custom / Programmatic

Use the standalone entry point:

```bash
sz-mcp
```

Or from Python:

```python
from saturnzap.mcp_server import serve
serve()  # blocks, communicates over stdio
```

---

## Environment Variables

| Variable | Purpose | Default |
|---|---|---|
| `SZ_PASSPHRASE` | **Required.** Decrypts the seed file. | — |
| `SZ_MCP_MAX_SPEND_SATS` | Hard per-request amount-plus-fee ceiling across spending tools. | `1000` sats |
| `SZ_MCP_DAILY_SPEND_SATS` | Persistent rolling 24-hour ceiling. | `10000` sats |
| `SZ_MCP_ALLOWED_TOOLS` | Optional comma-separated tool allowlist; empty denies all. | All tools |
| `SZ_MCP_MNEMONIC_BACKUP` | New private backup path, configured by the operator. | Required for new wallets |
| `SZ_MCP_ALLOW_SWEEP` | Allow explicit `sweep=true`; does not bypass budgets. | Disabled |
| `SZ_PRETTY` | Set to `1` for pretty-printed JSON (rarely needed for MCP). | `0` |
| `SZ_REGION` | Force a specific LQWD region (e.g. `JP`, `CA`). | `AI` on mainnet (LQWD-AI-Grid, LSPS1/LSPS2 JIT); use `NEAREST` for timezone-based fallback |

---

## Tool Reference

### Lifecycle

| Tool | Description |
|---|---|
| `is_initialized` | Check if the wallet has been initialized. |
| `init_wallet` | Generate a seed, write the operator-configured private backup, and start the node. Returns `backup_path`, never the mnemonic. |
| `setup_wallet` | Idempotent setup: init (if needed), open firewall, detect host. |
| `get_status` | Node pubkey, sync state, block height, timestamps. |
| `get_connect_info` | Connection URI (`pubkey@host:port`) for sharing with other wallets. |
| `stop_node` | Stop the Lightning node gracefully. |

### Wallet

| Tool | Description |
|---|---|
| `new_onchain_address` | Generate a new on-chain receive address. |
| `get_balance` | On-chain + Lightning balances with per-channel breakdown. |
| `send_onchain` | Send an explicit amount. Sweeps require `sweep=true` and operator permission. Bounded policies require on-chain opt-in. |

### Peers

| Tool | Parameters | Description |
|---|---|---|
| `connect_peer` | `node_id`, `address` | Connect to a Lightning peer. |
| `disconnect_peer` | `node_id` | Disconnect a peer. |
| `list_peers` | — | List all connected/persisted peers. |

### Channels

| Tool | Parameters | Description |
|---|---|---|
| `list_channels` | — | List all channels with capacity info. |
| `open_channel` | `node_id`, `address`, `amount_sats`, `announce` | Open a channel. `announce=None` (default) uses the auto gate (announce iff the node is reachable from the internet on mainnet). Pass `True`/`False` to override. Returns `announce` and `announce_reason` in the response. Returns `CHANNEL_REJECTED` if peer rejects (e.g. below minimum size). |
| `close_channel` | `channel_id`, `counterparty_node_id`, `force` | Close a channel. |

### Payments

| Tool | Parameters | Description |
|---|---|---|
| `create_invoice` | `amount_sats`, `memo`, `expiry_secs` | Create a BOLT11 invoice. `amount_sats=0` for variable amount. |
| `pay_invoice` | `invoice`, `max_sats` | Pay a BOLT11 invoice with optional spending cap. |
| `keysend` | `pubkey`, `amount_sats` | Send a spontaneous payment. |
| `list_transactions` | `limit` | List recent payment history. |

### L402

| Tool | Parameters | Description |
|---|---|---|
| `l402_fetch` | `url`, `method`, `body`, `max_sats` | Fetch a URL with L402 auto-pay. If HTTP 402, pays invoice and retries. |

### Liquidity

| Tool | Parameters | Description |
|---|---|---|
| `liquidity_status` | — | Channel health scores and recommendations. |
| `request_inbound` | `amount_sats`, `region` | Request inbound liquidity from LQWD. |
| `list_lqwd_nodes` | `region` | List available LQWD nodes (18 regions). |

### Backup & Restore

| Tool | Parameters | Description |
|---|---|---|
| `backup_wallet` | `output_path` | Create an encrypted backup of the wallet (mnemonic + peers + L402 tokens). |
| `restore_wallet` | `input_path` | Restore a wallet from an encrypted backup. |

---

## Spending Controls

### Per-request caps

The `pay_invoice` and `l402_fetch` tools accept `max_sats` to tighten the operator's
ceiling. Amount and routing fees must fit within it. Keysend and other spending
tools also enforce the shared policy, including when forwarded to a daemon.

### Global cap

MCP defaults to 1,000 sats per request and 10,000 sats per rolling 24 hours.
`SZ_MCP_MAX_SPEND_SATS` and `SZ_MCP_DAILY_SPEND_SATS` change these operator limits.
Wallet-wide `SZ_MAX_SPEND_SATS` and `SZ_DAILY_SPEND_SATS` can only tighten them.
Reservations survive restarts and ambiguous outcomes remain charged. On-chain
and channel operations require explicit operator permission under bounded policy.
See [Spending Policy](configuration.md#spending-policy) for fee accounting,
reconciliation, and conservative on-chain exposure rules.

```json
{
  "mcpServers": {
    "saturnzap": {
      "command": "sz",
      "args": ["mcp"],
      "env": {
        "SZ_PASSPHRASE": "your-passphrase",
        "SZ_MCP_MAX_SPEND_SATS": "1000"
      }
    }
  }
}
```

---

## Security Model

- **Local only** — stdio transport, no network listener, no open ports.
- **Non-custodial** — keys never leave the machine.
- **Secrets outside tool responses** - the passphrase comes from `SZ_PASSPHRASE`.
  New wallets require `SZ_MCP_MNEMONIC_BACKUP`, a new private path outside wallet
  state with an existing parent directory. Initialization returns only its path.
  Pre-initializing with CLI `--backup-to ... --no-mnemonic-stdout` also works.
- **Daemon ownership** - ending an MCP session does not stop an existing daemon.
  An explicit `stop_node` request still does; exclude it from agent tool allowlists
  when it is not needed.
- **No shell access** — the MCP server only exposes defined tool functions. There is no
  `exec` or arbitrary command execution.

---

## Troubleshooting

### "Wallet not initialized"

Run `sz init` first (or call the `init_wallet` MCP tool) to generate a seed.

### "Incorrect passphrase"

Ensure `SZ_PASSPHRASE` matches the passphrase used during `sz init`.

### Node won't sync

Check that Esplora endpoints are reachable. SaturnZap probes esplora.lqwd.ai,
blockstream.info, and mempool.space automatically. See [Configuration](configuration.md)
for custom Esplora URLs.

### Tools not appearing

Ensure `sz mcp` is in your PATH. Test with:

```bash
echo '{"jsonrpc":"2.0","method":"tools/list","id":1}' | sz mcp
```
