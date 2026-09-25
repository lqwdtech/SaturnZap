"""Tests for saturnzap.backup — encrypted wallet backup and restore."""

from __future__ import annotations

import json

import pytest

from saturnzap import backup, keystore


@pytest.fixture(autouse=True)
def _clean_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("SZ_PASSPHRASE", "testpass")


@pytest.fixture()
def initialized_wallet():
    """Create an initialized wallet with a known mnemonic."""
    mnemonic = keystore.generate_mnemonic()
    keystore.save_encrypted(mnemonic, "testpass")
    return mnemonic


# ── backup ───────────────────────────────────────────────────────


def test_backup_creates_file(tmp_path, initialized_wallet):
    out = tmp_path / "backup.json"
    result = backup.backup(out, "testpass")

    assert out.exists()
    assert result["backup_path"] == str(out)
    assert result["format_version"] == 1
    assert result["has_l402_tokens"] is False  # No tokens cached yet


def test_backup_file_is_valid_json(tmp_path, initialized_wallet):
    out = tmp_path / "backup.json"
    backup.backup(out, "testpass")

    data = json.loads(out.read_text())
    assert data["saturnzap_backup"] is True
    assert data["format_version"] == 1
    assert "salt" in data
    assert "data" in data


def test_backup_file_permissions(tmp_path, initialized_wallet):
    out = tmp_path / "backup.json"
    backup.backup(out, "testpass")

    mode = oct(out.stat().st_mode & 0o777)
    assert mode == "0o600"


@pytest.mark.parametrize("destination", ["existing", "symlink", "seed", "state"])
def test_backup_refuses_unsafe_destination(tmp_path, initialized_wallet, destination):
    from saturnzap.config import data_dir
    from saturnzap.output import CommandError

    original = tmp_path / "original"
    original.write_bytes(b"keep this recovery material")
    paths = {
        "existing": original,
        "symlink": tmp_path / "link",
        "seed": keystore.seed_path(),
        "state": data_dir() / "new-state-file",
    }
    paths["symlink"].symlink_to(original)
    seed_before = keystore.seed_path().read_bytes()
    with pytest.raises(CommandError):
        backup.backup(paths[destination], "testpass")
    assert original.read_bytes() == b"keep this recovery material"
    assert keystore.seed_path().read_bytes() == seed_before
    assert not paths["state"].exists()


def test_backup_refuses_symlink_parent(tmp_path, initialized_wallet):
    from saturnzap.output import CommandError

    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "linked-directory"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(CommandError):
        backup.backup(link / "backup.json", "testpass")
    assert not (real / "backup.json").exists()


def test_backup_fails_no_seed(tmp_path):
    out = tmp_path / "backup.json"
    with pytest.raises(SystemExit):
        backup.backup(out, "testpass")


def test_backup_includes_l402_tokens(tmp_path, initialized_wallet):
    """Backup should include L402 token cache if present."""
    from saturnzap.config import data_dir
    token_dir = data_dir() / "l402_tokens"
    token_dir.mkdir(parents=True, exist_ok=True)
    (token_dir / ("a" * 32)).write_text("LSAT mac:pre")

    out = tmp_path / "backup.json"
    result = backup.backup(out, "testpass")
    assert result["has_l402_tokens"] is True


# ── restore ──────────────────────────────────────────────────────


def test_restore_round_trip(tmp_path, initialized_wallet):
    """backup → delete seed → restore → verify mnemonic matches."""
    out = tmp_path / "backup.json"
    backup.backup(out, "testpass")

    # Delete seed
    keystore.seed_path().unlink()
    keystore.salt_path().unlink()
    assert not keystore.is_initialized()

    # Restore
    result = backup.restore(out, "testpass")
    assert result["restored"] is True

    # Verify mnemonic
    recovered = keystore.load_mnemonic("testpass")
    assert recovered == initialized_wallet


def test_restore_wrong_passphrase(tmp_path, initialized_wallet):
    out = tmp_path / "backup.json"
    backup.backup(out, "testpass")

    keystore.seed_path().unlink()
    keystore.salt_path().unlink()

    with pytest.raises(SystemExit):
        backup.restore(out, "wrong-password")


def test_restore_corrupt_file(tmp_path):
    bad = tmp_path / "corrupt.json"
    bad.write_text("not json at all")

    with pytest.raises(SystemExit):
        backup.restore(bad, "testpass")


def test_restore_not_a_backup(tmp_path):
    fake = tmp_path / "fake.json"
    fake.write_text('{"foo": "bar"}')

    with pytest.raises(SystemExit):
        backup.restore(fake, "testpass")


def test_restore_missing_file(tmp_path):
    with pytest.raises(SystemExit):
        backup.restore(tmp_path / "nonexistent.json", "testpass")


def test_restore_existing_wallet_blocked(tmp_path, initialized_wallet):
    """Restore should refuse if wallet already exists."""
    out = tmp_path / "backup.json"
    backup.backup(out, "testpass")

    # Don't delete seed — restore should fail
    with pytest.raises(SystemExit):
        backup.restore(out, "testpass")


def test_restore_l402_tokens(tmp_path, initialized_wallet):
    """Backup with L402 tokens → restore → verify tokens restored."""
    from saturnzap.config import data_dir
    token_dir = data_dir() / "l402_tokens"
    token_dir.mkdir(parents=True, exist_ok=True)
    (token_dir / ("a" * 32)).write_text("LSAT mac1:pre1")
    (token_dir / ("b" * 32)).write_text("LSAT mac2:pre2")

    out = tmp_path / "backup.json"
    backup.backup(out, "testpass")

    # Delete everything
    keystore.seed_path().unlink()
    keystore.salt_path().unlink()
    import shutil
    shutil.rmtree(token_dir)

    result = backup.restore(out, "testpass")
    assert result["restored_l402_tokens"] == 2

    # Verify tokens exist
    assert (data_dir() / "l402_tokens" / ("a" * 32)).read_text() == "LSAT mac1:pre1"


@pytest.mark.parametrize("token_key", ["../seed.enc", "/outside/token", "invalid"])
def test_restore_rejects_token_paths_before_seed(
    tmp_path, initialized_wallet, token_key,
):
    import base64

    from cryptography.fernet import Fernet

    from saturnzap.output import CommandError

    archive = tmp_path / "backup.json"
    backup.backup(archive, "testpass")
    envelope = json.loads(archive.read_text())
    cipher = Fernet(backup._derive_key("testpass", base64.b64decode(envelope["salt"])))
    payload = json.loads(cipher.decrypt(envelope["data"].encode()))
    payload["l402_tokens"] = {token_key: "bad token"}
    envelope["data"] = cipher.encrypt(json.dumps(payload).encode()).decode()
    archive.write_text(json.dumps(envelope))
    keystore.seed_path().unlink()
    with pytest.raises(CommandError) as caught:
        backup.restore(archive, "testpass")
    assert caught.value.error_code == "INVALID_BACKUP"
    assert not keystore.is_initialized()


@pytest.mark.parametrize("state_kind", ["symlink", "channel_state"])
def test_restore_refuses_existing_state(tmp_path, initialized_wallet, state_kind):
    from saturnzap.config import data_dir
    from saturnzap.output import CommandError

    archive = tmp_path / "backup.json"
    backup.backup(archive, "testpass")
    original = tmp_path / "protected"
    original.write_text("unchanged")
    if state_kind == "symlink":
        token_dir = data_dir() / "l402_tokens"
        token_dir.mkdir()
        (token_dir / ("a" * 32)).symlink_to(original)
    else:
        state_dir = data_dir() / "ldk"
        state_dir.mkdir()
        (state_dir / "channel-state").write_text("unchanged")
    keystore.seed_path().unlink()
    with pytest.raises(CommandError) as caught:
        backup.restore(archive, "testpass")
    assert caught.value.error_code == "EXISTING_WALLET_STATE"
    assert not keystore.is_initialized()
    assert original.read_text() == "unchanged"


def test_init_backup_refuses_existing_file_before_seed(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from saturnzap.cli import app

    monkeypatch.setenv("SZ_NETWORK", "signet")
    destination = tmp_path / "mnemonic"
    destination.write_text("existing recovery phrase")
    result = CliRunner().invoke(app, ["init", "--backup-to", str(destination)])
    assert result.exit_code != 0
    assert destination.read_text() == "existing recovery phrase"
    assert not keystore.is_initialized()


def test_restore_version_mismatch(tmp_path, initialized_wallet):
    """Backup with future format version should be rejected."""
    out = tmp_path / "backup.json"
    backup.backup(out, "testpass")

    # Tamper with version
    data = json.loads(out.read_text())
    data["format_version"] = 999
    out.write_text(json.dumps(data))

    keystore.seed_path().unlink()
    keystore.salt_path().unlink()

    with pytest.raises(SystemExit):
        backup.restore(out, "testpass")


def test_backup_without_node_running(tmp_path, initialized_wallet):
    """Backup should work even when the LDK node is not running."""
    out = tmp_path / "backup.json"
    result = backup.backup(out, "testpass")
    assert result["has_peers"] is False
    assert result["has_channels"] is False
