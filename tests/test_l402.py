"""Tests for the L402 module — parsing, caching, and fetch flow."""

from __future__ import annotations

import json
from unittest.mock import patch

import httpx
import pytest
from typer.testing import CliRunner

from saturnzap import l402
from saturnzap.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _clean_data_dir(tmp_path, monkeypatch):
    """Point data dir to a temp directory."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))


# ── Parsing tests ────────────────────────────────────────────────


def test_parse_l402_macaroon_invoice_quoted():
    header = 'LSAT macaroon="AgBheLJ0ZXN0", invoice="lnsb100n1p0..."'
    c = l402.parse_l402_challenge(header)
    assert c.macaroon == "AgBheLJ0ZXN0"
    assert c.invoice == "lnsb100n1p0..."


def test_parse_l402_scheme():
    header = 'L402 macaroon="mac123abc", invoice="lntbs100..."'
    c = l402.parse_l402_challenge(header)
    assert c.macaroon == "mac123abc"
    assert c.invoice == "lntbs100..."


def test_parse_l402_simple_format():
    header = 'LSAT AgBheLJ0ZXN0, invoice="lnsb100n1p0xyz"'
    c = l402.parse_l402_challenge(header)
    assert c.macaroon == "AgBheLJ0ZXN0"
    assert c.invoice == "lnsb100n1p0xyz"


def test_parse_l402_unquoted():
    header = "LSAT macaroon=AgBheLJ0ZXN0, invoice=lnsb100n1p0abc"
    c = l402.parse_l402_challenge(header)
    assert c.macaroon == "AgBheLJ0ZXN0"
    assert c.invoice == "lnsb100n1p0abc"


def test_parse_l402_fails_on_garbage():
    with pytest.raises(SystemExit):
        l402.parse_l402_challenge("Bearer token=abc123")


# ── Token cache tests ────────────────────────────────────────────


def test_cache_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    url = "https://api.example.com/data"
    token = "LSAT mac123:preimage456"

    assert l402._load_cached_token(url) is None
    l402._save_token(url, token)
    assert l402._load_cached_token(url) == token


def test_cache_key_deterministic():
    assert l402._cache_key("https://a.com") == l402._cache_key("https://a.com")
    assert l402._cache_key("https://a.com") != l402._cache_key("https://b.com")


@pytest.mark.parametrize("target", ["https://other.example/paid", "http://entry.example/"])
def test_cross_origin_redirect_stops_before_payment(target):
    from saturnzap.output import CommandError

    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": target})

    real_client = httpx.Client
    with (
        patch("saturnzap.payments.pay_invoice") as pay,
        patch("saturnzap.node._use_ipc", return_value=False),
        patch("httpx.Client", side_effect=lambda **kwargs: real_client(
            transport=httpx.MockTransport(handler), **kwargs,
        )),
        pytest.raises(CommandError) as caught,
    ):
        l402.fetch("https://entry.example/")
    assert caught.value.error_code == "UNSAFE_REDIRECT"
    assert len(requests) == 1
    pay.assert_not_called()


def test_same_origin_payment_retries_final_path():
    requests = []

    def handler(request):
        requests.append((request.url.path, request.headers.get("Authorization")))
        if request.url.path == "/entry":
            return httpx.Response(302, headers={"Location": "/paid"})
        if request.headers.get("Authorization"):
            return httpx.Response(200, text="paid")
        return httpx.Response(402, headers={
            "WWW-Authenticate": 'LSAT macaroon="mac", invoice="invoice"',
        })

    real_client = httpx.Client
    with (
        patch("saturnzap.payments.pay_invoice", return_value={"preimage": "proof"}),
        patch("saturnzap.node._use_ipc", return_value=False),
        patch("httpx.Client", side_effect=lambda **kwargs: real_client(
            transport=httpx.MockTransport(handler), **kwargs,
        )),
    ):
        result = l402.fetch("https://entry.example/entry")
    assert result.http_status == 200
    assert requests == [("/entry", None), ("/paid", None), ("/paid", "LSAT mac:proof")]
    assert l402._load_cached_token("https://entry.example/entry") is None
    assert l402._load_cached_token("https://entry.example/paid") == "LSAT mac:proof"


# ── Fetch flow tests (mocked HTTP) ──────────────────────────────


def test_fetch_non_402_passes_through():
    """A normal 200 response should be returned directly, no LN payment."""
    mock_response = httpx.Response(
        200,
        text='{"data": "hello"}',
        headers={"content-type": "application/json"},
        request=httpx.Request("GET", "https://example.com"),
    )
    with patch("httpx.Client") as mock_client:
        instance = mock_client.return_value.__enter__.return_value
        instance.request.return_value = mock_response

        result = l402.fetch("https://example.com")

    assert result.http_status == 200
    assert result.body == '{"data": "hello"}'
    assert result.payment_hash is None


def test_fetch_402_with_payment():
    """A 402 response should trigger invoice parsing, payment, and retry."""
    challenge_header = 'LSAT macaroon="testmac123", invoice="lntbs100n1ptest"'

    resp_402 = httpx.Response(
        402,
        text="Payment Required",
        headers={"www-authenticate": challenge_header},
        request=httpx.Request("GET", "https://api.example.com/paid"),
    )
    resp_200 = httpx.Response(
        200,
        text='{"result": "paid content"}',
        request=httpx.Request("GET", "https://api.example.com/paid"),
    )

    mock_pay_result = {
        "payment_id": "payid_abc",
        "payment_hash": "abc123",
        "preimage": "pre456",
        "amount_msat": 100_000,
        "fee_msat": 1_000,
    }

    with (
        patch("httpx.Client") as mock_client,
        patch("saturnzap.payments.pay_invoice", return_value=mock_pay_result),
    ):
        instance = mock_client.return_value.__enter__.return_value
        instance.request.side_effect = [resp_402, resp_200]

        result = l402.fetch("https://api.example.com/paid")

    assert result.http_status == 200
    assert result.payment_hash == "abc123"
    assert result.amount_sats == 100
    assert result.fee_sats == 1
    assert "paid content" in result.body


def test_fetch_402_propagates_warnings():
    """Payment warnings from pay_invoice should propagate to FetchResult."""
    challenge_header = 'LSAT macaroon="mac1", invoice="lntbs100n1ptest"'

    resp_402 = httpx.Response(
        402,
        text="Payment Required",
        headers={"www-authenticate": challenge_header},
        request=httpx.Request("GET", "https://api.example.com/paid"),
    )
    resp_200 = httpx.Response(
        200,
        text='{"ok": true}',
        request=httpx.Request("GET", "https://api.example.com/paid"),
    )

    mock_pay_result = {
        "payment_id": "payid_w",
        "payment_hash": "hash_w",
        "preimage": "pre_w",
        "amount_msat": 100_000,
        "warnings": ["Low outbound (15%) on channel with aabbcc… "
                      "— consider opening a new channel or receiving payments."],
    }

    with (
        patch("httpx.Client") as mock_client,
        patch("saturnzap.payments.pay_invoice", return_value=mock_pay_result),
    ):
        instance = mock_client.return_value.__enter__.return_value
        instance.request.side_effect = [resp_402, resp_200]

        result = l402.fetch("https://api.example.com/paid")

    assert result.warnings == mock_pay_result["warnings"]
    assert "Low outbound" in result.warnings[0]


def test_fetch_402_authorization_header_includes_preimage():
    """The retry request should include the preimage in the LSAT header."""
    challenge_header = 'LSAT macaroon="mac_abc", invoice="lntbs100n1ptest"'

    resp_402 = httpx.Response(
        402,
        text="Payment Required",
        headers={"www-authenticate": challenge_header},
        request=httpx.Request("GET", "https://api.example.com/paid"),
    )
    resp_200 = httpx.Response(
        200,
        text='{"ok": true}',
        request=httpx.Request("GET", "https://api.example.com/paid"),
    )

    mock_pay_result = {
        "payment_id": "payid_xyz",
        "payment_hash": "hash_xyz",
        "preimage": "deadbeef01234567",
        "amount_msat": 100_000,
    }

    with (
        patch("httpx.Client") as mock_client,
        patch("saturnzap.payments.pay_invoice", return_value=mock_pay_result),
    ):
        instance = mock_client.return_value.__enter__.return_value
        instance.request.side_effect = [resp_402, resp_200]

        l402.fetch("https://api.example.com/paid")

    # The second call should have the LSAT token with preimage
    retry_call = instance.request.call_args_list[1]
    auth_header = retry_call.kwargs.get("headers", {}).get("Authorization", "")
    assert "mac_abc:deadbeef01234567" in auth_header


def test_fetch_402_no_www_authenticate():
    """A 402 without WWW-Authenticate header should error."""
    resp_402 = httpx.Response(
        402,
        text="Payment Required",
        headers={},
        request=httpx.Request("GET", "https://api.example.com"),
    )

    with patch("httpx.Client") as mock_client:
        instance = mock_client.return_value.__enter__.return_value
        instance.request.return_value = resp_402

        with pytest.raises(SystemExit):
            l402.fetch("https://api.example.com")


def test_fetch_spending_cap_exceeded():
    """If invoice amount exceeds max_sats, abort before paying."""
    challenge_header = 'LSAT macaroon="testmac", invoice="lntbs500n1ptest"'

    resp_402 = httpx.Response(
        402,
        text="Payment Required",
        headers={"www-authenticate": challenge_header},
        request=httpx.Request("GET", "https://api.example.com"),
    )

    # Mock Bolt11Invoice to return an amount above our cap
    with (
        patch("httpx.Client") as mock_client,
        patch("ldk_node.Bolt11Invoice") as mock_inv_cls,
    ):
        instance = mock_client.return_value.__enter__.return_value
        instance.request.return_value = resp_402

        mock_inv = mock_inv_cls.from_str.return_value
        mock_inv.amount_milli_satoshis.return_value = 500_000  # 500 sats

        with pytest.raises(SystemExit):
            l402.fetch("https://api.example.com", max_sats=100)


def test_fetch_spending_cap_msat_exact():
    """An invoice 1 msat over the cap must be rejected (no floor rounding)."""
    challenge_header = 'LSAT macaroon="testmac", invoice="lntbs500n1ptest"'

    resp_402 = httpx.Response(
        402,
        text="Payment Required",
        headers={"www-authenticate": challenge_header},
        request=httpx.Request("GET", "https://api.example.com"),
    )

    with (
        patch("httpx.Client") as mock_client,
        patch("ldk_node.Bolt11Invoice") as mock_inv_cls,
    ):
        instance = mock_client.return_value.__enter__.return_value
        instance.request.return_value = resp_402

        mock_inv = mock_inv_cls.from_str.return_value
        mock_inv.amount_milli_satoshis.return_value = 100_001  # cap + 1 msat

        with pytest.raises(SystemExit):
            l402.fetch("https://api.example.com", max_sats=100)


# ── CLI integration tests ───────────────────────────────────────


def test_fetch_help():
    from tests.conftest import strip_ansi

    result = runner.invoke(app, ["fetch", "--help"])
    assert result.exit_code == 0
    out = strip_ansi(result.output)
    assert "URL" in out or "url" in out
    assert "--max-sats" in out
    assert "--header" in out
    assert "--method" in out


def test_fetch_cli_normal_response():
    """Test the full sz fetch command with a mock 200 response."""
    mock_response = httpx.Response(
        200,
        text='{"data": "test"}',
        headers={"content-type": "application/json"},
        request=httpx.Request("GET", "https://example.com"),
    )

    with patch("httpx.Client") as mock_client:
        instance = mock_client.return_value.__enter__.return_value
        instance.request.return_value = mock_response

        result = runner.invoke(app, ["fetch", "https://example.com", "--yes"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert data["http_status"] == 200
    assert data["body"] == {"data": "test"}


# ── Additional tests ─────────────────────────────────────────────


def test_cache_token_reuse():
    """A cached token should be used on the second fetch (skip payment)."""
    mock_resp_200 = httpx.Response(
        200,
        text='{"data": "cached"}',
        headers={"content-type": "application/json"},
        request=httpx.Request("GET", "https://api.cached.com"),
    )

    # Pre-seed the cache
    l402._save_token("https://api.cached.com", "LSAT mac:pre")

    with patch("httpx.Client") as mock_client:
        instance = mock_client.return_value.__enter__.return_value
        instance.request.return_value = mock_resp_200

        result = l402.fetch("https://api.cached.com")

    assert result.http_status == 200
    # Should have sent Authorization header with cached token
    call_kwargs = instance.request.call_args
    assert call_kwargs.kwargs.get("headers", {}).get("Authorization") == "LSAT mac:pre"


def test_stale_token_evicted(tmp_path, monkeypatch):
    """If a cached token gets a 402, it should be evicted and re-challenged."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    l402._save_token("https://api.stale.com", "LSAT old_mac:old_pre")

    challenge_header = 'LSAT macaroon="newmac", invoice="lntbs100n1pfresh"'
    resp_402 = httpx.Response(
        402, text="", headers={"www-authenticate": challenge_header},
        request=httpx.Request("GET", "https://api.stale.com"),
    )
    resp_200 = httpx.Response(
        200, text='{"ok": true}',
        request=httpx.Request("GET", "https://api.stale.com"),
    )

    mock_pay = {
        "payment_id": "payid_new",
        "payment_hash": "newhash", "preimage": "newpre",
        "amount_msat": 100_000, "fee_msat": 0,
    }

    with (
        patch("httpx.Client") as mock_client,
        patch("saturnzap.payments.pay_invoice", return_value=mock_pay),
    ):
        instance = mock_client.return_value.__enter__.return_value
        # First call (with stale token) -> 402,
        # second (without) -> 402, third (paid) -> 200
        instance.request.side_effect = [resp_402, resp_402, resp_200]

        result = l402.fetch("https://api.stale.com")

    assert result.http_status == 200
    assert result.payment_hash == "newhash"


def test_stale_token_401_evicted_from_cache(tmp_path, monkeypatch):
    """A cached token rejected with 401 should be evicted from the cache."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    url = "https://api.reject.com"
    l402._save_token(url, "LSAT old_mac:old_pre")

    resp_401 = httpx.Response(
        401, text="",
        request=httpx.Request("GET", url),
    )
    resp_200 = httpx.Response(
        200, text='{"ok": true}',
        request=httpx.Request("GET", url),
    )

    with patch("httpx.Client") as mock_client:
        instance = mock_client.return_value.__enter__.return_value
        # First call (with stale token) -> 401, retry without auth -> 200
        instance.request.side_effect = [resp_401, resp_200]

        result = l402.fetch(url)

    assert result.http_status == 200
    assert l402._load_cached_token(url) is None


def test_token_not_cached_without_preimage():
    """A payment with no preimage must not poison the token cache."""
    from saturnzap.output import CommandError

    challenge_header = 'LSAT macaroon="mac_np", invoice="lntbs100n1ptest"'

    resp_402 = httpx.Response(
        402, text="Payment Required",
        headers={"www-authenticate": challenge_header},
        request=httpx.Request("GET", "https://api.nopre.com"),
    )
    mock_pay = {
        "payment_id": "payid_np",
        "payment_hash": "hash_np",
        "preimage": None,
        "amount_msat": 100_000,
    }

    with (
        patch("httpx.Client") as mock_client,
        patch("saturnzap.payments.pay_invoice", return_value=mock_pay) as pay,
        patch("saturnzap.l402._save_token") as mock_save,
    ):
        instance = mock_client.return_value.__enter__.return_value
        instance.request.return_value = resp_402

        for _ in range(2):
            with pytest.raises(CommandError) as caught:
                l402.fetch("https://api.nopre.com")
            assert caught.value.error_code == "PAYMENT_UNRESOLVED"

    pay.assert_called_once()
    mock_save.assert_not_called()


def test_cache_key_length():
    """Cache key should be 32 characters (first 32 of SHA256 hex)."""
    key = l402._cache_key("https://example.com/anything")
    assert len(key) == 32
    assert all(c in "0123456789abcdef" for c in key)
