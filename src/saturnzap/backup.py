"""Backup and restore — encrypted wallet export/import."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from mnemonic import Mnemonic

from saturnzap import keystore, output
from saturnzap.config import data_dir, load_config

FORMAT_VERSION = 1
PBKDF2_ITERATIONS = 600_000

# Sanity cap on backup file size — real backups are well under 1 MB.
MAX_BACKUP_BYTES = 10_485_760  # 10 MB
TOKEN_KEY = re.compile(r"[0-9a-f]{32}")
RECOVERY_NOTE = (
    "This is a seed backup, not a Lightning channel-state backup. "
    "On-chain funds are recoverable from the seed; active channels require "
    "a separate, current LDK-supported recovery procedure."
)


def write_backup_file(path: Path, contents: bytes) -> Path:
    """Create a new backup outside wallet state with private permissions."""
    path = Path(os.path.abspath(path.expanduser()))
    if path.resolve().is_relative_to(data_dir().parent.resolve()):
        output.error("UNSAFE_BACKUP_PATH", "Backups must be outside wallet state.")
    try:
        keystore._atomic_write_private(path, contents, overwrite=False)
    except FileExistsError:
        output.error(
            "BACKUP_EXISTS", "Backup destination already exists; choose a new path.",
        )
    except OSError:
        output.error("UNSAFE_BACKUP_PATH", "Cannot create backup safely at this path.")
    return path


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def backup(output_path: Path, passphrase: str) -> dict:
    """Create an encrypted backup of the wallet.

    Exports: mnemonic, peer list, channel info (reference only),
    L402 token cache, and config. Encrypted with PBKDF2+Fernet.

    Returns dict with backup metadata.
    """
    if not keystore.is_initialized():
        output.error("NO_SEED", "No wallet to backup. Run 'sz init' first.")

    mnemonic = keystore.load_mnemonic(passphrase)

    # Gather wallet data
    payload: dict = {
        "format_version": FORMAT_VERSION,
        "mnemonic": mnemonic,
        "config": load_config(),
    }

    # L402 token cache (optional, best-effort)
    token_dir = data_dir() / "l402_tokens"
    if token_dir.is_dir():
        tokens = {}
        for f in token_dir.iterdir():
            if TOKEN_KEY.fullmatch(f.name) and f.is_file() and not f.is_symlink():
                tokens[f.name] = f.read_text().strip()
        payload["l402_tokens"] = tokens

    # Channel and peer info (reference only — not restorable)
    try:
        from saturnzap import node
        n = node.get_node()
        if node._use_ipc():
            payload["peers"] = node.list_peers()
            payload["channels"] = node.list_channels()
        elif n is not None:
            payload["peers"] = [
                {"node_id": p.node_id, "address": p.address}
                for p in n.list_peers()
            ]
            payload["channels"] = [
                {
                    "channel_id": str(c.channel_id),
                    "counterparty": c.counterparty_node_id,
                    "value_sats": c.channel_value_sats,
                }
                for c in n.list_channels()
            ]
    except Exception:  # noqa: BLE001, S110
        pass  # Node not running — skip peer/channel snapshot

    # Encrypt the payload
    plain = json.dumps(payload).encode("utf-8")
    salt = os.urandom(16)
    key = _derive_key(passphrase, salt)
    fernet = Fernet(key)
    encrypted = fernet.encrypt(plain)

    # Write backup file
    backup_data = {
        "saturnzap_backup": True,
        "format_version": FORMAT_VERSION,
        "salt": base64.b64encode(salt).decode("ascii"),
        "data": encrypted.decode("ascii"),
    }

    output_path = write_backup_file(
        Path(output_path), json.dumps(backup_data, indent=2).encode(),
    )

    return {
        "backup_path": str(output_path),
        "format_version": FORMAT_VERSION,
        "has_l402_tokens": "l402_tokens" in payload,
        "has_peers": "peers" in payload,
        "has_channels": "channels" in payload,
        "warnings": [RECOVERY_NOTE],
    }


def restore(input_path: Path, passphrase: str) -> dict:
    """Restore a wallet from an encrypted backup.

    Restores mnemonic (as seed.enc) and the L402 token cache.
    Config, peers, and channel metadata are reference information only.

    Returns dict with restore metadata.
    """
    input_path = Path(input_path)
    if not input_path.exists():
        output.error("FILE_NOT_FOUND", f"Backup file not found: {input_path}")

    if input_path.stat().st_size > MAX_BACKUP_BYTES:
        output.error(
            "INVALID_BACKUP",
            "Backup file exceeds the 10 MB size limit.",
        )

    try:
        backup_data = json.loads(input_path.read_text())
    except (json.JSONDecodeError, ValueError):
        output.error("INVALID_BACKUP", "Backup file is not valid JSON.")

    if not isinstance(backup_data, dict) or not backup_data.get("saturnzap_backup"):
        output.error("INVALID_BACKUP", "File is not a SaturnZap backup.")

    file_version = backup_data.get("format_version", 0)
    if type(file_version) is not int or file_version < 1:
        output.error("INVALID_BACKUP", "Invalid backup format version.")
    if file_version > FORMAT_VERSION:
        output.error(
            "VERSION_MISMATCH",
            f"Backup format v{file_version} is newer than supported v{FORMAT_VERSION}.",
        )

    # Decrypt
    if not isinstance(backup_data.get("salt"), str) or not isinstance(
        backup_data.get("data"), str,
    ):
        output.error("INVALID_BACKUP", "Backup salt and data must be strings.")
    try:
        salt = base64.b64decode(backup_data["salt"], validate=True)
        if len(salt) != 16:
            output.error("INVALID_BACKUP", "Invalid backup salt.")
        key = _derive_key(passphrase, salt)
        fernet = Fernet(key)
        plain = fernet.decrypt(backup_data["data"].encode("ascii"))
        payload = json.loads(plain)
    except (InvalidToken, KeyError, TypeError, ValueError):
        output.error("BAD_PASSPHRASE", "Incorrect passphrase or corrupt backup.")

    # Validate decrypted payload schema. Fernet already authenticates
    # ciphertext (HMAC-SHA256), so corruption is caught above. These checks
    # defend against a malformed-but-valid-looking payload after decryption.
    if not isinstance(payload, dict):
        output.error("INVALID_BACKUP", "Backup payload is not a JSON object.")
    mnemonic = payload.get("mnemonic")
    if not isinstance(mnemonic, str):
        output.error("INVALID_BACKUP", "Backup missing mnemonic field.")
    if not Mnemonic("english").check(mnemonic):
        output.error("INVALID_BACKUP", "Backup mnemonic checksum is invalid.")
    payload_version = payload.get("format_version")
    if type(payload_version) is not int or not 1 <= payload_version <= FORMAT_VERSION:
        output.error(
            "INVALID_BACKUP",
            "Backup payload has invalid format_version field.",
        )

    l402_tokens = payload.get("l402_tokens", {})
    if not isinstance(l402_tokens, dict) or len(l402_tokens) > 10_000:
        output.error("INVALID_BACKUP", "Invalid token collection.")
    for name, token in l402_tokens.items():
        if (
            not TOKEN_KEY.fullmatch(name)
            or not isinstance(token, str)
            or len(token.encode()) > 65_536
        ):
            output.error("INVALID_BACKUP", "Invalid token filename or value.")

    with keystore.seed_lock():
        if keystore.is_initialized() or keystore.seed_path().is_symlink():
            output.error("ALREADY_INITIALIZED", "Wallet already exists.")
        wallet_dir = data_dir()
        for state_name in ("ldk", "node.active", "sz.sock", "l402_tokens"):
            state = wallet_dir / state_name
            if state.is_symlink() or (
                state.exists() and (not state.is_dir() or any(state.iterdir()))
            ):
                output.error(
                    "EXISTING_WALLET_STATE",
                    "Restore requires an empty wallet directory without channel state.",
                )
        staging = Path(tempfile.mkdtemp(prefix=".restore-", dir=wallet_dir))
        token_dir = wallet_dir / "l402_tokens"
        published = False
        try:
            for name, token in l402_tokens.items():
                keystore._atomic_write_private(
                    staging / name, token.encode(), overwrite=False,
                )
            os.replace(staging, token_dir)
            published = True
            keystore._save_encrypted_locked(mnemonic, passphrase)
        except BaseException:
            if published:
                shutil.rmtree(token_dir)
            raise
        finally:
            if staging.exists():
                shutil.rmtree(staging)

    # Log lost channels (informational only)
    lost_channels = payload.get("channels", [])

    return {
        "restored": True,
        "format_version": payload.get("format_version", FORMAT_VERSION),
        "restored_l402_tokens": len(l402_tokens),
        "lost_channels": lost_channels,
        "lost_channels_note": RECOVERY_NOTE,
        "warnings": [RECOVERY_NOTE],
    }
