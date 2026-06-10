"""Liquidity intelligence — channel health, recommendations, inbound requests."""

from __future__ import annotations

from saturnzap import lqwd, node, output
from saturnzap.config import load_liquidity_config
from saturnzap.node import _use_ipc


def _health_score(channel: dict) -> int:
    """Compute a 0–100 health score based on outbound/capacity ratio.

    A balanced channel has ~50% outbound.  Score drops toward 0 when
    the channel is fully depleted in either direction.
    """
    capacity = channel["channel_value_sats"]
    if capacity == 0:
        return 0
    outbound_sats = channel["outbound_capacity_msat"] // 1000
    ratio = outbound_sats / capacity
    # Score peaks at 50% outbound, drops linearly toward 0% or 100%
    return round(min(ratio, 1.0 - ratio) * 2 * 100)


def _health_label(score: int) -> str:
    """Map a 0–100 score to a human-readable label."""
    if score >= 40:
        return "healthy"
    if score >= 20:
        return "warning"
    return "critical"


def _generate_recommendations(
    channels: list[dict],
    balance: dict,
    cfg: dict,
) -> list[str]:
    """Return actionable recommendations based on channel state and thresholds."""
    recs: list[str] = []
    outbound_thresh = cfg.get("outbound_threshold_percent", 20)
    inbound_thresh = cfg.get("inbound_threshold_percent", 20)

    if not channels:
        recs.append(
            "No channels open. Open a channel to send/receive "
            "Lightning payments."
        )
        if balance.get("spendable_onchain_sats", 0) > 0:
            recs.append(
                "On-chain funds available. Use 'sz channels open' to create a channel."
            )
        return recs

    usable = [c for c in channels if c["is_usable"]]
    pending = [c for c in channels if not c["is_channel_ready"]]
    if pending:
        recs.append(
            f"{len(pending)} channel(s) awaiting confirmation — "
            "wait for on-chain blocks."
        )

    for ch in usable:
        cap = ch["channel_value_sats"]
        if cap == 0:
            continue
        outbound_pct = (ch["outbound_capacity_msat"] // 1000) / cap * 100
        inbound_pct = (ch["inbound_capacity_msat"] // 1000) / cap * 100

        peer = ch["counterparty_node_id"][:12]
        if outbound_pct < outbound_thresh:
            recs.append(
                f"Low outbound ({outbound_pct:.0f}%) on channel with {peer}… — "
                "consider opening a new channel or receiving payments."
            )
        if inbound_pct < inbound_thresh:
            recs.append(
                f"Low inbound ({inbound_pct:.0f}%) on channel with {peer}… — "
                "request inbound liquidity or spend some sats."
            )

    return recs


def post_payment_warnings(channels: list[dict]) -> list[str]:
    """Return warnings when outbound capacity is low after a payment.

    Accepts the channel dicts from ``node.list_channels()``.
    Returns an empty list when all channels are healthy.
    """
    cfg = load_liquidity_config()
    outbound_thresh = cfg.get("outbound_threshold_percent", 20)
    warnings: list[str] = []

    usable = [c for c in channels if c.get("is_usable")]
    for ch in usable:
        cap = ch["channel_value_sats"]
        if cap == 0:
            continue
        outbound_pct = (ch["outbound_capacity_msat"] // 1000) / cap * 100
        if outbound_pct < outbound_thresh:
            peer = ch["counterparty_node_id"][:12]
            warnings.append(
                f"Low outbound ({outbound_pct:.0f}%) on channel with {peer}… "
                "— consider opening a new channel or receiving payments."
            )

    return warnings


def balance_warnings(balance: dict) -> list[str]:
    """Return warnings for balance-related issues.

    Accepts the dict from ``node.get_balance()``.
    Returns an empty list when everything looks healthy.
    """
    warnings: list[str] = []
    channels = balance.get("channels", [])

    if not channels:
        if balance.get("spendable_onchain_sats", 0) > 0:
            warnings.append(
                "On-chain funds available but no Lightning channels. "
                "Use 'sz channels open --lsp lqwd' to start sending payments."
            )
        else:
            warnings.append(
                "No channels and no on-chain funds. "
                "Fund your wallet with 'sz address' to get started."
            )
        return warnings

    usable = [c for c in channels if c.get("is_usable")]
    if usable and all(_health_score(c) < 20 for c in usable):
        warnings.append(
            "All channels critically low. "
            "Open a new channel to restore sending capacity."
        )

    return warnings


def get_status() -> dict:
    """Return a liquidity status report with per-channel health and recommendations."""
    if _use_ipc():
        from saturnzap.node import _ipc

        return _ipc("get_liquidity_status")
    balance = node.get_balance()
    channels = balance["channels"]
    cfg = load_liquidity_config()

    scored: list[dict] = []
    for ch in channels:
        score = _health_score(ch)
        scored.append({
            "channel_id": ch["channel_id"],
            "counterparty_node_id": ch["counterparty_node_id"],
            "channel_value_sats": ch["channel_value_sats"],
            "outbound_capacity_msat": ch["outbound_capacity_msat"],
            "inbound_capacity_msat": ch["inbound_capacity_msat"],
            "is_usable": ch["is_usable"],
            "health_score": score,
            "health_label": _health_label(score),
        })

    recs = _generate_recommendations(channels, balance, cfg)

    # Flag channels with offline peers (D2: stale channel detection)
    stale: list[dict] = []
    for ch in channels:
        if ch["is_channel_ready"] and not ch["is_usable"]:
            stale.append({
                "channel_id": ch["channel_id"],
                "counterparty_node_id": ch["counterparty_node_id"],
                "recommendation": (
                    "Peer offline — channel unusable. "
                    "Consider force-closing if persistent."
                ),
            })
    if stale:
        recs.append(
            f"{len(stale)} channel(s) have offline peers. "
            "Use 'sz channels close --force' if prolonged."
        )

    return {
        "channels": scored,
        "total_channels": len(scored),
        "usable_channels": sum(1 for c in scored if c["is_usable"]),
        "onchain_sats": balance["onchain_sats"],
        "lightning_sats": balance["lightning_sats"],
        "recommendations": recs,
        "stale_channels": stale,
    }


def request_inbound(
    amount_sats: int,
    region: str | None = None,
) -> dict:
    """Request inbound liquidity from an LQWD node.

    Currently implemented as a channel open with push_msat.
    TODO: Replace with LSPS2 JIT channel request when LQWD fleet supports it.
    """
    if amount_sats <= 0:
        output.error("INVALID_ARGS", "amount_sats must be positive.")
    if _use_ipc():
        from saturnzap.node import _ipc

        return _ipc("request_inbound", amount_sats=amount_sats, region=region)
    if region:
        nodes = lqwd.list_nodes(region)
        if not nodes:
            output.error(
                "UNKNOWN_REGION",
                f"No LQWD node in region '{region}'. "
                f"Available: {', '.join(n['region'] for n in lqwd.NODES)}",
            )
        target = nodes[0]
    else:
        target = lqwd.get_nearest()

    # Connect to the LQWD peer
    node.connect_peer(target["pubkey"], target["address"])

    # Open a channel pushing sats to the remote side to get inbound capacity.
    # The push amount is a fee we pay for the inbound — set at 1% minimum.
    push_sats = max(amount_sats // 100, 1000)
    channel_sats = amount_sats + push_sats

    # Resolve the announce decision via the auto gate. Agents on reachable
    # mainnet nodes get an announced channel by default, joining the gossip
    # graph and becoming routing nodes. Unreachable nodes fall back to a
    # private channel with an actionable hint in the warnings list.
    decision = node.decide_announce(None)

    ucid = node.open_channel(
        target["pubkey"],
        target["address"],
        channel_sats,
        push_msat=push_sats * 1000,
        announce=decision["announce"],
    )

    result: dict = {
        "user_channel_id": ucid,
        "lqwd_node": target["alias"],
        "lqwd_region": target["region"],
        "channel_capacity_sats": channel_sats,
        "inbound_sats": amount_sats,
        "fee_sats": push_sats,
        "announce": decision["announce"],
        "announce_reason": decision["reason"],
        "message": (
            f"Inbound liquidity request sent to {target['alias']}. "
            "Channel will be usable after on-chain confirmation."
        ),
    }
    if decision["warnings"]:
        result["warnings"] = decision["warnings"]
    return result
