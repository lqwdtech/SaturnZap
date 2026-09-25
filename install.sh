#!/usr/bin/env sh
# SaturnZap installer. SZ_VERSION pins a tag; SZ_PREFIX selects an install prefix.
set -eu

log() { printf '==> %s\n' "$*"; }
err() { printf 'error: %s\n' "$*" >&2; exit 1; }

command -v curl >/dev/null 2>&1 || err "curl is required"
if ! command -v uv >/dev/null 2>&1; then
    curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/install.sh | sh
    PATH="$HOME/.local/bin:$PATH"
    export PATH
fi
command -v uv >/dev/null 2>&1 || err "uv is not available"
uv python install 3.12
PYTHON=$(uv python find 3.12)
WORKDIR=$(mktemp -d -t saturnzap-install.XXXXXX)
trap 'rm -rf "$WORKDIR"' EXIT INT TERM
export WORKDIR
export SZ_VERSION="${SZ_VERSION:-}"

log "Resolving release and verifying asset digests"
"$PYTHON" - <<'PY'
import hashlib
import json
import os
import platform
import re
import urllib.request
from pathlib import Path

api = "https://api.github.com/repos/lqwdtech/SaturnZap/releases/"
version = os.environ["SZ_VERSION"]
if version and not re.fullmatch(r"v\d+\.\d+\.\d+", version):
    raise SystemExit("SZ_VERSION must be a stable version tag such as v1.4.0")
url = api + ("tags/" + version if version else "latest")
with urllib.request.urlopen(url, timeout=30) as response:
    release = json.load(response)
tag = release["tag_name"]
if not re.fullmatch(r"v\d+\.\d+\.\d+", tag) or release.get("draft"):
    raise SystemExit("Invalid release metadata")
assets = {asset["name"]: asset for asset in release["assets"]}
wallet = f"saturnzap-{tag[1:]}-py3-none-any.whl"
required = [wallet]
if platform.system() == "Darwin":
    required += ["build_ldk.py", "ldk-node.Cargo.lock", "uniffi-bindgen.Cargo.lock"]
elif platform.system() == "Linux":
    matches = [name for name in assets if re.fullmatch(
        rf"ldk_node-[\w.]+-py3-none-linux_{re.escape(platform.machine())}\.whl", name,
    )]
    if len(matches) != 1:
        raise SystemExit("No supported native wheel for this Linux architecture")
    required += matches
else:
    raise SystemExit("Supported platforms: Linux and macOS")
directory = Path(os.environ["WORKDIR"])
for name in required:
    asset = assets.get(name)
    if not asset or not re.fullmatch(r"sha256:[0-9a-f]{64}", asset.get("digest") or ""):
        raise SystemExit(f"Missing asset or SHA256 digest: {name}")
    if asset["size"] > 150_000_000:
        raise SystemExit(f"Oversized asset: {name}")
    digest = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(asset["browser_download_url"], timeout=90) as response:
        with (directory / name).open("xb") as output:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > asset["size"]:
                    raise SystemExit(f"Size mismatch: {name}")
                digest.update(chunk)
                output.write(chunk)
    if size != asset["size"] or "sha256:" + digest.hexdigest() != asset["digest"]:
        raise SystemExit(f"Digest mismatch: {name}")
    print(f"Verified {name}")
(directory / "wallet-name").write_text(wallet + "\n")
PY

if [ "$(uname -s)" = "Darwin" ]; then
    command -v git >/dev/null 2>&1 || err "git is required for a macOS build"
    if ! command -v cargo >/dev/null 2>&1; then
        curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
            | sh -s -- -y --default-toolchain stable --profile minimal
        . "$HOME/.cargo/env"
    fi
    if ! cargo audit --version >/dev/null 2>&1; then
        cargo install cargo-audit --locked
    fi
    uv run "$WORKDIR/build_ldk.py"
fi

if [ -n "${SZ_PREFIX:-}" ]; then
    UV_TOOL_DIR="$SZ_PREFIX/tools"
    UV_TOOL_BIN_DIR="$SZ_PREFIX/bin"
    export UV_TOOL_DIR UV_TOOL_BIN_DIR
fi
read -r WALLET < "$WORKDIR/wallet-name"
uv tool install --force --python 3.12 "$WORKDIR/$WALLET" --find-links "$WORKDIR"
log "Installed $WALLET. Check: sz --version"
log "Existing daemon users: restart the service after upgrading its environment."
log "New wallets: set SZ_PASSPHRASE, then run sz init --backup-to <private-path> --no-mnemonic-stdout"