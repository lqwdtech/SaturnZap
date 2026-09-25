# Security Scenarios

Current as of SaturnZap 1.4.0. Application controls complement host security;
they do not isolate an agent that can execute commands as the wallet's OS user.

## Secret Exposure

MCP initialization never returns a mnemonic. The operator must pre-initialize
through the CLI or configure `SZ_MCP_MNEMONIC_BACKUP` to a new private destination.
CLI `init` can still print the mnemonic for interactive recovery: agent hosts must
use `--backup-to <new-private-path> --no-mnemonic-stdout`. Export files are exclusive,
owner-only, refuse symlinked parents, and cannot target wallet state.

Seeds use Fernet with PBKDF2-HMAC-SHA256, 600,000 iterations and a random salt.
Atomic writes and a seed lock prevent torn writes and concurrent initialization.
Strong passphrases and full-disk encryption remain important. The minimum length
check is not an entropy estimate; same-user access to process environment can
expose the passphrase. Never place production secrets in source control or chat.

## Spending and Prompt Injection

MCP defaults to 1,000 sats per request and 10,000 per rolling 24 hours. Shared
SQLite reservations serialize concurrent sends, survive restarts, include routing
fees, and propagate through IPC. Native routing parameters enforce the fee ceiling.
Operator wallet limits and explicit client limits combine by taking the minimum.
Known terminal payment IDs reconcile; uncertain outcomes remain charged.

On-chain/channel operations under bounded policy are disabled unless the operator
opts in. LDK 0.7 lacks an absolute on-chain fee ceiling; enabled operations reserve
conservative total exposure, not just the requested transfer. Sweeps must be explicit,
and MCP sweeps additionally require `SZ_MCP_ALLOW_SWEEP=1`.

Use `SZ_MCP_ALLOWED_TOOLS` to expose only needed operations. Tool discovery does
not override enforcement. These controls cannot prevent a malicious prompt from
spending within an allowed budget, verify recipient intent, or constrain an agent
with same-user shell access. Run untrusted agents under separate OS credentials.
See [Spending Policy](configuration.md#spending-policy).

## L402 Servers and Redirects

Payment and cached authorization require HTTPS. Cross-origin redirects are rejected
before contacting the new origin. Same-origin redirects cache and send credentials
at the challenge URL; authenticated retries do not follow further redirects.
An unresolved-payment marker is created before payment. Missing proof or rejected
paid credentials cannot trigger an automatic second payment.

Cached complete credentials may be retried. For `PAYMENT_UNRESOLVED`, inspect
`sz transactions` and the peer's payment status first. Keep uncertain reservations
and markers intact until an operator establishes the outcome. A successful payment
does not guarantee the remote server will deliver useful content. Cached tokens
remain bearer credentials protected by filesystem permissions, not encryption.
The fetch tool is not a network sandbox: use egress controls for untrusted agents.

## Backup and Recovery

`sz backup` exports an encrypted mnemonic, cached tokens, and reference metadata.
It is **not a current Lightning channel-state backup**. LDK Node 0.7 exposes no
static-channel-backup export API in these bindings. Config, peers, and channel
lists in the export are reference information, not automatically restored state.

Restore validates the encrypted envelope, mnemonic checksum, token filenames and
types before writing the seed. Existing channel state, active markers, sockets,
and nonempty token caches block restore. Authentication does not make arbitrary
payload paths safe. Existing export destinations are never overwritten.

For maintenance, stop the node and take an owner-only snapshot of the entire
network directory (including `ldk/`, seed, salt, ledger and token cache), config,
and service configuration. Verify the archive without printing secrets. Keep
encrypted off-host copies and test recovery on an isolated, non-networked host.

**Never restore an older channel database after a node has resumed operating.**
Stale channel state can cause fund loss. Do not run two copies of the wallet.
Rollback application code separately from wallet state. If current channel state
is lost, stop and obtain LDK/LSP-assisted recovery guidance; a seed-only restore
does not guarantee recovery of active channel funds. Do not erase the spending
ledger or L402 markers as a recovery shortcut.

## Daemon and Host Isolation

MCP sessions stop only local nodes they own. Disconnecting an MCP client does not
shut down a shared daemon, though the explicit `stop_node` tool still can.
IPC sockets and wallet directories are owner-only. Generated systemd units use
`UMask=0077`, `NoNewPrivileges`, an empty capability set, a private temporary
directory, and a read-only filesystem except wallet/config paths. Secret environment
values are quoted and atomically written to a private `EnvironmentFile`.

The service still runs as the installing user; a root installation is not a
dedicated-user deployment. Restrict SSH, maintain OS updates, and use a dedicated
wallet account where practical. Seed locking is not a replacement for LDK's
database locks or the one-daemon-per-wallet rule.

## Peer Trust

LQWD fleet trust permits zero-confirmation channels and anchor-reserve waivers.
Operators can disable implicit trust with `SZ_TRUST_LQWD=0` or
`node.trust_lqwd=false`; explicitly added peers remain trusted. Review those lists
and restart the daemon after changes. Custom peer support is not a reputation
system, and trusted zero-confirmation channels still carry counterparty risk.

## Dependency and Release Integrity

1.4.0 uses the LDK 0.7 API packaged as `ldk-node==0.7.0.post1`. Its pinned upstream
commit, production-only Cargo manifest transformation and exact dependency locks
are captured by `vendor/build_ldk.py` and the two vendored Cargo lockfiles. Runtime
and binding-generator locks pass RustSec's known-vulnerability gate; upstream
`bincode` and `paste` maintenance warnings remain and are not claims of exploitation.
Upstream integration-test-only dependencies are excluded from the wheel build.

Rebuild with `uv run vendor/build_ldk.py` after installing Rust and `cargo-audit`.
Use `--refresh-lock` only when intentionally reviewing dependency updates. Python
dependencies pass `pip-audit`; the native wheel requires the separate Rust audit.
The official binary targets Linux x86_64 / Ubuntu 24.04+. macOS builds from the
same source and locks; platform-specific runtime testing is still required.

CI verifies the native wheel checksum, tests the package, and audits Python and
native dependencies weekly and before publication. The installer verifies each
download against GitHub's SHA256 asset metadata and installs the exact wallet wheel.
These checks detect corruption and stale artifacts, not a compromised trusted
release account, compromised compiler, or undiscovered upstream vulnerability.