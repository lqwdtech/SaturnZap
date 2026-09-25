"""Persistent, fail-closed spending reservations shared by wallet entry points."""

from __future__ import annotations

import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from saturnzap import output
from saturnzap.config import _load_config_raw, data_dir

_request_limits: ContextVar[dict | None] = ContextVar("spending_limits", default=None)


def _positive(value: object, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        output.error(
            "INVALID_SPENDING_POLICY", f"{name} must be a non-negative integer.",
        )
    try:
        parsed = int(str(value))
    except (ValueError, TypeError):
        output.error(
            "INVALID_SPENDING_POLICY", f"{name} must be a non-negative integer.",
        )
    if parsed < 0:
        output.error("INVALID_SPENDING_POLICY", f"{name} must be non-negative.")
    return parsed


def _minimum(*values: int | None) -> int | None:
    defined = [value for value in values if value is not None]
    return min(defined) if defined else None


def request_limits() -> dict | None:
    return _request_limits.get()


@contextmanager
def request_scope(limits: dict | None):
    if limits is not None:
        if not isinstance(limits, dict) or set(limits) - {"max_sats", "daily_sats"}:
            output.error("INVALID_SPENDING_POLICY", "Invalid request policy.")
        limits = {name: _positive(value, name) for name, value in limits.items()}
    previous = _request_limits.get() or {}
    combined = {
        name: _minimum(previous.get(name), (limits or {}).get(name))
        for name in ("max_sats", "daily_sats")
    }
    token = _request_limits.set(combined)
    try:
        yield
    finally:
        _request_limits.reset(token)


def policy() -> dict:
    configured = _load_config_raw().get("spending", {})
    if not isinstance(configured, dict):
        output.error("INVALID_SPENDING_POLICY", "spending must be a TOML table.")
    limits = _request_limits.get() or {}
    cap = _positive(
        os.environ.get("SZ_MAX_SPEND_SATS", configured.get("max_payment_sats")),
        "max_payment_sats",
    )
    daily = _positive(
        os.environ.get("SZ_DAILY_SPEND_SATS", configured.get("daily_limit_sats")),
        "daily_limit_sats",
    )
    fee = _positive(
        os.environ.get("SZ_MAX_ROUTING_FEE_SATS", configured.get("max_fee_sats", 1000)),
        "max_fee_sats",
    )
    return {
        "max_sats": _minimum(cap, limits.get("max_sats")),
        "daily_sats": _minimum(daily, limits.get("daily_sats")),
        "fee_sats": fee,
        "allow_onchain": os.environ.get("SZ_ALLOW_ONCHAIN_SPENDING") == "1"
        or configured.get("allow_onchain_spending") is True,
    }


def effective_cap(client_cap: int | None = None) -> int | None:
    return _minimum(_positive(client_cap, "max_sats"), policy()["max_sats"])


@contextmanager
def _database():
    path = data_dir() / "spending.sqlite3"
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    os.fchmod(descriptor, 0o600)
    os.close(descriptor)
    connection = sqlite3.connect(path, timeout=15)
    try:
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS reservations "
            "(id TEXT PRIMARY KEY, created REAL NOT NULL, "
            "amount INTEGER NOT NULL, pending INTEGER NOT NULL)",
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS payments "
            "(reservation_id TEXT PRIMARY KEY, payment_id TEXT NOT NULL)",
        )
        connection.commit()
        connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    finally:
        connection.close()


@dataclass
class Reservation:
    identifier: str
    amount_sats: int
    fee_msat: int

    def bind_payment(self, payment_id: str) -> None:
        with _database() as database:
            database.execute(
                "INSERT INTO payments VALUES (?, ?)",
                (self.identifier, str(payment_id)),
            )

    def settle(self, actual_sats: int | None = None) -> None:
        amount = self.amount_sats if actual_sats is None else actual_sats
        if type(amount) is not int or not 0 <= amount <= self.amount_sats:
            output.error("INVALID_SPENDING_POLICY", "Invalid settlement amount.")
        with _database() as database:
            database.execute(
                "UPDATE reservations SET amount=?, pending=0, created=? "
                "WHERE id=? AND pending=1",
                (amount, time.time(), self.identifier),
            )


def reconcile(node) -> None:
    from saturnzap.payments import _payment_status_str

    with _database() as database:
        pending = database.execute(
            "SELECT reservations.id, reservations.amount, payments.payment_id "
            "FROM reservations JOIN payments "
            "ON reservations.id=payments.reservation_id "
            "WHERE pending=1",
        ).fetchall()
    if not pending:
        return
    history = {str(payment.id): payment for payment in node.list_payments()}
    for identifier, reserved, payment_id in pending:
        payment = history.get(payment_id)
        if payment is None:
            continue
        status = _payment_status_str(payment.status)
        reservation = Reservation(identifier, reserved, 0)
        if status == "failed":
            reservation.settle(0)
        elif status == "succeeded":
            amount, fee = payment.amount_msat, payment.fee_paid_msat
            actual = None
            if type(amount) is int and type(fee) is int and amount >= 0 and fee >= 0:
                actual = -(-(amount + fee) // 1000)
            reservation.settle(actual)


def reserve(
    amount_sats: int, *, max_sats: int | None = None, onchain: bool = False,
) -> Reservation:
    if type(amount_sats) is not int or amount_sats < 0:
        output.error("INVALID_ARGS", "Spending amount must be a non-negative integer.")
    settings = policy()
    cap = _minimum(settings["max_sats"], _positive(max_sats, "max_sats"))
    daily = settings["daily_sats"]
    if (
        onchain and (cap is not None or daily is not None)
        and not settings["allow_onchain"]
    ):
        output.error(
            "SPENDING_DISABLED",
            "Bounded policies disable on-chain/channel operations unless the "
            "operator sets SZ_ALLOW_ONCHAIN_SPENDING=1. Fees cannot be capped by LDK.",
        )
    with _database() as database:
        spent = database.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM reservations "
            "WHERE pending=1 OR created>=?", (time.time() - 86400,),
        ).fetchone()[0]
        available = _minimum(cap, None if daily is None else max(0, daily - spent))
        if available is not None and amount_sats > available:
            output.error(
                "SPENDING_CAP_EXCEEDED",
                "Payment exceeds the per-request or rolling 24-hour spending budget.",
            )
        fee_sats = 0 if onchain else settings["fee_sats"]
        if available is not None:
            fee_sats = min(fee_sats, available - amount_sats)
        identifier = uuid.uuid4().hex
        reserved = amount_sats + fee_sats
        database.execute(
            "INSERT INTO reservations VALUES (?, ?, ?, 1)",
            (identifier, time.time(), reserved),
        )
    return Reservation(identifier, reserved, fee_sats * 1000)


def route_parameters(reservation: Reservation):
    from ldk_node import RouteParametersConfig, default_config

    parameters = default_config().route_parameters
    if parameters is None:
        parameters = RouteParametersConfig(
            max_total_routing_fee_msat=reservation.fee_msat,
            max_total_cltv_expiry_delta=1008,
            max_path_count=10,
            max_channel_saturation_power_of_half=2,
        )
    parameters.max_total_routing_fee_msat = reservation.fee_msat
    return parameters
