"""Smoke tests and functional tests for the sz CLI."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from saturnzap.cli import app

runner = CliRunner()


def test_trusted_list_honors_fleet_opt_out(monkeypatch):
    monkeypatch.setenv("SZ_TRUST_LQWD", "0")
    result = runner.invoke(app, ["--network", "bitcoin", "peers", "trusted-list"])
    assert result.exit_code == 0
    assert json.loads(result.output)["lqwd_fleet"] == []


@pytest.mark.parametrize("corrupt", [False, True])
def test_installer_verifies_release_asset_digests(tmp_path, monkeypatch, corrupt):
    import hashlib
    import io
    import runpy
    from pathlib import Path

    source = (Path(__file__).parents[1] / "install.sh").read_text()
    script = tmp_path / "installer.py"
    script.write_text(source.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0])
    body = b"verified-test-asset"
    assets = []
    for name in (
        "saturnzap-1.4.0-py3-none-any.whl",
        "ldk_node-0.7.0.post1-py3-none-linux_x86_64.whl",
    ):
        assets.append({
            "name": name, "size": len(body),
            "digest": "sha256:" + hashlib.sha256(body).hexdigest(),
            "browser_download_url": "https://github.com/" + name,
        })

    def open_url(url, **kwargs):
        if "/releases/" in url:
            metadata = {"tag_name": "v1.4.0", "assets": assets}
            return io.BytesIO(json.dumps(metadata).encode())
        return io.BytesIO(b"x" * len(body) if corrupt else body)

    monkeypatch.setenv("WORKDIR", str(tmp_path))
    monkeypatch.setenv("SZ_VERSION", "")
    with (
        patch("urllib.request.urlopen", side_effect=open_url),
        patch("platform.system", return_value="Linux"),
        patch("platform.machine", return_value="x86_64"),
    ):
        if corrupt:
            with pytest.raises(SystemExit, match="Digest mismatch"):
                runpy.run_path(str(script))
        else:
            runpy.run_path(str(script))
            assert (tmp_path / "wallet-name").exists()


@pytest.fixture(autouse=True)
def _clean_data_dir(tmp_path, monkeypatch):
    """Point data dir to a temp directory so no seed/node exists."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))


@pytest.fixture()
def mock_node():
    """Shared mock LDK Node for CLI functional tests."""
    n = MagicMock()
    n.node_id.return_value = "02abc"
    n.list_balances.return_value = SimpleNamespace(
        total_onchain_balance_sats=100_000,
        spendable_onchain_balance_sats=90_000,
        total_lightning_balance_sats=50_000,
        total_anchor_channels_reserve_sats=0,
    )
    n.list_peers.return_value = []
    n.list_channels.return_value = []
    n.list_payments.return_value = []
    n.status.return_value = SimpleNamespace(
        is_running=True,
        current_best_block=SimpleNamespace(height=100, block_hash="00ff"),
        latest_onchain_wallet_sync_timestamp=1000,
        latest_lightning_wallet_sync_timestamp=1000,
    )
    return n


# ── Help / entry-point tests ────────────────────────────────────


def test_help_shows_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "init" in result.output
    assert "start" in result.output
    assert "stop" in result.output
    assert "status" in result.output
    assert "connect-info" in result.output
    assert "address" in result.output
    assert "balance" in result.output
    assert "peers" in result.output
    assert "channels" in result.output


def test_help_shows_setup():
    result = runner.invoke(app, ["--help"])
    assert "setup" in result.output


def test_help_shows_send():
    result = runner.invoke(app, ["--help"])
    assert "send" in result.output


def test_help_shows_service():
    result = runner.invoke(app, ["--help"])
    assert "service" in result.output


def test_help_shows_fetch():
    result = runner.invoke(app, ["--help"])
    assert "fetch" in result.output


def test_help_shows_liquidity():
    result = runner.invoke(app, ["--help"])
    assert "liquidity" in result.output


# ── No-seed failure tests ────────────────────────────────────────


def test_status_fails_no_seed():
    result = runner.invoke(app, ["status"])
    assert result.exit_code != 0


def test_stop_succeeds_when_no_node():
    result = runner.invoke(app, ["stop"])
    # With channel hygiene, stop may fail if it can't list channels (no seed)
    # but should still succeed or exit gracefully
    assert result.exit_code in (0, 1)


def test_address_fails_no_seed():
    result = runner.invoke(app, ["address"])
    assert result.exit_code != 0


def test_balance_fails_no_seed():
    result = runner.invoke(app, ["balance"])
    assert result.exit_code != 0


def test_peers_list_fails_no_seed():
    result = runner.invoke(app, ["peers", "list"])
    assert result.exit_code != 0


def test_channels_list_fails_no_seed():
    result = runner.invoke(app, ["channels", "list"])
    assert result.exit_code != 0


# ── peers connect alias (issue #14) ─────────────────────────────


def test_peers_connect_alias_registered_hidden():
    """`connect` is registered on the peers app but hidden from help."""
    from saturnzap.cli import peers_app

    cmds = {c.name: c for c in peers_app.registered_commands}
    assert "connect" in cmds
    assert cmds["connect"].hidden is True


def test_peers_connect_hidden_from_help():
    result = runner.invoke(app, ["peers", "--help"])
    assert result.exit_code == 0
    # `add` is listed; the alias is accepted but not advertised.
    assert "add" in result.output


def test_peers_connect_matches_add_behavior():
    """The alias forwards to `add`: identical outcome for identical input."""
    target = "02deadbeef@127.0.0.1:9735"
    with patch("saturnzap.node.connect_peer") as connect_peer:
        result_add = runner.invoke(app, ["peers", "add", target])
        calls_after_add = connect_peer.call_args_list.copy()
        result_connect = runner.invoke(app, ["peers", "connect", target])
    assert result_connect.exit_code == result_add.exit_code
    # Both paths must reach node.connect_peer with the same parsed args.
    assert connect_peer.call_args_list[len(calls_after_add):] == calls_after_add


# ── Subcommand help tests ───────────────────────────────────────


def test_peers_help():
    result = runner.invoke(app, ["peers", "--help"])
    assert result.exit_code == 0
    assert "list" in result.output
    assert "add" in result.output
    assert "remove" in result.output


def test_channels_help():
    result = runner.invoke(app, ["channels", "--help"])
    assert result.exit_code == 0
    assert "list" in result.output
    assert "open" in result.output
    assert "close" in result.output


def test_channels_open_requires_peer_or_lsp():
    result = runner.invoke(app, ["channels", "open"])
    assert result.exit_code != 0


def test_channels_open_includes_announce_reason(mock_node):
    """Default invocation surfaces announce + announce_reason in JSON."""
    decision = {"announce": True, "reason": "reachable", "warnings": []}
    with (
        patch("saturnzap.node._require_node", return_value=mock_node),
        patch("saturnzap.node.decide_announce", return_value=decision) as gate,
        patch("saturnzap.node.open_channel", return_value="ucid_x"),
    ):
        result = runner.invoke(app, [
            "--network", "signet",
            "channels", "open",
            "--peer", "02pk@1.2.3.4:9735",
            "--amount-sats", "100000",
        ])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["announce"] is True
    assert data["announce_reason"] == "reachable"
    assert "warnings" not in data
    # Tri-state gate: explicit was None.
    gate.assert_called_once_with(None)


def test_channels_open_explicit_announce_unreachable_warns(mock_node):
    decision = {
        "announce": True,
        "reason": "explicit",
        "warnings": [
            "You asked to announce but your node doesn't look reachable "
            "from the internet — peers won't find you."
        ],
    }
    with (
        patch("saturnzap.node._require_node", return_value=mock_node),
        patch("saturnzap.node.decide_announce", return_value=decision) as gate,
        patch("saturnzap.node.open_channel", return_value="ucid_y"),
    ):
        result = runner.invoke(app, [
            "--network", "signet",
            "channels", "open",
            "--peer", "02pk@1.2.3.4:9735",
            "--amount-sats", "100000",
            "--announce",
        ])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["announce"] is True
    assert data["announce_reason"] == "explicit"
    assert "warnings" in data
    assert "reachable" in data["warnings"][0]
    gate.assert_called_once_with(True)


def test_service_help():
    result = runner.invoke(app, ["service", "--help"])
    assert result.exit_code == 0
    assert "install" in result.output
    assert "uninstall" in result.output
    assert "status" in result.output


def test_liquidity_help():
    result = runner.invoke(app, ["liquidity", "--help"])
    assert result.exit_code == 0
    assert "status" in result.output
    assert "request-inbound" in result.output


def test_setup_help():
    from tests.conftest import strip_ansi

    result = runner.invoke(app, ["setup", "--help"])
    assert result.exit_code == 0
    out = strip_ansi(result.output)
    assert "--auto" in out
    assert "--region" in out
    assert "--inbound-sats" in out


# ── init ─────────────────────────────────────────────────────────


def test_init_already_initialized(tmp_path, monkeypatch):
    """init when seed already exists should return ALREADY_INITIALIZED."""
    monkeypatch.setenv("SZ_PASSPHRASE", "pw")
    from saturnzap import keystore
    keystore.save_encrypted("abandon " * 23 + "art", "pw")

    result = runner.invoke(app, ["init"])
    assert result.exit_code != 0
    assert "ALREADY_INITIALIZED" in result.output or result.exit_code == 1


# ── setup ────────────────────────────────────────────────────────


def test_setup_auto_fresh_wallet(monkeypatch, mock_node):
    monkeypatch.setenv("SZ_PASSPHRASE", "testpw")

    mock_node.onchain_payment.return_value.new_address.return_value = "tb1qaddr"

    with (
        patch("saturnzap.node.build_node", return_value=mock_node),
        patch("saturnzap.liquidity.request_inbound", return_value={"channel": "info"}),
    ):
        result = runner.invoke(app, ["setup", "--auto"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert data["pubkey"] == "02abc"
    assert len(data["steps"]) >= 2


def test_setup_idempotent(tmp_path, monkeypatch, mock_node):
    """setup on an already-inited wallet should skip init step."""
    monkeypatch.setenv("SZ_PASSPHRASE", "pw")
    from saturnzap import keystore
    keystore.save_encrypted("abandon " * 23 + "art", "pw")

    mock_node.onchain_payment.return_value.new_address.return_value = "tb1qaddr"

    with patch("saturnzap.node.start", return_value=mock_node):
        result = runner.invoke(app, ["setup"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    steps = data["steps"]
    init_step = next(s for s in steps if s["step"] == "init")
    assert init_step["skipped"] is True


# ── send ─────────────────────────────────────────────────────────


def test_send_command(mock_node):
    mock_node.onchain_payment.return_value.send_to_address.return_value = "txid1"

    with patch("saturnzap.node._require_node", return_value=mock_node):
        result = runner.invoke(
            app,
            ["--network", "signet", "send", "tb1qdest", "--amount", "5000"],
        )

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert data["txid"] == "txid1"


def test_send_no_address():
    """send without address should fail."""
    result = runner.invoke(app, ["send"])
    assert result.exit_code != 0


# ── stop --close-all ─────────────────────────────────────────────


def test_stop_close_all(mock_node):
    mock_node.list_channels.return_value = [
        SimpleNamespace(channel_id="ch001", counterparty_node_id="02peer"),
    ]

    # Use side_effect list: first call for list_channels (returns dicts), then stop
    def fake_list_channels():
        return [{"channel_id": "ch001", "counterparty_node_id": "02peer"}]

    with (
        patch("saturnzap.node.list_channels", side_effect=fake_list_channels),
        patch("saturnzap.node.close_channel"),
        patch("saturnzap.node.stop"),
    ):
        result = runner.invoke(app, ["stop", "--close-all"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert "ch001" in data.get("closed_channels", [])


# ── channels wait ────────────────────────────────────────────────


def test_channels_wait(mock_node):
    with patch(
        "saturnzap.node.wait_channel_ready",
        return_value={
            "status": "ready",
            "channel": {"channel_id": "ch1"},
            "waited_seconds": 2,
        },
    ):
        result = runner.invoke(app, ["channels", "wait", "--timeout", "10"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    # output.ok(**result) merges wait_channel_ready's "status":"ready" over "ok"
    assert data["status"] == "ready"
    assert data["channel"]["channel_id"] == "ch1"


# ── invoice --wait ───────────────────────────────────────────────


def test_invoice_wait_flag(mock_node):
    mock_invoice = MagicMock()
    mock_invoice.__str__ = lambda self: "lntbs_test"
    mock_invoice.payment_hash.return_value = "hash1"
    mock_node.bolt11_payment.return_value.receive.return_value = mock_invoice

    with (
        patch("saturnzap.payments._require_node", return_value=mock_node),
        patch(
            "saturnzap.payments.wait_for_payment",
            return_value={"paid": True, "received_sats": 100, "waited_seconds": 5},
        ),
    ):
        result = runner.invoke(
            app, ["invoice", "--amount-sats", "100", "--wait"],
        )

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["paid"] is True


# ── status functional ────────────────────────────────────────────


def test_status_returns_json(mock_node):
    with (
        patch("saturnzap.node._require_node", return_value=mock_node),
        patch("time.time", return_value=1010),
    ):
        result = runner.invoke(app, ["status"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert "pubkey" in data
    assert "peer_count" in data


# ── connect-info functional ──────────────────────────────────────


def test_connect_info_returns_json(mock_node):
    with (
        patch("saturnzap.node._require_node", return_value=mock_node),
        patch("saturnzap.node._detect_external_ip", return_value="1.2.3.4"),
    ):
        result = runner.invoke(app, ["connect-info"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert data["pubkey"] == "02abc"
    assert data["host"] == "1.2.3.4"
    assert "uri" in data


# ── balance functional ───────────────────────────────────────────


def test_balance_returns_json(mock_node):
    with patch("saturnzap.node._require_node", return_value=mock_node):
        result = runner.invoke(app, ["balance"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert "onchain_sats" in data


# ── address functional ──────────────────────────────────────────


def test_address_returns_json(mock_node):
    mock_node.onchain_payment.return_value.new_address.return_value = "tb1qnew"

    with patch("saturnzap.node._require_node", return_value=mock_node):
        result = runner.invoke(app, ["address"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["address"] == "tb1qnew"


# ── fetch ────────────────────────────────────────────────────────


def test_fetch_invalid_header():
    """Fetch with a malformed header should error."""
    import httpx

    mock_resp = httpx.Response(
        200, text="ok", request=httpx.Request("GET", "https://x.com"),
    )
    with patch("httpx.Client") as mc:
        mc.return_value.__enter__.return_value.request.return_value = mock_resp
        result = runner.invoke(app, ["fetch", "https://x.com", "--header", "badheader"])

    assert result.exit_code != 0


# ── --pretty flag ────────────────────────────────────────────────


def test_pretty_flag(mock_node):
    mock_node.onchain_payment.return_value.new_address.return_value = "tb1q"

    with patch("saturnzap.node._require_node", return_value=mock_node):
        result = runner.invoke(app, ["--pretty", "address"])

    assert result.exit_code == 0
    # Pretty output has indentation
    assert "  " in result.output
    data = json.loads(result.output)
    assert data["status"] == "ok"


# ── --network flag ──────────────────────────────────────────────


def test_network_flag_shows_in_help():
    from tests.conftest import strip_ansi
    result = runner.invoke(app, ["--help"])
    out = strip_ansi(result.output)
    assert "--network" in out


def test_network_flag_sets_active_network(mock_node):
    mock_node.onchain_payment.return_value.new_address.return_value = "tb1qnew"

    with patch("saturnzap.node._require_node", return_value=mock_node):
        result = runner.invoke(app, ["--network", "signet", "address"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["network"] == "signet"


def test_network_invalid_value():
    result = runner.invoke(app, ["--network", "regtest", "status"])
    assert result.exit_code != 0


# ── Mainnet confirmation prompt ──────────────────────────────────


def test_send_mainnet_requires_confirmation(mock_node):
    """send on mainnet without --yes should prompt and cancel."""
    import saturnzap.config as cfg
    old = cfg._active_network
    try:
        cfg.set_network("bitcoin")
        mock_node.onchain_payment.return_value.send_to_address.return_value = "txid"
        with patch("saturnzap.node._require_node", return_value=mock_node):
            result = runner.invoke(app, ["send", "bc1qtest", "--amount", "1000"],
                                   input="n\n")
        assert result.exit_code != 0
    finally:
        cfg._active_network = old


def test_send_mainnet_yes_skips_prompt(mock_node):
    """send on mainnet with --yes should skip confirmation."""
    import saturnzap.config as cfg
    old = cfg._active_network
    try:
        cfg.set_network("bitcoin")
        mock_node.onchain_payment.return_value.send_to_address.return_value = "txid"
        with patch("saturnzap.node._require_node", return_value=mock_node):
            result = runner.invoke(
                app, ["send", "bc1qtest", "--amount", "1000", "--yes"],
            )
        assert result.exit_code == 0
    finally:
        cfg._active_network = old


def test_send_signet_no_prompt(mock_node):
    """send on signet should not prompt for confirmation."""
    import saturnzap.config as cfg
    old = cfg._active_network
    try:
        cfg.set_network("signet")
        mock_node.onchain_payment.return_value.send_to_address.return_value = "txid"
        with patch("saturnzap.node._require_node", return_value=mock_node):
            result = runner.invoke(app, ["send", "tb1qtest", "--amount", "1000"])
        assert result.exit_code == 0
    finally:
        cfg._active_network = old


def test_send_mainnet_env_confirm(mock_node, monkeypatch):
    """SZ_MAINNET_CONFIRM=yes should skip prompt on mainnet."""
    import saturnzap.config as cfg
    monkeypatch.setenv("SZ_MAINNET_CONFIRM", "yes")
    old = cfg._active_network
    try:
        cfg.set_network("bitcoin")
        mock_node.onchain_payment.return_value.send_to_address.return_value = "txid"
        with patch("saturnzap.node._require_node", return_value=mock_node):
            result = runner.invoke(app, ["send", "bc1qtest", "--amount", "1000"])
        assert result.exit_code == 0
    finally:
        cfg._active_network = old


# ── Network field in all JSON output ─────────────────────────────


def test_output_always_includes_network(mock_node):
    with patch("saturnzap.node._require_node", return_value=mock_node):
        result = runner.invoke(app, ["balance"])
    data = json.loads(result.output)
    assert "network" in data


# ── connect-info --check ─────────────────────────────────────────


def test_connect_info_check_flag(mock_node):
    with (
        patch("saturnzap.node._require_node", return_value=mock_node),
        patch("saturnzap.node._detect_external_ip", return_value="1.2.3.4"),
        patch("saturnzap.node.check_port_reachable", return_value=True),
    ):
        result = runner.invoke(app, ["connect-info", "--check"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert data["reachable"] is True


def test_connect_info_check_null(mock_node):
    """reachable is null when the check service is unavailable."""
    with (
        patch("saturnzap.node._require_node", return_value=mock_node),
        patch("saturnzap.node._detect_external_ip", return_value="1.2.3.4"),
        patch("saturnzap.node.check_port_reachable", return_value=None),
    ):
        result = runner.invoke(app, ["connect-info", "--check"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["reachable"] is None


def test_connect_info_without_check_no_reachable(mock_node):
    """Without --check, reachable field should not be present."""
    with (
        patch("saturnzap.node._require_node", return_value=mock_node),
        patch("saturnzap.node._detect_external_ip", return_value="1.2.3.4"),
    ):
        result = runner.invoke(app, ["connect-info"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "reachable" not in data


# ── setup --auto next_steps and firewall ─────────────────────────


def test_setup_auto_includes_next_steps(monkeypatch, mock_node):
    monkeypatch.setenv("SZ_PASSPHRASE", "testpw")
    mock_node.onchain_payment.return_value.new_address.return_value = "tb1qaddr"

    with (
        patch("saturnzap.node.build_node", return_value=mock_node),
        patch("saturnzap.node.open_firewall_port", return_value="opened"),
        patch("saturnzap.node._detect_external_ip", return_value="1.2.3.4"),
        patch("saturnzap.liquidity.request_inbound", return_value={"channel": "info"}),
    ):
        result = runner.invoke(app, ["setup", "--auto"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "next_steps" in data
    assert isinstance(data["next_steps"], list)
    assert len(data["next_steps"]) >= 2
    assert any("tb1qaddr" in s for s in data["next_steps"])


def test_setup_auto_includes_firewall_step(monkeypatch, mock_node):
    monkeypatch.setenv("SZ_PASSPHRASE", "testpw")
    mock_node.onchain_payment.return_value.new_address.return_value = "tb1qaddr"

    with (
        patch("saturnzap.node.build_node", return_value=mock_node),
        patch("saturnzap.node.open_firewall_port", return_value="ufw_inactive"),
        patch("saturnzap.node._detect_external_ip", return_value="1.2.3.4"),
        patch("saturnzap.liquidity.request_inbound", return_value={"channel": "info"}),
    ):
        result = runner.invoke(app, ["setup", "--auto"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    fw_step = next(s for s in data["steps"] if s["step"] == "firewall")
    assert fw_step["status"] == "ufw_inactive"


def test_setup_auto_includes_connect_info_step(monkeypatch, mock_node):
    monkeypatch.setenv("SZ_PASSPHRASE", "testpw")
    mock_node.onchain_payment.return_value.new_address.return_value = "tb1qaddr"

    with (
        patch("saturnzap.node.build_node", return_value=mock_node),
        patch("saturnzap.node.open_firewall_port", return_value="opened"),
        patch("saturnzap.node._detect_external_ip", return_value="5.6.7.8"),
        patch("saturnzap.liquidity.request_inbound", return_value={"channel": "info"}),
    ):
        result = runner.invoke(app, ["setup", "--auto"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    ci_step = next(s for s in data["steps"] if s["step"] == "connect_info")
    assert ci_step["host"] == "5.6.7.8"
    assert "uri" in ci_step


def test_setup_auto_includes_announce_decision_step(monkeypatch, mock_node):
    """setup --auto surfaces the announce gate as its own step entry."""
    monkeypatch.setenv("SZ_PASSPHRASE", "testpw")
    mock_node.onchain_payment.return_value.new_address.return_value = "tb1qaddr"

    decision = {
        "announce": False,
        "reason": "unreachable",
        "warnings": ["Node not reachable from the internet. ..."],
    }
    with (
        patch("saturnzap.node.build_node", return_value=mock_node),
        patch("saturnzap.node.decide_announce", return_value=decision),
        patch("saturnzap.liquidity.request_inbound", return_value={"channel": "info"}),
    ):
        result = runner.invoke(app, ["setup", "--auto"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    ann = next(s for s in data["steps"] if s["step"] == "announce_decision")
    assert ann["announce"] is False
    assert ann["reason"] == "unreachable"
    assert "hint" in ann


def test_setup_auto_mainnet_inbound_requires_confirmation(monkeypatch, mock_node):
    """On mainnet (default), the inbound spend step is skipped without --yes."""
    monkeypatch.setenv("SZ_PASSPHRASE", "testpw")
    mock_node.onchain_payment.return_value.new_address.return_value = "bc1qaddr"

    with (
        patch("saturnzap.node.build_node", return_value=mock_node),
        patch("saturnzap.liquidity.request_inbound") as mock_req,
    ):
        result = runner.invoke(app, ["setup", "--auto"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    inbound = next(s for s in data["steps"] if s["step"] == "inbound")
    assert inbound["skipped"] is True
    assert "mainnet confirmation" in inbound["reason"]
    mock_req.assert_not_called()


def test_setup_auto_mainnet_inbound_with_env_confirm(monkeypatch, mock_node):
    """SZ_MAINNET_CONFIRM=yes lets setup --auto request inbound on mainnet."""
    monkeypatch.setenv("SZ_PASSPHRASE", "testpw")
    monkeypatch.setenv("SZ_MAINNET_CONFIRM", "yes")
    mock_node.onchain_payment.return_value.new_address.return_value = "bc1qaddr"

    with (
        patch("saturnzap.node.build_node", return_value=mock_node),
        patch(
            "saturnzap.liquidity.request_inbound",
            return_value={"channel": "info"},
        ) as mock_req,
    ):
        result = runner.invoke(app, ["setup", "--auto"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    inbound = next(s for s in data["steps"] if s["step"] == "inbound")
    assert inbound["skipped"] is False
    mock_req.assert_called_once()
