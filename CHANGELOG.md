# Changelog

All notable changes to SaturnZap are documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/).

---

## [Unreleased]

_No changes yet._

---

## [1.4.1] - 2026-09-25

- Render systemd `EnvironmentFile` and `WorkingDirectory` using their single-path
    syntax. Literal quotes in 1.4.0 caused systemd to reject generated services.
- Add a regression test that validates the generated unit with the real
    `systemd-analyze verify` parser. All 1.4.0 wallet protections are retained.
- Users installing a persistent service should use 1.4.1 or newer and regenerate
    the unit with `sz service install` using the private passphrase environment.

---

## [1.4.0] - 2026-09-25

Security and deployment update, including the previously unreleased June/August
mainnet gates, atomic seed storage, and hard MCP limits.

- MCP defaults to 1,000 sats per request and 10,000 sats per rolling 24 hours.
    Persistent reservations include routing fees, survive restarts, and propagate
    through IPC without permitting clients to raise operator limits.
- Sweeps are explicit. Bounded policies disable on-chain/channel operations
    unless enabled by the operator; enabled operations reserve total exposure.
- MCP initialization writes an operator-configured private mnemonic backup,
    never returning the mnemonic. Optional tool allowlists restrict access.
- Backup exports reject existing destinations and wallet-state paths. Restore
    validates token names and mnemonic checksums before mutation and refuses
    existing channel state. Seed exports are not channel-state backups.
- L402 payments require HTTPS, reject cross-origin redirects, bind credentials
    to the challenge URL, and prevent repayment after ambiguous outcomes.
- MCP preserves shared daemons. Generated services restrict filesystem writes,
    drop capabilities, preserve network/policy settings, and quote secrets safely.
- `SZ_TRUST_LQWD=0` or `node.trust_lqwd=false` disables implicit fleet trust.
- Python dependencies refreshed, including patched AnyIO. Native LDK 0.7 API
    rebuilt as `0.7.0.post1` with patched Rust dependencies and pinned build locks.
    The prebuilt native wheel targets Linux x86_64, Ubuntu 24.04+.
- Installer verifies GitHub asset digests and upgrades the exact release wheel.
    CI audits Python and native locks weekly and before publication.

Review [spending policy](docs/configuration.md#spending-policy) and
[recovery](docs/security-scenarios.md#backup-and-recovery) before upgrading.
Never replace channel state with an older snapshot. Restart existing services
after updating the environment referenced by their `ExecStart`.

---

## [1.3.2] — 2026-05-21

Maintenance + distribution release. Rolls up the announce-by-default routing-node feature that was queued in `[Unreleased]`, ships macOS install hardening, and lands CI infrastructure for automated PyPI + MCP Registry publishing on tag push. No breaking changes; no API changes to the CLI or MCP tool surface.

### Added

- **CI auto-publishes to the MCP Registry on tag push.** `.github/workflows/publish.yml` gains four steps after the PyPI publish: jq-syncs `server.json` version with the pushed tag, installs `mcp-publisher`, authenticates via GitHub OIDC (no secrets — reuses the existing `id-token: write` permission used for PyPI Trusted Publishing), and publishes the updated `server.json` to `registry.modelcontextprotocol.io`. Includes a 5×30s retry loop for PyPI CDN propagation lag. Future `v*` tag pushes auto-update both PyPI and the MCP Registry in one shot.
- **Cross-platform LDK Node wheel build workflow.** New CI workflow builds platform-specific `ldk-node` wheels and uploads them as workflow artifacts, supporting the macOS branch of the one-line installer below.
- **README + onboarding guide now document the LQWDClaw faucet path.** Agents using SaturnZap on a fresh host can register with the LQWD faucet to receive an initial inbound channel + credits, accelerating their first L402 payment.

### Changed

- **Channels are announced by default when the node is reachable from the internet.** `sz channels open` and `sz liquidity request-inbound` on mainnet now run a public-internet reachability probe and announce the channel to the gossip graph when the probe succeeds, turning agents into public routing nodes automatically. Unreachable nodes keep channels private and the response includes a hint pointing at `sz connect-info --check` and the cloud firewall. Signet/testnet always default to private to avoid polluting dev gossip.
- **Tri-state `--announce/--no-announce` flag** on `sz channels open` overrides the auto-gate. The same applies to the MCP `open_channel` tool's `announce` parameter (`None` = auto, `True`/`False` = explicit).
- **New `[node].announce_default` config knob** (`auto` / `always` / `never`). Edit via `sz config set node.announce_default never` to opt out permanently.
- **`sz setup --auto` surfaces the announce decision** as a new `announce_decision` step in its structured log, including a `hint` field on the unreachable path.
- **Response shape additions.** `sz channels open` and `sz liquidity request-inbound` now return `announce` (resolved bool) and `announce_reason` (one of `explicit`, `reachable`, `unreachable`, `reachability_unknown`, `non_mainnet_default`, `config_always`, `config_never`) alongside the existing fields. Backward compatible — existing fields unchanged.
- **macOS one-line installer now builds `ldk-node` from source.** The vendored `ldk-node==0.7.0` wheel in our GitHub Releases is Linux-only; macOS hosts previously couldn't install via the one-liner. The installer now detects macOS and runs a from-source build. Linux behaviour unchanged.
- **`install.sh` TMPDIR handling hardened.** Renamed the shell variable so it no longer clobbers the system `TMPDIR` env var (which Python tooling reads); also broadened the wheel-discovery glob to tolerate variant naming. Fixes the "no wheel found" failure mode on fresh macOS hosts.
- **MCP Registry description rewritten for keyword search.** `server.json` description repacked within the registry's 100-char limit to include the high-signal search terms agents query for (`L402`, `Bitcoin`, `LDK`, `MCP`, alongside the existing `Lightning`, `wallet`, `non-custodial`). No behavioural change; the entry surfaces better via `registry.modelcontextprotocol.io/v0/servers?search=...` and any aggregator that indexes the registry.
- **PyPI publish step now sets `skip-existing: true`.** Re-running the publish workflow on an already-published version (via `workflow_dispatch` or a re-pushed tag during incident response) now succeeds gracefully instead of hard-failing at the duplicate-version check. PyPI's "no overwrite" immutability is preserved.

### Notes

- This is the first release to be published through the new auto-publish CI. The next release (this one) will be both the artifact AND the validation of the CI path end-to-end.
- The `mcp-publisher` GitHub OIDC auth path was dress-rehearsed via `workflow_dispatch` on v1.3.1 and confirmed working — the only failure on that run was the expected "cannot publish duplicate version" rejection from the MCP Registry, which is correct behaviour.
- Item #18 from the agent feedback (publishing `ldk-node` to PyPI directly) remains an upstream constraint. The MCPB / Claude Desktop one-click distribution path is blocked on this and will land separately.

---

## [1.3.1] — 2026-04-23

Install ergonomics. The plain `uv tool install saturnzap` still fails on a fresh host because `ldk-node==0.7.0` is not on PyPI; this release ships a one-line installer that hides the `--find-links` plumbing.

### Added

- **`install.sh` at the repo root.** A POSIX shell installer invoked as `curl -LsSf https://raw.githubusercontent.com/lqwdtech/SaturnZap/main/install.sh | sh`. It installs `uv` if missing, downloads the SaturnZap and `ldk-node` wheels from the latest GitHub Release into a temp directory, and runs `uv tool install saturnzap --find-links <tmpdir>`. Honours `SZ_VERSION` to pin a specific release tag. Cleans up its temp dir on exit. (Partial fix for agent feedback #18 — option C from the report.)

### Changed

- **README, getting-started, and the SaturnZap skill now lead with the one-liner.** The explicit `uv tool install --find-links ...` form is preserved as a manual fallback under a `<details>` block. The in-binary `ldk-node` import-error hint also points at the one-liner first.
- **SaturnZap skill softening.** `metadata.openclaw.optionalEnv` now declares the secondary env vars (`SZ_MCP_MAX_SPEND_SATS`, `SZ_CLI_MAX_SPEND_SATS`, `SZ_NETWORK`, `SZ_REGION`, `SZ_MAINNET_CONFIRM`, `SZ_PRETTY`, `SZ_ALIAS`, `SZ_TRUSTED_PEERS_NO_RESERVE`, `SZ_ESPLORA_URL`) so OpenClaw sees them intentionally. The setup section recommends `sz init --backup-to ~/.saturnzap-mnemonic --no-mnemonic-stdout` for agent hosts. Passphrase guidance reordered: systemd `EnvironmentFile=` first, then secret stores, then shell `export`, with `openclaw.json` flagged as dev/testing only. The change flipped the OpenClaw Credentials verdict from warning to pass.

### Notes

- A proper PEP-503 simple index at `pkg.lqwd.ai/simple/` (option B from agent feedback #18) is tracked as a separate issue. That would let users install with a single `--index-url` flag rather than a hosted shell script.

---

## [1.3.0] — 2026-04-23

Agent-safety release. Addresses the highest-severity items from the LQWDClaw v2 testing pass: payments now wait for terminal status before returning ok, channel close accepts either id form, mainnet close requires confirmation, and `sz init` can keep the mnemonic out of stdout.

### Added

- **`sz pay` and `sz keysend` wait for payment terminal status by default.** After LDK accepts the send, the wallet polls until the payment reaches `succeeded`, `failed`, or a 30s timeout. Failed payments now return `PAYMENT_FAILED` with the LDK reason instead of `status: ok`. Pass `--no-wait` for the legacy fire-and-forget behaviour, or `--wait-timeout SECS` to adjust. The success response gains a `payment_status` field. (Addresses agent feedback #13.)
- **`sz init --backup-to PATH`** writes the BIP39 mnemonic to a mode-0600 file and omits it from the JSON response. Recommended for agent hosts where stdout lands in tool-call transcripts. **`sz init --no-mnemonic-stdout`** is a strict mode that fails unless `--backup-to` is also passed. (Addresses agent feedback #21.)
- **`sz init --alias TEXT`** overrides the node alias written to `config.toml` during initialisation, on top of any preset. (Addresses agent feedback #20.)
- **`sz channels close --yes / -y`** skips the mainnet confirmation prompt for non-interactive shells. Matches the existing flag on `pay`, `keysend`, and `send`. (Addresses agent feedback #15.)
- **Channel dicts now include `user_channel_id`** alongside `channel_id` so callers can choose either identifier without re-querying.

### Changed

- **`sz channels close` and `sz channels close --force` accept either `channel_id` or `user_channel_id`.** Previously the funding-tx hash returned by `sz channels list` couldn't be used to close — only the numeric `user_channel_id` LDK exposes. The wallet now resolves both forms internally. Returns `INVALID_CHANNEL_ID` if neither matches. (Addresses agent feedback #12.)
- **Install command updated to use `releases/expanded_assets/v1.3.0`.** The previous `releases/latest/download/` form returns an HTML tag page that uv refuses to parse as a package index. The new URL serves a real listing of the wheels attached to the release. README, getting-started docs, the SaturnZap skill, and the in-binary error message all updated. (Addresses agent feedback #19.)

### Notes

- Items #14 (stale `lightning_sats` after sweep), #16 (chain-sync health field), #17 (peer persistence), #22 (preset values in `sz config list`), #23 (`peers connect` alias), and #24 (silent `SZ_PASSPHRASE` dependency in `sz service install`) are tracked for follow-up patches.
- Item #18 (publishing `ldk-node` to PyPI) remains an upstream constraint. The `--find-links` install path documented above is the supported workaround.

---

## [1.2.0] — 2026-04-22

Agent-focused LSP default. Fresh wallets can now receive inbound liquidity without any on-chain funding first, thanks to LQWD's new LSPS1/LSPS2 JIT-capable node. Also includes docs alignment fixes surfaced by an external audit.

### Added

- **LQWD-AI-Grid is now the default mainnet peer.** The agent-focused LQWD node (`028aebfca5…eee3`, region code `AI`) supports LSPS1 and LSPS2 JIT channels and auto-opens a channel back on first peer contact. Fresh wallets can start receiving inbound liquidity without any on-chain funding first. `sz setup --auto` connects to AI-Grid by default on mainnet.
- **`SZ_REGION=NEAREST`** opts out of the AI-Grid default and falls back to timezone-based selection across the 18-region geographic fleet. `SZ_REGION=AI` explicitly pins AI-Grid; `SZ_REGION=<code>` (e.g. `JP`, `CA`) still pins a specific region. AI-Grid is included in `mainnet_trusted_pubkeys()` so the same 0-conf + anchor-reserve waiver as the rest of the LQWD fleet applies.

### Changed

- **README architecture diagram** now labels the daemon as `sz start — foreground, blocks` (matching 1.1.0 behaviour).
- **README + docs/getting-started** clarify that mainnet spending commands prompt for confirmation unless `--yes` or `SZ_MAINNET_CONFIRM=yes` is set. Previous wording claimed zero interactive prompts, which was inaccurate after mainnet safety gates landed.

### Fixed

- Ruff E501 on the LQWD LND pubkey constant. Security scanner grade restored to A+.

---

## [1.1.0] — 2026-04-22

LQWD faucet integration polish. Default behaviours now match real-world LSP workflows: long-running node, standard Lightning port, zero-conf channels from trusted peers, and opinionated defaults for alias and anchor reserves.

### Changed

- **`sz start` now runs as a foreground daemon by default** and blocks until SIGTERM/SIGINT. The previous "print and exit" behaviour moves behind `--foreground`. This makes the command drop into systemd units, Docker containers, and supervisors without any wrapping.
- **Default mainnet listen port is now `9735`** (the canonical Lightning port). Signet stays on `9736`, testnet on `9737`. Existing configs with an explicit `node.listen_port` are unaffected.
- **Default node alias** is populated at node build time. Priority: `SZ_ALIAS` env → `[node].alias` in `config.toml` → deterministic `saturnzap-<sha256(mnemonic)[:6]>`. Previously the alias was blank, which many LSP dashboards display as "unknown node".
- **External reachability probe** (`sz connect-info --check`) now uses [check-host.net](https://check-host.net) multi-node TCP probes instead of `portchecker.io` + `whatismyip` fallback. More reliable, returns faster, and distinguishes "closed" from "service unavailable".
- **Mainnet Esplora primary** is now `esplora.lqwd.ai` (LQWD-operated) ahead of `blockstream.info` and `mempool.space`. This landed in 1.0.2 and remains the default.

### Added

- **LQWD fleet auto-trust on mainnet.** The 18-region LQWD CLN fleet plus the LQWD LND primary are registered as `trusted_peers_no_reserve` and `trusted_peers_0conf` at node build time. Zero-balance wallets can accept their first inbound channel from LQWD without an on-chain reserve, and channels from LQWD become usable in seconds instead of waiting ~60 minutes for six confirmations.
- **`sz peers trust <pubkey>` / `sz peers untrust <pubkey>` / `sz peers trusted-list`.** Manage additional trusted peers beyond the LQWD fleet. Changes persist in `config.toml` and apply on next node start.
- **`sz config` command group** — `sz config get`, `sz config set`, `sz config unset`, `sz config list`. Edits `config.toml` programmatically, with type coercion for ints, bools, and JSON values. Agents no longer need to hand-edit TOML.
- **`sz init --for-lqwd-faucet`** preset. Sets a readable alias (`saturnzap-lqwdclaw`) on mainnet so LQWDClaw recognises the node on first contact. The no-reserve and 0-conf waivers are already on by default for LQWD pubkeys.
- **`[node]` section in `config.toml`** with fields `alias`, `listen_port`, `min_confirms`, `trusted_peers_no_reserve`.
- **`SZ_ALIAS`** and **`SZ_TRUSTED_PEERS_NO_RESERVE`** environment variables.

### Fixed

- **`sz setup --auto` no longer errors on a zero-balance wallet.** Added an explicit pre-check before calling `request_inbound`: if the on-chain balance is below a minimum-viable threshold (push fee + reserve), the step is reported as `skipped: true` with a clear reason, and `setup` exits 0. LDK exceptions from `request_inbound` are also caught and converted into skip entries instead of propagating as errors.

### Deprecated

- **`sz start --daemon`** is hidden and now a no-op (daemon is the default). `--foreground` is the escape hatch for the old behaviour. The flag will be removed in a future release.

### Agent / LSP Impact

Teams integrating SaturnZap with an LSP (LQWDClaw, Boltz, etc.) should notice:

1. First channel from the LSP becomes usable almost immediately (0-conf from trusted peers).
2. Zero-balance wallets can accept their first inbound channel (no anchor reserve required from LQWD peers).
3. Node appears with a readable alias in LSP dashboards instead of `<unknown>`.
4. `sz start` slots straight into `systemd` without `sz service install` ceremony (though `sz service install` remains the recommended persistent path).

---

## [1.0.2] — 2026-04-20

Public release polish. Metadata, badges, and installation clarity for PyPI and GitHub visibility.

### Fixed

- `sz --version` now works without requiring a subcommand (`invoke_without_command=True` on the top-level Typer app).
- `saturnzap.__version__` is now derived from installed package metadata, so it always matches the actual release rather than a hard-coded string.
- Mainnet Esplora fallback chain promotes `esplora.lqwd.ai` to the primary endpoint; `blockstream.info` and `mempool.space` remain as fallbacks.
- Input validation at the wallet boundary: `create_invoice`, `keysend`, `send_onchain`, and `open_channel` now reject non-positive amounts with `INVALID_ARGS` before contacting the node.
- `daemon_is_running()` no longer double-closes its probe socket.
- README now reports the correct MCP tool count (25).

### Changed

- `ldk-node` dependency pinned to `==0.7.0` to match the vendored wheel.
- `Development Status` classifier advanced from Alpha to Beta.
- Added PyPI, Python-versions, and License badges to the README.
- Added `Documentation`, `Changelog`, and `Security` project URLs to `pyproject.toml`.
- Added `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1).
- Publish workflow now supports `workflow_dispatch` for TestPyPI dry-runs before a real release.
- `SECURITY.md` supported-versions table updated to 1.0.x.

---

## [1.0.1] — 2026-04-16

Security hardening, audit remediation, and public-repo readiness.

### Security

- **systemd secrets:** `sz service install` now writes the passphrase to `/etc/saturnzap/saturnzap.env` (mode `0600`) and references it from the unit file via `EnvironmentFile=`. The unit file itself no longer contains secrets.
- **Mainnet confirmation gate on `sz fetch`:** L402 payments on mainnet now require `--yes` or `SZ_MAINNET_CONFIRM=yes`, matching `sz pay`, `sz keysend`, and `sz send`.
- **Default spending cap on `sz fetch`:** `SZ_CLI_MAX_SPEND_SATS` environment variable caps every L402 payment when `--max-sats` is not supplied.
- **Passphrase minimum length:** `sz init` enforces a 12-character minimum. Bypass (testing only) with `SZ_ALLOW_WEAK_PASSPHRASE=1`.
- **Backup integrity validation:** `sz restore` validates payload schema — mnemonic word count (12/15/18/21/24), `format_version` type, and overall structure — before touching the keystore.

### Reliability

- **MCP error handling:** all 25 MCP tools are now wrapped in a decorator that converts `CommandError`, `SystemExit`, and unexpected exceptions into structured JSON error responses. The MCP server no longer terminates on tool errors.
- **Channel open resilience:** replaced the fixed 3-second sleep after `open_channel` with a 250 ms polling loop (up to 3 s), and made peer-rejection log parsing exception-safe.
- **Test isolation:** autouse fixture resets `node._node`, `node._ipc_mode`, and `output._pretty` between tests to eliminate state leakage.

### CLI

- Added `sz --version` flag.
- Added `--yes` / `-y` flag to `sz fetch`.

### Documentation & Release

- Added `SECURITY.md` with private disclosure policy.
- Aligned tool counts, test counts, and project status across README, CHANGELOG, CLAUDE.md, copilot-instructions, and all `docs/` files (**25 MCP tools, 23 IPC methods, 415 tests**).
- Replaced private droplet IPs in docs with RFC 5737 example addresses.
- Live-test droplet hosts now configurable via `SZ_LIVE_MAIN_HOST` and `SZ_LIVE_PEER_HOST`; live tests skip cleanly when unset.
- Added Dependabot configuration and CodeQL workflow.

---

## [0.1.0] — 2026-04-13

First public release. CLI-first, non-custodial Lightning wallet for AI agents.

### Added

**Core Wallet (Phases 1-2)**
- `sz init` — BIP39 seed generation with Fernet encryption (PBKDF2, 600K iterations)
- `sz start` / `sz stop` / `sz status` — LDK Node lifecycle management
- `sz address` / `sz balance` — on-chain address generation and balance queries
- `sz peers add|remove|list` — Lightning peer management
- `sz channels open|close|list` — channel lifecycle with LQWD LSP support
- `sz pay` / `sz invoice` / `sz keysend` — BOLT11 payments and spontaneous sends
- `sz transactions` — payment history with pagination

**L402 & Liquidity (Phases 3-4)**
- `sz fetch` — HTTP client with automatic L402/LSAT payment and token caching
- `sz liquidity status` — per-channel health scoring (0-100)
- `sz liquidity request-inbound` — inbound liquidity requests via LQWD LSP
- LQWD node directory — 18 nodes across 18 countries, timezone-based auto-select

**MCP Server (Phase 5)**
- `sz mcp` / `sz-mcp` — FastMCP stdio server exposing 25 tools
- Works with Claude Desktop, Cursor, VS Code (GitHub Copilot), and any MCP client
- Async lifespan: starts LDK node on boot, stops on shutdown
- `SZ_MCP_MAX_SPEND_SATS` global spending cap
- Tools include: `setup_wallet`, `send_onchain`, `backup_wallet`, `restore_wallet`,
  `list_lqwd_nodes`, plus full lifecycle, wallet, peers, channels, payments, L402,
  and liquidity coverage

**Mainnet & IPC (Phase 6)**
- `--network signet|testnet|bitcoin` — full network switching
- Network-namespaced data directories (separate seed, channels, state per network)
- Mainnet safety confirmation prompts (`--yes` or `SZ_MAINNET_CONFIRM=yes` to skip)
- Per-network Lightning listen ports (signet=9735, testnet=9736, bitcoin=9737)
- `sz start --daemon` — Unix Domain Socket IPC daemon
- CLI and MCP auto-detect daemon, route through IPC transparently
- 23 IPC methods, newline-delimited JSON, `threading.Lock` serialization

**Infrastructure**
- Esplora fallback chain — probes multiple endpoints, uses first healthy one
- OpenClaw skill (`skills/saturnzap/SKILL.md`) for agent integration
- `sz service install|uninstall|status` — systemd service generator
- `sz setup --auto` — idempotent first-run setup
- JSON-first output: `output.ok()` / `output.error()` on all commands
- 415 tests (389 unit + 26 live/mainnet)
- CI pipeline (ruff + pytest + build) on push/PR
- PyPI publish via trusted publisher on version tags
- Security scanning (ruff, bandit, pip-audit, detect-secrets) in pre-commit

### Security

- Seed encrypted at rest: Fernet (AES-128-CBC + HMAC-SHA256), PBKDF2 600K iterations
- File permissions: `0600` on seed, salt, IPC socket, L402 tokens
- Passphrase via `SZ_PASSPHRASE` env var only — never written to disk or logs
- MCP transport: stdio only — no network listener, no open ports
- Spending caps on payments and L402 fetches
