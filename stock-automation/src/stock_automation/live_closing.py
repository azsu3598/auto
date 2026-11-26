"""Small-cap automated live closing-bet runner (period-approved, fail-closed).

Follows the paper 15:20 decision (`runs/YYYY/MM/DD/KRX_1520/decision.json`),
re-sizes the order strictly inside the approved live capital and loss limits,
and executes through the existing live safety stack (`AccountGuard`, exact
whole-account reconciliation, `LiveOrderExecutor`, `LiveOrderSupervisor`,
and automatic kill-switch engagement on any anomaly or circuit-breaker trip).

Three bounded phases:
  - ENTRY_1522: poll today's paper decision (15:20-15:22 KST, matching rule
    version), re-size to live limits (max 100,000 KRW, max 5,000 KRW stop loss
    including round-trip costs), submit one limit BUY (<= +0.8% for the
    15:20-15:30 KRX closing auction).
  - RECONCILE_1531: after the 15:30 regular-session close, reconcile broker
    fills and holdings (including partial fills and 0-share expiries without
    sending a post-close cancel request) and lock the actual filled quantity
    into the isolated live closing state.
  - EXIT_0910: next trading day at 09:10 KST, verify that program-owned shares
    match the broker holding delta above the protected baseline, submit one
    limit SELL (current -1.0%), perform at most one downward cancel/replace
    (-2.0%) if still unfilled, and on any remaining unfilled quantity cancel
    and engage the kill switch ON. Updates realized PnL, cumulative loss, and
    consecutive-loss circuit breakers (auto kill-switch ON at -10,000 KRW
    cumulative loss or 3 consecutive losing exits).
"""
from __future__ import annotations

import json
import re
import time as time_mod
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from typing import Any, Callable

from .backtest import TradingCosts
from .calendar import TradingCalendar
from .live_execution import _conditional_failure
from .live_plan import ensure_kill_switch_on, tick_floor
from .order_safety import OrderSide
from .portfolio import exit_cash_flow
from .risk import build_position_plan

KST = timezone(timedelta(hours=9))
CLOSING_LIVE_STRATEGY = "CLOSING_BET"
MAX_LIVE_CAPITAL = 100_000
MAX_LIVE_DAILY_LOSS = 5_000
MAX_LIVE_CUMULATIVE_LOSS = 10_000
MAX_CONSECUTIVE_LOSSES = 3
MAX_PERIOD_DAYS = 10
BUY_AUCTION_PREMIUM = 1.008
SELL_FIRST_DISCOUNT = 0.990
SELL_RETRY_DISCOUNT = 0.980
DECISION_POLL_SECONDS = 60
DECISION_POLL_INTERVAL = 5.0
ENTRY_EARLIEST = time(15, 20)
ENTRY_LATEST = time(15, 29)
RECONCILE_EARLIEST = time(15, 31)
RECONCILE_LATEST = time(15, 50)
EXIT_EARLIEST = time(9, 5)
EXIT_LATEST = time(9, 25)


class LiveClosingError(RuntimeError):
    """Raised when a live closing approval or phase violates safety bounds."""


@dataclass(frozen=True, slots=True)
class LiveClosingApproval:
    account_alias: str
    start_date: str
    end_date: str
    approved_dates: tuple[str, ...]
    rule_version: str
    max_order_amount: int = MAX_LIVE_CAPITAL
    max_total_exposure: int = MAX_LIVE_CAPITAL
    max_daily_loss: int = MAX_LIVE_DAILY_LOSS
    max_cumulative_loss: int = MAX_LIVE_CUMULATIVE_LOSS
    max_consecutive_losses: int = MAX_CONSECUTIVE_LOSSES
    buy_fee_bps: float = 1.5
    sell_fee_bps: float = 1.5
    sell_tax_bps: float = 20.0

    def canonical(self) -> str:
        payload = asdict(self)
        payload["approved_dates"] = list(self.approved_dates)
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @property
    def sha256(self) -> str:
        return sha256(self.canonical().encode()).hexdigest()

    @property
    def approval_id(self) -> str:
        return "LCAP-" + self.sha256[:16]

    @property
    def sell_cost_bps(self) -> float:
        return self.sell_fee_bps + self.sell_tax_bps

    @classmethod
    def from_json(cls, text: str) -> "LiveClosingApproval":
        data = json.loads(text)
        if not isinstance(data, dict) or set(data) != set(cls.__dataclass_fields__):
            raise LiveClosingError("approval fields differ from the approved format")
        raw_dates = data.get("approved_dates")
        if not isinstance(raw_dates, list):
            raise LiveClosingError("approved_dates must be a list of ISO dates")
        data = dict(data, approved_dates=tuple(str(d) for d in raw_dates))
        return cls(**data)


def validate_approval(
    approval: LiveClosingApproval,
    *,
    calendar: TradingCalendar | None = None,
) -> None:
    """Validate strict period, calendar, capital, and circuit-breaker bounds."""
    if not approval.account_alias.strip():
        raise LiveClosingError("account_alias is required")
    if not re.fullmatch(r"closing-v[0-9]+\.[0-9]+\.[0-9]+", approval.rule_version):
        raise LiveClosingError("rule_version must match closing-vX.Y.Z")
    if not (1 <= len(approval.approved_dates) <= MAX_PERIOD_DAYS):
        raise LiveClosingError(f"approved_dates must contain 1..{MAX_PERIOD_DAYS} trading days")
    parsed_dates = [date.fromisoformat(d) for d in approval.approved_dates]
    if parsed_dates != sorted(set(parsed_dates)):
        raise LiveClosingError("approved_dates must be strictly increasing without duplicates")
    if approval.start_date != approval.approved_dates[0] or approval.end_date != approval.approved_dates[-1]:
        raise LiveClosingError("start_date/end_date must match the first and last approved_dates")
    for d in parsed_dates:
        if d.weekday() >= 5:
            raise LiveClosingError(f"approved date is a weekend: {d.isoformat()}")
        if calendar is not None:
            calendar.require_automatic_session(d, check_next_session=True)
    if not (0 < approval.max_order_amount <= MAX_LIVE_CAPITAL):
        raise LiveClosingError(f"max_order_amount must be 1..{MAX_LIVE_CAPITAL}")
    if not (0 < approval.max_total_exposure <= MAX_LIVE_CAPITAL):
        raise LiveClosingError(f"max_total_exposure must be 1..{MAX_LIVE_CAPITAL}")
    if approval.max_order_amount > approval.max_total_exposure:
        raise LiveClosingError("max_order_amount cannot exceed max_total_exposure")
    if not (0 < approval.max_daily_loss <= MAX_LIVE_DAILY_LOSS):
        raise LiveClosingError(f"max_daily_loss must be 1..{MAX_LIVE_DAILY_LOSS}")
    if not (0 < approval.max_cumulative_loss <= MAX_LIVE_CUMULATIVE_LOSS):
        raise LiveClosingError(f"max_cumulative_loss must be 1..{MAX_LIVE_CUMULATIVE_LOSS}")
    if not (1 <= approval.max_consecutive_losses <= MAX_CONSECUTIVE_LOSSES):
        raise LiveClosingError(f"max_consecutive_losses must be 1..{MAX_CONSECUTIVE_LOSSES}")


def closing_buy_limit(reference_price: int) -> int:
    """Limit price for 15:20-15:30 KRX closing auction (<= +0.8%, floored to tick)."""
    if reference_price <= 0:
        raise LiveClosingError("reference_price must be positive")
    return max(reference_price, tick_floor(reference_price * BUY_AUCTION_PREMIUM))


def closing_sell_limit(current_price: int, *, retry: bool = False) -> int:
    """Marketable limit price for 09:10 exit (-1.0% first pass, -2.0% single retry)."""
    if current_price <= 0:
        raise LiveClosingError("current_price must be positive")
    factor = SELL_RETRY_DISCOUNT if retry else SELL_FIRST_DISCOUNT
    price = tick_floor(current_price * factor)
    if price <= 0:
        raise LiveClosingError("computed sell limit is non-positive")
    return price


class LiveClosingStore:
    """DynamoDB storage for period approvals, live closing state, and phase runs."""

    def __init__(self, ddb: Any, table_name: str) -> None:
        self.ddb = ddb
        self.table_name = table_name

    def approve_period(self, approval: LiveClosingApproval, *, approved_at: datetime) -> bool:
        validate_approval(approval)
        item = {
            "pk": {"S": f"LIVE_CLOSING#APPROVAL#{approval.approval_id}"},
            "approval_id": {"S": approval.approval_id},
            "approval_sha256": {"S": approval.sha256},
            "approval_json": {"S": approval.canonical()},
            "approved_at": {"S": approved_at.isoformat()},
            "cumulative_realized_pnl": {"N": "0"},
            "consecutive_losses": {"N": "0"},
            "open_position_json": {"S": ""},
        }
        try:
            self.ddb.put_item(
                TableName=self.table_name,
                Item=item,
                ConditionExpression="attribute_not_exists(pk)",
            )
            return True
        except Exception as exc:
            if _conditional_failure(exc):
                return False
            raise

    def load_approval(self, approval_id: str) -> dict[str, Any] | None:
        item = self.ddb.get_item(
            TableName=self.table_name,
            Key={"pk": {"S": f"LIVE_CLOSING#APPROVAL#{approval_id}"}},
            ConsistentRead=True,
        ).get("Item")
        if not item:
            return None
        approval = LiveClosingApproval.from_json(item["approval_json"]["S"])
        if approval.sha256 != item.get("approval_sha256", {}).get("S", ""):
            raise LiveClosingError("stored approval sha256 mismatch")
        raw_pos = item.get("open_position_json", {}).get("S", "")
        return {
            "approval": approval,
            "cumulative_realized_pnl": int(item.get("cumulative_realized_pnl", {"N": "0"})["N"]),
            "consecutive_losses": int(item.get("consecutive_losses", {"N": "0"})["N"]),
            "open_position": json.loads(raw_pos) if raw_pos else None,
        }

    def record_phase_run(
        self,
        approval_id: str,
        trade_date: str,
        phase: str,
        payload: dict[str, Any],
        *,
        once: bool = True,
    ) -> bool:
        kwargs: dict[str, Any] = {
            "TableName": self.table_name,
            "Item": {
                "pk": {"S": f"LIVE_CLOSING#RUN#{approval_id}#{trade_date}#{phase}"},
                "approval_id": {"S": approval_id},
                "trade_date": {"S": trade_date},
                "phase": {"S": phase},
                "payload_json": {"S": json.dumps(payload, ensure_ascii=False, sort_keys=True)},
            },
        }
        if once:
            kwargs["ConditionExpression"] = "attribute_not_exists(pk)"
        try:
            self.ddb.put_item(**kwargs)
            return True
        except Exception as exc:
            if once and _conditional_failure(exc):
                return False
            raise

    def save_open_position(self, approval_id: str, position: dict[str, Any] | None) -> None:
        encoded = json.dumps(position, ensure_ascii=False, sort_keys=True) if position else ""
        self.ddb.update_item(
            TableName=self.table_name,
            Key={"pk": {"S": f"LIVE_CLOSING#APPROVAL#{approval_id}"}},
            UpdateExpression="SET open_position_json = :pos",
            ExpressionAttributeValues={":pos": {"S": encoded}},
        )

    def record_realized_exit(
        self,
        approval_id: str,
        *,
        net_pnl: int,
        cumulative_realized_pnl: int,
        consecutive_losses: int,
    ) -> None:
        self.ddb.update_item(
            TableName=self.table_name,
            Key={"pk": {"S": f"LIVE_CLOSING#APPROVAL#{approval_id}"}},
            UpdateExpression=(
                "SET open_position_json = :empty, "
                "cumulative_realized_pnl = :cum, "
                "consecutive_losses = :streak, "
                "last_realized_pnl = :pnl"
            ),
            ExpressionAttributeValues={
                ":empty": {"S": ""},
                ":cum": {"N": str(cumulative_realized_pnl)},
                ":streak": {"N": str(consecutive_losses)},
                ":pnl": {"N": str(net_pnl)},
            },
        )


@dataclass(frozen=True, slots=True)
class LiveClosingRuntime:
    """Injected runtime dependencies so all scenarios can be tested offline."""

    live_order_enabled: Callable[[], bool]
    kill_switch_active: Callable[[str], bool]
    set_kill_switch_on: Callable[[str, str], None]
    load_paper_decision: Callable[[str], dict[str, Any] | None]
    load_calendar: Callable[[], TradingCalendar]
    current_quote: Callable[[str], tuple[datetime, int]]
    submit_order: Callable[..., dict[str, Any]]
    reconcile_order: Callable[[str], dict[str, Any]]
    cancel_order: Callable[[str], dict[str, Any]]
    program_and_broker_holdings: Callable[[str], tuple[dict[str, int], dict[str, int], dict[str, int]]]
    now: Callable[[], datetime] = lambda: datetime.now(KST)
    sleep: Callable[[float], None] = time_mod.sleep
    notify: Callable[[str, dict[str, Any]], None] | None = None


def _notify_safe(runtime: LiveClosingRuntime, subject: str, payload: dict[str, Any]) -> None:
    if runtime.notify is not None:
        try:
            runtime.notify(subject, payload)
        except Exception:
            pass


def _engage_kill_switch_and_notify(
    runtime: LiveClosingRuntime,
    account_alias: str,
    reason: str,
    payload: dict[str, Any],
) -> None:
    ensure_kill_switch_on(
        lambda: runtime.set_kill_switch_on(account_alias, reason),
        runtime.sleep,
    )
    _notify_safe(runtime, f"[실거래 비상정지 ON] {reason}", payload)


def _check_circuit_breakers(
    approval: LiveClosingApproval,
    cumulative_realized_pnl: int,
    consecutive_losses: int,
) -> str | None:
    if cumulative_realized_pnl <= -approval.max_cumulative_loss:
        return "CUMULATIVE_LOSS_CIRCUIT_BREAKER"
    if consecutive_losses >= approval.max_consecutive_losses:
        return "CONSECUTIVE_LOSS_CIRCUIT_BREAKER"
    return None


def _poll_paper_decision(
    runtime: LiveClosingRuntime,
    trade_date: str,
    *,
    poll_seconds: int = DECISION_POLL_SECONDS,
    poll_interval: float = DECISION_POLL_INTERVAL,
) -> dict[str, Any] | None:
    deadline = runtime.now() + timedelta(seconds=max(0, poll_seconds))
    while True:
        decision = runtime.load_paper_decision(trade_date)
        if decision is not None:
            return decision
        if runtime.now() >= deadline:
            return None
        runtime.sleep(poll_interval)


def _validate_paper_decision(
    decision: dict[str, Any],
    *,
    trade_date: str,
    expected_rule_version: str,
) -> str | None:
    if decision.get("rule_version") != expected_rule_version:
        return "DECISION_RULE_VERSION_MISMATCH"
    raw_decided_at = str(decision.get("decided_at", "")).strip()
    try:
        decided_at = datetime.fromisoformat(raw_decided_at).astimezone(KST)
    except ValueError:
        return "DECISION_TIMESTAMP_INVALID"
    if decided_at.date().isoformat() != trade_date:
        return "DECISION_DATE_MISMATCH"
    if not (ENTRY_EARLIEST <= decided_at.time() <= ENTRY_LATEST):
        return "DECISION_OUTSIDE_ENTRY_WINDOW"
    if decision.get("decision") not in {"BUY", "NO_TRADE"}:
        return "DECISION_TYPE_INVALID"
    return None


def run_closing_entry(
    store: LiveClosingStore,
    approval_id: str,
    runtime: LiveClosingRuntime,
    *,
    poll_seconds: int = DECISION_POLL_SECONDS,
    poll_interval: float = DECISION_POLL_INTERVAL,
) -> dict[str, Any]:
    """Phase 1 (15:22 KST): follow paper BUY decision within live limits."""
    now = runtime.now().astimezone(KST)
    trade_date = now.date().isoformat()
    state = store.load_approval(approval_id)
    if state is None:
        raise LiveClosingError("live closing approval was not found")
    approval: LiveClosingApproval = state["approval"]

    if not runtime.live_order_enabled():
        return {"status": "BLOCKED", "reason": "LIVE_ORDER_DISABLED", "trade_date": trade_date}
    if runtime.kill_switch_active(approval.account_alias):
        return {"status": "BLOCKED", "reason": "KILL_SWITCH_ACTIVE", "trade_date": trade_date}
    if trade_date not in approval.approved_dates:
        return {"status": "BLOCKED", "reason": "DATE_NOT_APPROVED", "trade_date": trade_date}
    if not (ENTRY_EARLIEST <= now.time() <= ENTRY_LATEST):
        return {"status": "BLOCKED", "reason": "OUTSIDE_ENTRY_WINDOW", "trade_date": trade_date}

    calendar = runtime.load_calendar()
    try:
        calendar.require_automatic_session(now.date(), check_next_session=True)
    except ValueError as exc:
        return {"status": "BLOCKED", "reason": f"CALENDAR_BLOCKED:{exc}", "trade_date": trade_date}

    trip = _check_circuit_breakers(
        approval, state["cumulative_realized_pnl"], state["consecutive_losses"]
    )
    if trip:
        result = {"status": "HALTED", "reason": trip, "trade_date": trade_date}
        _engage_kill_switch_and_notify(runtime, approval.account_alias, trip, result)
        return result

    if state["open_position"] is not None:
        result = {"status": "BLOCKED", "reason": "EXISTING_OPEN_POSITION", "trade_date": trade_date}
        _engage_kill_switch_and_notify(runtime, approval.account_alias, "EXISTING_OPEN_POSITION", result)
        return result

    decision = _poll_paper_decision(
        runtime, trade_date, poll_seconds=poll_seconds, poll_interval=poll_interval
    )
    if decision is None:
        result = {"status": "SKIPPED", "reason": "PAPER_DECISION_MISSING", "trade_date": trade_date}
        store.record_phase_run(approval_id, trade_date, "ENTRY_1522", result)
        return result

    bad = _validate_paper_decision(
        decision, trade_date=trade_date, expected_rule_version=approval.rule_version
    )
    if bad is not None:
        result = {"status": "BLOCKED", "reason": bad, "trade_date": trade_date}
        store.record_phase_run(approval_id, trade_date, "ENTRY_1522", result)
        return result

    if decision["decision"] == "NO_TRADE":
        result = {
            "status": "NO_TRADE",
            "trade_date": trade_date,
            "paper_event_id": decision.get("event_id", ""),
        }
        store.record_phase_run(approval_id, trade_date, "ENTRY_1522", result)
        return result

    paper_pos = decision.get("position") or {}
    code = str(paper_pos.get("code", "")).strip()
    name = str(paper_pos.get("name", "")).strip()
    support_price = int(paper_pos.get("stop_price") or 0)
    if not re.fullmatch(r"[0-9]{6}", code) or not name or support_price <= 0:
        result = {"status": "BLOCKED", "reason": "INVALID_PAPER_POSITION", "trade_date": trade_date}
        _engage_kill_switch_and_notify(runtime, approval.account_alias, "INVALID_PAPER_POSITION", result)
        return result

    quote_at, reference_price = runtime.current_quote(code)
    if abs((runtime.now() - quote_at).total_seconds()) > 90:
        result = {"status": "BLOCKED", "reason": "STALE_LIVE_QUOTE", "trade_date": trade_date}
        store.record_phase_run(approval_id, trade_date, "ENTRY_1522", result)
        return result

    limit_price = closing_buy_limit(reference_price)
    plan = build_position_plan(
        cash=approval.max_total_exposure,
        entry_price=limit_price,
        support_price=min(support_price, limit_price - 1),
        max_allocation_pct=approval.max_order_amount / approval.max_total_exposure,
        max_loss=approval.max_daily_loss,
        buy_cost_bps=approval.buy_fee_bps,
        sell_cost_bps=approval.sell_cost_bps,
    )
    if plan is None or plan.quantity <= 0 or plan.invested_amount > approval.max_order_amount:
        result = {
            "status": "NO_TRADE",
            "reason": "LIVE_POSITION_SIZE_ZERO",
            "trade_date": trade_date,
            "code": code,
            "limit_price": limit_price,
        }
        store.record_phase_run(approval_id, trade_date, "ENTRY_1522", result)
        return result

    if not store.record_phase_run(
        approval_id,
        trade_date,
        "ENTRY_1522",
        {"status": "SUBMITTING", "code": code, "quantity": plan.quantity, "limit_price": limit_price},
        once=True,
    ):
        return {"status": "DUPLICATE_SKIPPED", "trade_date": trade_date}

    try:
        order = runtime.submit_order(
            side=OrderSide.BUY,
            code=code,
            name=name,
            quantity=plan.quantity,
            limit_price=limit_price,
            reference_price=reference_price,
            reference_at=quote_at,
            account_alias=approval.account_alias,
            event_id=f"LIVE-CLOSE-{trade_date}-{code}",
        )
    except Exception as exc:
        result = {
            "status": "FAILED",
            "reason": f"BUY_SUBMIT_ERROR:{type(exc).__name__}",
            "trade_date": trade_date,
            "code": code,
        }
        _engage_kill_switch_and_notify(runtime, approval.account_alias, "BUY_SUBMIT_ERROR", result)
        return result

    if order.get("status") != "BROKER_ACCEPTED" or not order.get("intent_id"):
        result = {
            "status": "FAILED",
            "reason": f"BUY_NOT_ACCEPTED:{order.get('status')}",
            "trade_date": trade_date,
            "code": code,
        }
        _engage_kill_switch_and_notify(runtime, approval.account_alias, "BUY_NOT_ACCEPTED", result)
        return result

    pending_position = {
        "status": "PENDING_FILL",
        "trade_date": trade_date,
        "code": code,
        "name": name,
        "ordered_quantity": plan.quantity,
        "filled_quantity": 0,
        "limit_price": limit_price,
        "entry_price": limit_price,
        "intent_id": order["intent_id"],
        "broker_order_no": order.get("broker_order_no", ""),
    }
    store.save_open_position(approval_id, pending_position)
    result = {
        "status": "BUY_SUBMITTED",
        "trade_date": trade_date,
        "code": code,
        "name": name,
        "quantity": plan.quantity,
        "limit_price": limit_price,
        "intent_id": order["intent_id"],
    }
    _notify_safe(runtime, f"[실거래 종가매수 접수] {name} {plan.quantity}주", result)
    return result


def run_closing_reconcile(
    store: LiveClosingStore,
    approval_id: str,
    runtime: LiveClosingRuntime,
) -> dict[str, Any]:
    """Phase 2 (15:31 KST): reconcile post-close fills and lock actual quantity."""
    now = runtime.now().astimezone(KST)
    trade_date = now.date().isoformat()
    state = store.load_approval(approval_id)
    if state is None:
        raise LiveClosingError("live closing approval was not found")
    approval: LiveClosingApproval = state["approval"]
    pos = state["open_position"]

    if pos is None:
        return {"status": "NO_PENDING_ORDER", "trade_date": trade_date}
    if pos.get("status") != "PENDING_FILL":
        return {"status": "ALREADY_RECONCILED", "trade_date": trade_date, "position": pos}
    if not (RECONCILE_EARLIEST <= now.time() <= RECONCILE_LATEST):
        return {"status": "BLOCKED", "reason": "OUTSIDE_RECONCILE_WINDOW", "trade_date": trade_date}

    try:
        rec = runtime.reconcile_order(pos["intent_id"])
        broker_holdings, baseline_holdings, program_holdings = runtime.program_and_broker_holdings(
            approval.account_alias
        )
    except Exception as exc:
        result = {"status": "FAILED", "reason": f"RECONCILE_ERROR:{type(exc).__name__}", "trade_date": trade_date}
        _engage_kill_switch_and_notify(runtime, approval.account_alias, "RECONCILE_ERROR", result)
        return result

    code = pos["code"]
    filled_qty = int(rec.get("filled_quantity", 0))
    fill_price = int(rec.get("average_fill_price") or pos["limit_price"])
    broker_delta = broker_holdings.get(code, 0) - baseline_holdings.get(code, 0)
    program_qty = program_holdings.get(code, 0)

    if filled_qty < 0 or broker_delta != filled_qty or program_qty != filled_qty:
        result = {
            "status": "FAILED",
            "reason": "HOLDING_RECONCILIATION_MISMATCH",
            "trade_date": trade_date,
            "code": code,
            "filled_quantity": filled_qty,
            "broker_delta": broker_delta,
            "program_quantity": program_qty,
        }
        _engage_kill_switch_and_notify(
            runtime, approval.account_alias, "HOLDING_RECONCILIATION_MISMATCH", result
        )
        return result

    if filled_qty == 0:
        store.save_open_position(approval_id, None)
        result = {
            "status": "UNFILLED_EXPIRED",
            "trade_date": trade_date,
            "code": code,
            "name": pos["name"],
            "filled_quantity": 0,
        }
        store.record_phase_run(approval_id, trade_date, "RECONCILE_1531", result, once=False)
        _notify_safe(runtime, f"[실거래 종가 미체결] {pos['name']}", result)
        return result

    confirmed = dict(
        pos,
        status="OPEN",
        filled_quantity=filled_qty,
        entry_price=fill_price,
        partial_fill=filled_qty < int(pos["ordered_quantity"]),
    )
    store.save_open_position(approval_id, confirmed)
    result = {
        "status": "PARTIALLY_FILLED" if confirmed["partial_fill"] else "FILLED",
        "trade_date": trade_date,
        "code": code,
        "name": pos["name"],
        "filled_quantity": filled_qty,
        "entry_price": fill_price,
    }
    store.record_phase_run(approval_id, trade_date, "RECONCILE_1531", result, once=False)
    _notify_safe(runtime, f"[실거래 종가 체결 확정] {pos['name']} {filled_qty}주 @ {fill_price:,}원", result)
    return result


def run_closing_exit(
    store: LiveClosingStore,
    approval_id: str,
    runtime: LiveClosingRuntime,
    *,
    retry_wait_seconds: float = 120.0,
    final_wait_seconds: float = 180.0,
) -> dict[str, Any]:
    """Phase 3 (09:10 KST): sell exact program-owned shares with 1 downward retry."""
    now = runtime.now().astimezone(KST)
    trade_date = now.date().isoformat()
    state = store.load_approval(approval_id)
    if state is None:
        raise LiveClosingError("live closing approval was not found")
    approval: LiveClosingApproval = state["approval"]
    pos = state["open_position"]

    if pos is None:
        return {"status": "NO_OPEN_POSITION", "trade_date": trade_date}
    if pos.get("status") != "OPEN" or int(pos.get("filled_quantity", 0)) <= 0:
        result = {"status": "FAILED", "reason": "UNRECONCILED_POSITION_STATE", "trade_date": trade_date}
        _engage_kill_switch_and_notify(runtime, approval.account_alias, "UNRECONCILED_POSITION_STATE", result)
        return result
    if not runtime.live_order_enabled():
        return {"status": "BLOCKED", "reason": "LIVE_ORDER_DISABLED", "trade_date": trade_date}
    if runtime.kill_switch_active(approval.account_alias):
        return {"status": "BLOCKED", "reason": "KILL_SWITCH_ACTIVE", "trade_date": trade_date}
    if not (EXIT_EARLIEST <= now.time() <= EXIT_LATEST):
        return {"status": "BLOCKED", "reason": "OUTSIDE_EXIT_WINDOW", "trade_date": trade_date}

    code = pos["code"]
    name = pos["name"]
    target_qty = int(pos["filled_quantity"])
    entry_price = int(pos["entry_price"])

    try:
        broker_holdings, baseline_holdings, program_holdings = runtime.program_and_broker_holdings(
            approval.account_alias
        )
    except Exception as exc:
        result = {"status": "FAILED", "reason": f"EXIT_HOLDING_READ_ERROR:{type(exc).__name__}"}
        _engage_kill_switch_and_notify(runtime, approval.account_alias, "EXIT_HOLDING_READ_ERROR", result)
        return result

    broker_delta = broker_holdings.get(code, 0) - baseline_holdings.get(code, 0)
    program_qty = program_holdings.get(code, 0)
    if broker_delta != target_qty or program_qty != target_qty:
        result = {
            "status": "FAILED",
            "reason": "EXIT_HOLDING_MISMATCH",
            "code": code,
            "expected": target_qty,
            "broker_delta": broker_delta,
            "program_quantity": program_qty,
        }
        _engage_kill_switch_and_notify(runtime, approval.account_alias, "EXIT_HOLDING_MISMATCH", result)
        return result

    total_sold = 0
    weighted_sell_value = 0
    remaining = target_qty
    for attempt in (0, 1):
        quote_at, current_price = runtime.current_quote(code)
        limit_price = closing_sell_limit(current_price, retry=attempt == 1)
        order = runtime.submit_order(
            side=OrderSide.SELL,
            code=code,
            name=name,
            quantity=remaining,
            limit_price=limit_price,
            reference_price=current_price,
            reference_at=quote_at,
            account_alias=approval.account_alias,
            event_id=f"LIVE-EXIT-{trade_date}-{code}-{attempt}",
        )
        if order.get("status") != "BROKER_ACCEPTED" or not order.get("intent_id"):
            result = {"status": "FAILED", "reason": f"SELL_NOT_ACCEPTED:{order.get('status')}", "code": code}
            _engage_kill_switch_and_notify(runtime, approval.account_alias, "SELL_NOT_ACCEPTED", result)
            return result
        runtime.sleep(retry_wait_seconds if attempt == 0 else final_wait_seconds)
        rec = runtime.reconcile_order(order["intent_id"])
        filled_now = int(rec.get("filled_quantity", 0))
        avg_now = int(rec.get("average_fill_price") or limit_price)
        total_sold += filled_now
        weighted_sell_value += filled_now * avg_now
        remaining = target_qty - total_sold
        if remaining <= 0:
            break
        runtime.cancel_order(order["intent_id"])

    if remaining > 0:
        result = {
            "status": "FAILED",
            "reason": "SELL_UNFILLED_MANUAL_INTERVENTION_REQUIRED",
            "trade_date": trade_date,
            "code": code,
            "sold_quantity": total_sold,
            "remaining_quantity": remaining,
        }
        _engage_kill_switch_and_notify(
            runtime, approval.account_alias, "SELL_UNFILLED_MANUAL_INTERVENTION_REQUIRED", result
        )
        return result

    avg_exit_price = round(weighted_sell_value / total_sold)
    costs = TradingCosts(
        buy_fee_bps=approval.buy_fee_bps,
        sell_fee_bps=approval.sell_fee_bps,
        sell_tax_bps=approval.sell_tax_bps,
    )
    cash_flow = exit_cash_flow(
        entry_price=entry_price,
        exit_price=avg_exit_price,
        quantity=total_sold,
        costs=costs,
    )
    new_cum_pnl = state["cumulative_realized_pnl"] + cash_flow.net_pnl
    new_streak = (state["consecutive_losses"] + 1) if cash_flow.net_pnl < 0 else 0
    store.record_realized_exit(
        approval_id,
        net_pnl=cash_flow.net_pnl,
        cumulative_realized_pnl=new_cum_pnl,
        consecutive_losses=new_streak,
    )
    trip = _check_circuit_breakers(approval, new_cum_pnl, new_streak)
    result = {
        "status": "EXITED",
        "trade_date": trade_date,
        "code": code,
        "name": name,
        "quantity": total_sold,
        "entry_price": entry_price,
        "exit_price": avg_exit_price,
        "net_pnl": cash_flow.net_pnl,
        "fees_taxes": cash_flow.total_costs,
        "cumulative_realized_pnl": new_cum_pnl,
        "consecutive_losses": new_streak,
        "circuit_breaker_tripped": trip,
    }
    store.record_phase_run(approval_id, trade_date, "EXIT_0910", result, once=False)
    if trip:
        _engage_kill_switch_and_notify(runtime, approval.account_alias, trip, result)
    else:
        _notify_safe(runtime, f"[실거래 09:10 청산 완료] {name} 순손익 {cash_flow.net_pnl:+,}원", result)
    return result
