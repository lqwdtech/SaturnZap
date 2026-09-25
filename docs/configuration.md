# Configuration

SaturnZap uses three configuration sources, checked in this order:

1. **CLI `--network` flag** — highest priority (overrides everything)
2. **Environment variables**
3. **`.env` file** — loaded automatically from the working directory
4. **Config file** — `config.toml` in the OS config directory

---

## Config File

Location (Linux): `~/.config/saturnzap/config.toml`

The config file is optional. SaturnZap works with sensible defaults out of the box.

### Example `config.toml`

```toml
network = "signet"
esplora_url = "https://mempool.space/signet/api"
```

The `network` field defaults to `"bitcoin"` (mainnet) if omitted. Set it to `"signet"`
for development and testing.

### Fields

| Key | Type | Default | Description |
|---|---|---|---|
| `network` | string | `"bitcoin"` | Bitcoin network: `bitcoin`, `signet`, or `testnet` |
| `esplora_url` | string | `"https://esplora.lqwd.ai"` | Esplora REST API endpoint. Overrides the fallback chain. |

### Liquidity Config

Liquidity thresholds are in the same file:

```toml
[liquidity]
outbound_threshold_percent = 20
inbound_threshold_percent = 20
auto_open_enabled = false
```

| Key | Type | Default | Description |
|---|---|---|---|
| `liquidity.outbound_threshold_percent` | int | `20` | Warn when outbound capacity drops below this percentage |
| `liquidity.inbound_threshold_percent` | int | `20` | Warn when inbound capacity drops below this percentage |
| `liquidity.auto_open_enabled` | bool | `false` | Auto-open channels when thresholds are breached (future) |

### Node Config

```toml
[node]
alias = "my-agent-node"
listen_port = 9735
min_confirms = 3
announce_default = "auto"
trusted_peers_no_reserve = ["03abc...", "03def..."]
```

| Key | Type | Default | Description |
|---|---|---|---|
| `node.alias` | string | `saturnzap-<sha256(mnemonic)[:6]>` | Lightning node alias, shown to peers and LSP dashboards. Max 32 chars. |
| `node.listen_port` | int | `9735` (mainnet), `9736` (signet), `9737` (testnet) | Lightning P2P port. |
| `node.min_confirms` | int | `3` | Channel confirmation threshold (advisory; LDK Node 0.7 does not yet support per-channel override). |
| `node.announce_default` | string | `"auto"` | Channel-announce policy. `"auto"` probes external reachability and announces iff the node is reachable from the internet (mainnet only; signet/testnet always private). `"always"` forces announce on every open. `"never"` keeps every channel private. Explicit `--announce`/`--no-announce` CLI flags override this setting. |
| `node.trusted_peers_no_reserve` | list | `[]` | User-added trusted peers for anchor-reserve waiver and 0-conf channels. Combined with the LQWD fleet on mainnet. |

Edit via `sz config`:

```bash
sz config set node.alias "my-agent-node"
sz config set node.listen_port 9735
sz config list
```

Or for trusted peers specifically, use `sz peers trust <pubkey>`.

---

## Environment Variables

| Variable | Purpose | Default |
|---|---|---|
| `SZ_PASSPHRASE` | Decrypt the seed file. Required for all node operations. | — (prompts if unset) |
| `SZ_NETWORK` | Override the Bitcoin network (`bitcoin`, `signet`, `testnet`). Takes precedence over `config.toml` but not the CLI `--network` flag. | — (uses config or `bitcoin`) |
| `SZ_ESPLORA_URL` | Override the Esplora endpoint. Takes precedence over fallback probing but not `esplora_url` in `config.toml`. | — (auto-probe) |
| `SZ_PRETTY` | Set to `1` for pretty-printed JSON output. | `0` |
| `SZ_REGION` | Force a specific LQWD region. On mainnet, the default is `AI` (LQWD-AI-Grid, LSPS1/LSPS2 JIT-capable). Use `NEAREST` to fall back to timezone-based selection across the 18-region geographic fleet, or a country code (e.g. `JP`, `CA`, `US`) to pin a specific region. Signet has no `AI` entry and always uses timezone selection. | `AI` (mainnet) / timezone (signet) |
| `SZ_ALIAS` | Override the Lightning node alias. Takes precedence over `[node].alias` in `config.toml`. | Deterministic `saturnzap-<hash>` |
| `SZ_TRUSTED_PEERS_NO_RESERVE` | Comma-separated list of pubkeys to trust for zero-reserve and 0-conf channels. Combined with `[node].trusted_peers_no_reserve` and (on mainnet) the LQWD fleet. | — |
| `SZ_MCP_MAX_SPEND_SATS` | Hard per-request MCP ceiling, including routing fees. | `1000` sats |
| `SZ_MCP_DAILY_SPEND_SATS` | Persistent rolling 24-hour MCP ceiling. | `10000` sats |
| `SZ_MAX_SPEND_SATS` | Wallet-wide per-request ceiling for CLI, IPC, and MCP. | Unset |
| `SZ_DAILY_SPEND_SATS` | Wallet-wide rolling 24-hour ceiling. | Unset |
| `SZ_MAX_ROUTING_FEE_SATS` | Native Lightning routing fee ceiling, reduced to remaining budget. | `1000` sats |
| `SZ_ALLOW_ONCHAIN_SPENDING` | Set `1` to permit on-chain/channel operations under a bounded policy. | Disabled when bounded |
| `SZ_MCP_ALLOW_SWEEP` | Set `1` to permit explicit MCP `sweep=true`; does not bypass limits. | Disabled |
| `SZ_MCP_ALLOWED_TOOLS` | Comma-separated exact tool names; empty disables all tools. | All tools |
| `SZ_MCP_MNEMONIC_BACKUP` | New operator-controlled file outside wallet state for MCP initialization. | Required for new MCP wallets |
| `SZ_TRUST_LQWD` | Set `0` to disable implicit fleet trust; explicit trusted peers remain. | Enabled |
| `SZ_CLI_MAX_SPEND_SATS` | Default spending cap for `sz fetch` when `--max-sats` is not supplied. | No limit |
| `SZ_MAINNET_CONFIRM` | Set to `yes` to skip mainnet safety confirmation prompts. | — (prompts) |
| `SZ_ALLOW_WEAK_PASSPHRASE` | Set to `1` to bypass the 12-character minimum passphrase check (testing only). | — (enforced) |
| `XDG_DATA_HOME` | Override the data directory base path. | `~/.local/share` |
| `XDG_CONFIG_HOME` | Override the config directory base path. | `~/.config` |

### `.env` File

SaturnZap loads `.env` from the current directory on startup using `python-dotenv`.
This is convenient for development and agent runtimes:

```bash
# .env
SZ_PASSPHRASE=your-secure-passphrase
SZ_PRETTY=0
SZ_REGION=CA
```

---

## Data Directory

### Spending Policy

Operator configuration may also use:

```toml
[spending]
max_payment_sats = 1000
daily_limit_sats = 10000
max_fee_sats = 10
allow_onchain_spending = false

[node]
trust_lqwd = false
```

Environment settings override the corresponding TOML fields. Effective limits
are the minimum of wallet policy, MCP policy, and caller-supplied `max_sats`.
Limits cover amount plus routing fees; zero forbids spending. Invalid policy
values fail closed. MCP defaults apply even when global policy is unset.

Reservations live in the network's private `spending.sqlite3`. The rolling window
counts settled payments for 24 hours from settlement, plus all pending reservations
regardless of age. Before new Lightning sends, known payment IDs reconcile against
LDK history: failed payments release their reservation; successful payments charge
actual amount and fee when available. Unknown outcomes stay reserved. Do not delete
or restore an old ledger to clear a limit; reconcile uncertainty with the operator.

LDK 0.7 cannot enforce an absolute on-chain fee ceiling. Under a bounded policy,
on-chain sends and channel opens/closes are disabled unless explicitly enabled.
When enabled, sends/opens reserve the full spendable on-chain balance (at least
the channel amount); closes reserve channel value plus spendable on-chain funds.
This is deliberately conservative, not an estimate of the actual fee. A failed
submission with uncertain effects stays pending and needs operator review.

CLI sweeping requires `sz send --address <address> --all --yes`. MCP requires both
`sweep=true` and `SZ_MCP_ALLOW_SWEEP=1`, plus any on-chain policy opt-in. Omitting
the amount never implicitly sweeps. These controls do not isolate an agent with
same-user shell access; use a separate OS account for untrusted agents.

### Wallet Files

Location (Linux): `~/.local/share/saturnzap/<network>/`

Data directories are **namespaced by network**. Each network gets its own isolated
directory with its own seed, channels, and state:

```
~/.local/share/saturnzap/
├── signet/         # Signet wallet (use --network signet)
│   ├── seed.enc
│   ├── seed.salt
│   ├── ldk/
│   └── node.active
├── bitcoin/        # Mainnet wallet (default)
│   ├── seed.enc
│   ├── seed.salt
│   ├── ldk/
│   └── node.active
└── testnet/        # Testnet wallet
    └── ...
```

Contents per network directory:

| Path | Description |
|---|---|
| `seed.enc` | AES-encrypted BIP39 mnemonic (Fernet) |
| `seed.salt` | PBKDF2 salt for key derivation |
| `ldk/` | LDK Node state (channels, peers, chain data) |
| `l402_tokens/` | Cached L402 authentication tokens |
| `node.active` | Flag file indicating the node should be running |

All files are created automatically on `sz init`.

> **Important:** Switching networks with `--network` creates a completely separate
> wallet. Your signet seed and channels are never shared with mainnet.

### Permissions

`seed.enc` and `seed.salt` are set to `0600` (owner read/write only).

### Lightning Listen Ports

Each network uses a distinct Lightning P2P listen port to avoid bind conflicts when
running multiple networks on the same host:

| Network | Port |
|---|---|
| `bitcoin` | 9735 |
| `signet` | 9736 |
| `testnet` | 9737 |

### Firewall

SaturnZap automatically opens the Lightning port in UFW when starting a daemon
(`sz start --daemon`), running `sz setup --auto`, or installing the systemd service
(`sz service install`). This is required for peers to connect to your node.

If UFW is not active or not installed, no firewall changes are made — the port is
assumed to be open.

To manually open the port:

```bash
sudo ufw allow 9735/tcp comment "SaturnZap Lightning"
```

To verify your node is reachable from the internet:

```bash
sz connect-info --check
```

This detects your external IP and probes the port from an external service. The
`"reachable"` field in the JSON output will be `true`, `false`, or `null` (if the
check service is unavailable).

---

## Esplora Fallback Chain

SaturnZap probes Esplora endpoints in order and uses the first healthy one. This
ensures the node can sync even if one provider is down.

**Default fallback order per network:**

| Network | Endpoints |
|---|---|
| `signet` | `mempool.space/signet/api` → `blockstream.info/signet/api` |
| `testnet` | `mempool.space/testnet/api` → `blockstream.info/testnet/api` |
| `bitcoin` | `esplora.lqwd.ai` → `blockstream.info/api` → `mempool.space/api` |

**Health check:** `GET /blocks/tip/height` with a 3-second timeout. First HTTP 200 wins.

**Config override:** If you set `esplora_url` in `config.toml`, that URL is used
unconditionally with no probing.

To use your own Esplora server:

```toml
esplora_url = "https://your-esplora.example.com/api"
```

---

## Networks

SaturnZap supports three Bitcoin networks:

| Network | Use Case | Config Value |
|---|---|---|
| **Bitcoin** | Production — mainnet (default) | `"bitcoin"` |
| **Signet** | Development and testing | `"signet"` |
| **Testnet** | Integration testing | `"testnet"` |

### Selecting a Network

Three ways to select a network (highest priority first):

1. **CLI flag:** `sz --network bitcoin status`
2. **Config file:** `network = "bitcoin"` in `config.toml`
3. **Default:** `"bitcoin"` (mainnet) if nothing is set

### Mainnet Safety

When the active network is `bitcoin`, commands that spend funds (`send`, `pay`,
`keysend`, `channels open`, `liquidity request-inbound`) display a confirmation
prompt:

```
⚠ MAINNET — This will spend real bitcoin. Continue? [y/N]
```

To skip the prompt (for automation):

- Pass `--yes` / `-y` to the command
- Set `SZ_MAINNET_CONFIRM=yes` in the environment

`sz setup --auto` applies the same gate to its inbound-channel step: in a
non-interactive session without `--yes` or `SZ_MAINNET_CONFIRM=yes`, the step is
skipped with an explanatory `reason` instead of spending funds.

> **Note:** The default network is `"bitcoin"` (mainnet). Use `--network signet`
> for development and testing with free test coins.

---

## Encryption Details

The BIP39 mnemonic is encrypted at rest using:

- **KDF:** PBKDF2-HMAC-SHA256, 600,000 iterations
- **Cipher:** Fernet (AES-128-CBC + HMAC-SHA256)
- **Salt:** 16 bytes, randomly generated per wallet

The passphrase is never stored on disk. It must be provided via `SZ_PASSPHRASE` or
interactive prompt on every node start.
