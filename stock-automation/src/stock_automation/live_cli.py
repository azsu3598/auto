from __future__ import annotations

import json
import os
import signal
import time
from dataclasses import replace
from hashlib import sha256
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from .live_broker import KiwoomLiveBroker
from .live_plan import (
    KILL_SWITCH_BACKSTOP_MINUTES,
    PLAN_STRATEGY,
    BrokerTestPlan,
    LivePlanStore,
    PlanAlreadyClaimed,
    PlanError,
    PlanRuntime,
    ensure_kill_switch_on,
    run_plan,
    validate_plan,
)
from .live_execution import (
    AccountGuard,
    DynamoLiveOrderStore,
    LiveOrderExecutor,
    LiveOrderSupervisor,
    LiveOrderState,
    apply_order_book,
    holding_mismatches,
)
from .order_safety import (
    LiveOrderPolicy,
    OrderSide,
    UserApproval,
    approval_challenge,
    authorize_live_order,
    build_order_intent,
)
from .providers.reliable import KiwoomRetryPolicy, ReliableKiwoomClient

KST = timezone(timedelta(hours=9))


def prepare(args) -> int:
    now = datetime.now(KST)
    account_alias = _approved_account_alias(args.account_alias)
    raw, read = _real_clients()
    del raw
    observed_at, reference_price = _current_quote(read, args.code)
    event_id = args.event_id or f"LIVE-{now:%Y%m%d%H%M%S}-{args.code}"
    intent = build_order_intent(
        event_id=event_id,
        strategy=args.strategy,
        side=OrderSide(args.side),
        code=args.code,
        name=args.name,
        quantity=args.quantity,
        limit_price=args.limit_price,
        reference_price=reference_price,
        reference_at=observed_at,
        created_at=now,
        account_alias=account_alias,
        ttl_seconds=_policy().approval_ttl_seconds,
    )
    store = _store(args.table)
    inserted = store.create_pending(intent, created_at=now)
    result = {
        "status": "PENDING_APPROVAL" if inserted else "DUPLICATE_INTENT",
        "intent": intent.to_dict(),
        "approval_challenge": approval_challenge(intent),
        "warning": "REAL ORDER: approval and execution must occur before expires_at",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if inserted else 2


def approve(args) -> int:
    now = datetime.now(KST)
    store = _store(args.table)
    stored = store.load(args.intent_id)
    if stored is None:
        raise RuntimeError("live order intent was not found")
    if stored.state != LiveOrderState.PENDING_APPROVAL:
        raise RuntimeError(f"order is not pending approval: {stored.state.value}")
    if now > stored.intent.expires_at:
        raise RuntimeError("order intent expired; prepare a new order")
    expected = approval_challenge(stored.intent)
    if args.challenge != expected:
        raise RuntimeError("approval challenge does not match the exact order")
    approval = UserApproval(
        intent_id=stored.intent.intent_id,
        challenge=args.challenge,
        approved_at=now,
        approved_by="USER",
    )
    if not store.approve(stored.intent, approval, updated_at=now):
        raise RuntimeError("approval state changed concurrently; no order was submitted")
    print(json.dumps({
        "status": "READY",
        "intent_id": stored.intent.intent_id,
        "expires_at": stored.intent.expires_at.isoformat(),
    }, ensure_ascii=False))
    return 0


def execute(args) -> int:
    now = datetime.now(KST)
    if os.getenv("LIVE_ORDER_ENABLED", "") != "1":
        raise RuntimeError("LIVE_ORDER_ENABLED must be exactly 1")
    store = _store(args.table)
    stored = store.load(args.intent_id)
    if stored is None or stored.state != LiveOrderState.READY or stored.approval is None:
        raise RuntimeError("order is not in READY state with exact user approval")
    account_alias = _approved_account_alias(stored.intent.account_alias)
    if store.kill_switch_active(account_alias=account_alias):
        raise RuntimeError("live kill switch is active")
    # One live execution at a time: cash, exposure and per-code checks below
    # must not race another order that has not been recorded yet.
    if not store.acquire_execution_lock(stored.intent.intent_id, acquired_at=now):
        raise RuntimeError("another live execution is in progress; no order was submitted")
    try:
        return _execute_locked(args, store, stored, account_alias, now)
    finally:
        store.release_execution_lock(stored.intent.intent_id)


def _execute_locked(args, store, stored, account_alias: str, now: datetime,
                    policy: LiveOrderPolicy | None = None) -> int:
    policy = policy or _policy()
    guard = store.load_account_guard()
    if guard is None:
        raise RuntimeError("protected account baseline is missing")
    raw, read = _real_clients()
    observed_fingerprint = _verified_account_fingerprint(read, account_alias)
    if guard.account_alias != account_alias or guard.account_fingerprint != observed_fingerprint:
        raise RuntimeError("account guard does not match the active account")

    observed_at, current_price = _current_quote(read, stored.intent.code)
    if abs((now - observed_at).total_seconds()) > policy.maximum_quote_age_seconds:
        raise RuntimeError("current quote is stale")
    # The exact approved limit cannot be changed. This current quote check only
    # confirms the market has not moved beyond the approved buy-slippage envelope.
    if stored.intent.side == OrderSide.BUY:
        current_slippage = (
            current_price / stored.intent.reference_price - 1.0
        ) * 100.0
        if current_slippage > policy.maximum_buy_slippage_pct:
            raise RuntimeError("market moved beyond approved buy-slippage limit")

    read_broker = KiwoomLiveBroker(read, account_alias=account_alias)
    program_positions = store.program_positions()
    # Exact whole-account reconciliation: every holding must equal the locked
    # baseline plus program quantity before any new order is allowed.
    mismatches = holding_mismatches(
        read_broker.holdings(exchange=args.exchange),
        guard.protected_holdings,
        program_positions,
    )
    risk_state = read_broker.account_risk_state(
        code=stored.intent.code,
        trading_date=now.strftime("%Y%m%d"),
        kill_switch_active=store.kill_switch_active(account_alias=account_alias),
        already_submitted_intent_ids=store.submitted_intent_ids(),
        exchange=args.exchange,
        observed_account_fingerprint=observed_fingerprint,
        protected_baseline_quantity=guard.protected_quantity(stored.intent.code),
        program_owned_quantity=program_positions.get(stored.intent.code, 0),
        holdings_reconciled=not mismatches,
        program_positions=program_positions,
    )
    risk_state = apply_order_book(
        risk_state,
        stored.intent,
        active=store.active_orders(),
        submitted=store.submitted_orders(),
        program_positions=program_positions,
    )
    authorization = authorize_live_order(
        stored.intent,
        approval=stored.approval,
        state=risk_state,
        policy=policy,
        checked_at=now,
    )
    if not authorization.authorized:
        print(json.dumps({
            "status": "REJECTED",
            "intent_id": stored.intent.intent_id,
            "reason_codes": authorization.reason_codes,
        }, ensure_ascii=False))
        return 3

    # Use the raw official client here: order requests are one-shot and must not
    # pass through the read retry wrapper.
    broker = KiwoomLiveBroker(raw, account_alias=account_alias)
    result = LiveOrderExecutor(broker, store).execute(
        stored.intent,
        authorization,
        submitted_at=now,
        exchange=args.exchange,
    )
    print(json.dumps({
        "status": result.state.value,
        "intent_id": result.intent_id,
        "broker_order_no": result.broker_order_no,
        "detail": result.detail,
    }, ensure_ascii=False))
    return 0 if result.state == LiveOrderState.ACKNOWLEDGED else 4


def set_kill_switch(args) -> int:
    now = datetime.now(KST)
    account_alias = _approved_account_alias(args.account_alias)
    active = args.state == "ON"
    if not active and args.confirm != "ENABLE_REAL_TRADING":
        raise RuntimeError("turning the kill switch OFF requires --confirm ENABLE_REAL_TRADING")
    _store(args.table).set_kill_switch(
        account_alias=account_alias,
        active=active,
        updated_at=now,
    )
    print(json.dumps({
        "status": "KILL_SWITCH_ON" if active else "KILL_SWITCH_OFF",
        "account_alias": account_alias,
        "updated_at": now.isoformat(),
    }, ensure_ascii=False))
    return 0


def initialize_account_baseline(args) -> int:
    """Capture existing holdings once while the kill switch remains active."""
    if args.confirm != "PROTECT_EXISTING_HOLDINGS":
        raise RuntimeError(
            "baseline capture requires --confirm PROTECT_EXISTING_HOLDINGS"
        )
    now = datetime.now(KST)
    account_alias = _approved_account_alias(args.account_alias)
    store = _store(args.table)
    if not store.kill_switch_active(account_alias=account_alias):
        raise RuntimeError("turn the live kill switch ON before baseline capture")
    _raw, read = _real_clients()
    broker = KiwoomLiveBroker(read, account_alias=account_alias)
    guard = AccountGuard(
        account_alias=account_alias,
        account_fingerprint=_verified_account_fingerprint(read, account_alias),
        protected_holdings=broker.holdings(exchange=args.exchange),
        captured_at=now,
    )
    if not store.initialize_account_guard(guard):
        raise RuntimeError("account baseline is already locked; it was not overwritten")
    print(json.dumps({
        "status": "ACCOUNT_BASELINE_LOCKED",
        "account_alias": account_alias,
        "protected_symbol_count": len(guard.protected_holdings),
        "captured_at": now.isoformat(),
        "warning": "account number and quantities are intentionally not printed",
    }, ensure_ascii=False))
    return 0


def reconcile(args) -> int:
    """Poll one known broker order and apply only its new cumulative fill delta."""
    now = datetime.now(KST)
    store = _store(args.table)
    stored = store.load(args.intent_id)
    if stored is None or stored.broker_order is None:
        raise RuntimeError("acknowledged broker order was not found")
    account_alias = _approved_account_alias(stored.intent.account_alias)
    _raw, read = _real_clients()
    broker = KiwoomLiveBroker(read, account_alias=account_alias)
    status = broker.order_status(stored.broker_order, checked_at=now)
    if status.status_text == "NOT_FOUND_REQUIRES_MANUAL_RECONCILIATION":
        store.set_kill_switch(account_alias=account_alias, active=True, updated_at=now)
        raise RuntimeError("broker order was not found; kill switch turned ON")
    result = store.reconcile_fill(stored.broker_order, status)
    print(json.dumps({
        "status": result.state.value,
        "intent_id": result.intent_id,
        "broker_order_no": result.broker_order_no,
        "cumulative_filled_quantity": result.cumulative_filled_quantity,
        "new_fill_quantity": result.fill_delta,
        "program_quantity": result.program_quantity,
        "checked_at": result.checked_at.isoformat(),
    }, ensure_ascii=False))
    return 0


def supervise(args) -> int:
    """Run one explicitly confirmed safety cycle; this is not an always-on loop."""
    if args.confirm != "SUPERVISE_REAL_ORDERS":
        raise RuntimeError(
            "supervision may cancel stale orders; use --confirm SUPERVISE_REAL_ORDERS"
        )
    if os.getenv("LIVE_ORDER_ENABLED", "") != "1":
        raise RuntimeError("LIVE_ORDER_ENABLED must be exactly 1")
    now = datetime.now(KST)
    account_alias = _approved_account_alias(args.account_alias)
    store = _store(args.table)
    raw, read = _real_clients()
    # The raw client is for the cancellation only: a state-changing request must
    # never inherit automatic retry behavior from the read client.
    broker = KiwoomLiveBroker(raw, account_alias=account_alias, read_client=read)
    try:
        observed_fingerprint = _verified_account_fingerprint(read, account_alias)
    except Exception:
        # The supervisor turns the kill switch ON for an unverifiable account.
        observed_fingerprint = ""
    result = LiveOrderSupervisor(
        broker,
        store,
        account_alias=account_alias,
        max_unfilled_seconds=args.max_unfilled_seconds,
        exchange=args.exchange,
    ).run_once(
        checked_at=now,
        observed_account_fingerprint=observed_fingerprint,
    )
    print(json.dumps({
        "status": "KILL_SWITCH_ON" if result.kill_switch_activated else "SUPERVISION_OK",
        "checked_at": result.checked_at.isoformat(),
        "inspected_orders": result.inspected_orders,
        "actions": result.actions,
        "holding_mismatches": result.holding_mismatches,
    }, ensure_ascii=False))
    return 5 if result.kill_switch_activated else 0


def plan_build(args) -> int:
    """Print one broker test plan and its SHA-256; no AWS or broker calls."""
    plan = BrokerTestPlan(
        account_alias=args.account_alias.strip(),
        trade_date=args.trade_date,
        window_start=args.window_start,
        cancel_code=args.cancel_code,
        cancel_name=args.cancel_name,
        trade_code=args.trade_code,
        trade_name=args.trade_name,
        max_limit_price=args.max_limit_price,
        cancel_after_seconds=args.cancel_after_seconds,
    )
    validate_plan(plan)
    start, end = plan.window()
    print(json.dumps({
        "plan_run_at": start.strftime("%Y-%m-%dT%H:%M:00"),
        "plan_kill_switch_at": (end + timedelta(minutes=KILL_SWITCH_BACKSTOP_MINUTES)).strftime("%Y-%m-%dT%H:%M:00"),
        "plan_json": plan.canonical(),
        "plan_id": plan.plan_id,
        "plan_sha256": plan.sha256,
        "window_kst": [start.isoformat(), end.isoformat()],
        "orders": ["R1 BUY 1 below market then cancel", "R2 BUY 1 marketable", "R3 SELL 1 marketable"],
        "next": "approve with live-plan-approve --confirm <plan_sha256>",
    }, ensure_ascii=False, indent=2))
    return 0


def plan_approve(args) -> int:
    """Store the user's approval of one exact plan, before its window opens."""
    now = datetime.now(KST)
    plan = BrokerTestPlan.from_json(args.plan_json)
    validate_plan(plan)
    _approved_account_alias(plan.account_alias)
    if args.confirm != plan.sha256:
        raise RuntimeError("confirmation does not match the exact plan SHA-256")
    if now >= plan.window()[0]:
        raise RuntimeError("approve the plan before its window starts")
    store = _store(args.table)
    if not LivePlanStore(store.ddb, store.table_name).approve(plan, approved_at=now):
        raise RuntimeError("this exact plan was already approved; it was not overwritten")
    print(json.dumps({"status": "PLAN_APPROVED", "plan_id": plan.plan_id,
                      "window_start_kst": plan.window()[0].isoformat()}, ensure_ascii=False))
    return 0


def _ignore_sigterm() -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)


def _exit_on_sigterm(_signum, _frame) -> None:
    # Stopping the task must still run the cleanup, once.
    _ignore_sigterm()
    raise SystemExit(143)


def plan_run(args) -> int:
    """Run one approved plan once inside its window (scheduled AWS task).

    The kill switch was turned OFF for this run alone, so every exit turns it ON,
    including a refusal before the plan starts and a stopped task.
    """
    if args.confirm != "RUN_APPROVED_BROKER_TEST_PLAN":
        raise RuntimeError("use --confirm RUN_APPROVED_BROKER_TEST_PLAN")
    store = _store(args.table)
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    account_alias = os.getenv("LIVE_APPROVED_ACCOUNT_ALIAS", "").strip()
    owner_is_elsewhere = False
    try:
        code = _plan_run(args, store)
    except PlanAlreadyClaimed:
        # A refused duplicate must not stop the run that owns the plan.
        owner_is_elsewhere = True
        raise
    finally:
        _ignore_sigterm()
        turned_on = owner_is_elsewhere or ensure_kill_switch_on(
            lambda: store.set_kill_switch(
                account_alias=account_alias, active=True, updated_at=datetime.now(KST)),
            time.sleep,
        )
        if not turned_on:
            print(json.dumps({"status": "KILL_SWITCH_NOT_CONFIRMED_ON"}))
    return code if turned_on else 6


def _plan_run(args, store: DynamoLiveOrderStore) -> int:
    if os.getenv("LIVE_ORDER_ENABLED", "") != "1":
        raise RuntimeError("LIVE_ORDER_ENABLED must be exactly 1")
    plans = LivePlanStore(store.ddb, store.table_name)
    loaded = plans.load(args.plan_id)
    if loaded is None:
        raise RuntimeError("approved plan was not found")
    plan, stored = loaded
    if plan.plan_id != args.plan_id:
        raise RuntimeError("plan identity differs")
    account_alias = _approved_account_alias(plan.account_alias)
    raw, read = _real_clients()
    # Plan orders use their own strategy label; every other gate is unchanged.
    base = _policy()
    policy = replace(base, allowed_strategies=(*base.allowed_strategies, PLAN_STRATEGY))
    intents: dict[str, str] = {}
    exchange = SimpleNamespace(exchange="KRX")

    def submit(step, limit, reference_price, observed_at, now):
        intent = build_order_intent(
            event_id=f"{plan.plan_id}-{step.step}", strategy=PLAN_STRATEGY, side=step.side,
            code=step.code, name=step.name, quantity=1, limit_price=limit,
            reference_price=reference_price, reference_at=observed_at, created_at=now,
            account_alias=account_alias, ttl_seconds=policy.approval_ttl_seconds,
        )
        intents[step.step] = intent.intent_id
        if not store.create_pending(intent, created_at=now):
            raise PlanError(f"{step.step}: order intent already exists")
        # The stored, hash-confirmed plan approval stands in for the per-order approval.
        approval = UserApproval(intent_id=intent.intent_id, challenge=approval_challenge(intent),
                                approved_at=now, approved_by="USER")
        if not store.approve(intent, approval, updated_at=now):
            raise PlanError(f"{step.step}: approval state changed")
        if not store.acquire_execution_lock(intent.intent_id, acquired_at=now):
            raise PlanError(f"{step.step}: another live execution is in progress")
        try:
            _execute_locked(exchange, store, store.load(intent.intent_id), account_alias, now, policy)
        finally:
            store.release_execution_lock(intent.intent_id)
        return store.load(intent.intent_id).state.value

    def supervise(max_unfilled_seconds):
        now = datetime.now(KST)
        try:
            fingerprint = _verified_account_fingerprint(read, account_alias)
        except Exception:
            fingerprint = ""
        result = LiveOrderSupervisor(
            KiwoomLiveBroker(raw, account_alias=account_alias, read_client=read), store,
            account_alias=account_alias, max_unfilled_seconds=max_unfilled_seconds, exchange="KRX",
        ).run_once(checked_at=now, observed_account_fingerprint=fingerprint)
        return result.kill_switch_activated, result.actions

    runtime = PlanRuntime(
        clock=lambda: datetime.now(KST),
        sleep=time.sleep,
        quote=lambda code: _current_quote(read, code),
        submit=submit,
        supervise=supervise,
        order_state=lambda step: store.load(intents[step.step]).state.value,
        program_quantity=store.program_quantity,
        kill_switch_active=lambda: store.kill_switch_active(account_alias=account_alias),
        set_kill_switch_on=lambda: store.set_kill_switch(
            account_alias=account_alias, active=True, updated_at=datetime.now(KST)),
        open_orders=lambda: [{
            "intent_id": item.intent.intent_id, "code": item.intent.code, "state": item.state.value,
            "broker_order_no": item.broker_order.broker_order_no if item.broker_order else "",
            "uncertainty_reason": item.uncertainty_reason or "",
        } for item in store.active_orders()],
        enter_cleanup=_ignore_sigterm,
        report=lambda evidence: print(json.dumps(evidence, ensure_ascii=False)),
    )
    evidence = run_plan(plan, stored, plans, runtime)
    clean = evidence["status"] == "COMPLETED" and evidence["kill_switch_on"]
    return 0 if clean and "finish_failed" not in evidence else 6


def _store(table_name: str | None) -> DynamoLiveOrderStore:
    import boto3

    resolved = table_name or os.getenv("LIVE_ORDER_TABLE", "")
    if not resolved:
        raise RuntimeError("LIVE_ORDER_TABLE or --table is required")
    return DynamoLiveOrderStore(boto3.client("dynamodb"), resolved)


def _real_clients():
    if os.getenv("KIWOOM_MODE", "") != "real":
        raise RuntimeError("KIWOOM_MODE=real is required for the live-order workflow")
    from kiwoom import get_client

    raw = get_client(mode="real", timeout_seconds=20)
    read = ReliableKiwoomClient(
        raw,
        KiwoomRetryPolicy(
            min_interval_seconds=float(os.getenv("KIWOOM_MIN_INTERVAL_SECONDS", "0.25")),
            max_attempts=int(os.getenv("KIWOOM_READ_MAX_ATTEMPTS", "4")),
        ),
    )
    return raw, read


def _approved_account_alias(value: str) -> str:
    value = value.strip()
    approved = os.getenv("LIVE_APPROVED_ACCOUNT_ALIAS", "").strip()
    if not value or not approved or value != approved:
        raise RuntimeError("account alias is missing or not explicitly approved")
    return value


def _policy() -> LiveOrderPolicy:
    return LiveOrderPolicy(
        live_order_enabled=os.getenv("LIVE_ORDER_ENABLED", "") == "1",
        maximum_order_amount=int(os.getenv("LIVE_MAX_ORDER_AMOUNT", "300000")),
        maximum_total_exposure=int(os.getenv("LIVE_MAX_TOTAL_EXPOSURE", "600000")),
        maximum_daily_loss=int(os.getenv("LIVE_MAX_DAILY_LOSS", "10000")),
        maximum_open_positions=int(os.getenv("LIVE_MAX_OPEN_POSITIONS", "2")),
        maximum_quote_age_seconds=int(os.getenv("LIVE_MAX_QUOTE_AGE_SECONDS", "60")),
        maximum_buy_slippage_pct=float(os.getenv("LIVE_MAX_BUY_SLIPPAGE_PCT", "0.5")),
        approval_ttl_seconds=int(os.getenv("LIVE_APPROVAL_TTL_SECONDS", "300")),
        maximum_daily_buy_orders_per_code=int(
            os.getenv("LIVE_MAX_DAILY_BUY_ORDERS_PER_CODE", "1")
        ),
        expected_account_fingerprint=(
            os.getenv("LIVE_APPROVED_ACCOUNT_FINGERPRINT", "").strip() or None
        ),
    )


def _account_fingerprint() -> str:
    account_number = os.getenv("KIWOOM_ACCOUNT_NUMBER", "").strip()
    salt = os.getenv("LIVE_ACCOUNT_FINGERPRINT_SALT", "").strip()
    if not account_number or len(salt) < 16:
        raise RuntimeError(
            "KIWOOM_ACCOUNT_NUMBER and a 16+ character LIVE_ACCOUNT_FINGERPRINT_SALT are required"
        )
    return sha256(f"{salt}|{account_number}".encode()).hexdigest()


def _verified_account_fingerprint(client: Any, account_alias: str) -> str:
    """Fingerprint the configured account only if the broker token uses exactly it."""
    configured = "".join(c for c in os.getenv("KIWOOM_ACCOUNT_NUMBER", "") if c.isdigit())
    numbers = KiwoomLiveBroker(client, account_alias=account_alias).account_numbers()
    # More than one account makes the order destination ambiguous.
    if not configured or len(numbers) != 1 or not _same_account(configured, numbers[0]):
        raise RuntimeError(
            "broker account does not match the approved account "
            + _account_mismatch_shape(configured, numbers)
        )
    return _account_fingerprint()


def _same_account(configured: str, broker: str) -> bool:
    """Kiwoom ka00001 returns the 8-digit account plus 2 internal classification digits."""
    if broker == configured:
        return True
    return len(configured) == 8 and len(broker) == 10 and broker[:8] == configured


def _account_mismatch_shape(configured: str, numbers: tuple[str, ...]) -> str:
    """Describe the mismatch by counts and lengths only; never any digit."""
    if configured in numbers:
        relation = "CONFIGURED_IN_LIST"
    elif any(n.startswith(configured) or n.endswith(configured) for n in numbers if configured):
        relation = "CONFIGURED_INSIDE_BROKER"
    elif any(configured.startswith(n) or configured.endswith(n) for n in numbers if n):
        relation = "BROKER_INSIDE_CONFIGURED"
    else:
        relation = "DIFFERENT"
    lengths = ",".join(str(len(n)) for n in numbers)
    return (
        f"(broker_accounts={len(numbers)} broker_digits=[{lengths}] "
        f"configured_digits={len(configured)} relation={relation})"
    )


def _current_quote(client: Any, code: str) -> tuple[datetime, int]:
    response = client.fetch_page(
        api_id="ka10007",
        path="/api/dostk/mrkcond",
        body={"stk_cd": code},
    )
    body = response.body
    if body.get("return_code") not in (None, 0, "0"):
        raise RuntimeError("Kiwoom quote request failed")
    price = abs(int(float(str(body.get("cur_prc", "0")).replace(",", ""))))
    if price <= 0:
        raise RuntimeError("verified current quote is unavailable")
    date_text = str(body.get("date", "")).strip()
    time_text = str(body.get("tm", "")).strip().zfill(6)
    # Without the broker's quote time the freshness check cannot be proven.
    if not (len(date_text) == 8 and len(time_text) == 6 and date_text.isdigit() and time_text.isdigit()):
        raise RuntimeError("quote time is missing; freshness cannot be verified")
    return datetime.strptime(date_text + time_text, "%Y%m%d%H%M%S").replace(tzinfo=KST), price


def closing_build(args) -> int:
    """Build and print a period-approved live closing-bet specification (no AWS calls)."""
    from .config import StrategyConfig
    from .live_closing import (
        MAX_CONSECUTIVE_LOSSES,
        MAX_LIVE_CAPITAL,
        MAX_LIVE_CUMULATIVE_LOSS,
        MAX_LIVE_DAILY_LOSS,
        LiveClosingApproval,
        validate_approval,
    )

    dates = tuple(d.strip() for d in args.dates.split(",") if d.strip())
    approval = LiveClosingApproval(
        account_alias=args.account_alias.strip(),
        start_date=dates[0] if dates else "",
        end_date=dates[-1] if dates else "",
        approved_dates=dates,
        rule_version=args.rule_version or StrategyConfig().rule_version,
        max_order_amount=args.max_order_amount or MAX_LIVE_CAPITAL,
        max_total_exposure=args.max_total_exposure or MAX_LIVE_CAPITAL,
        max_daily_loss=args.max_daily_loss or MAX_LIVE_DAILY_LOSS,
        max_cumulative_loss=args.max_cumulative_loss or MAX_LIVE_CUMULATIVE_LOSS,
        max_consecutive_losses=args.max_consecutive_losses or MAX_CONSECUTIVE_LOSSES,
    )
    validate_approval(approval)
    print(json.dumps({
        "approval_id": approval.approval_id,
        "approval_sha256": approval.sha256,
        "approval_json": approval.canonical(),
        "period_start_utc": (
            datetime.fromisoformat(f"{approval.start_date}T00:00:00+09:00")
            .astimezone(timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%S.000Z")
        ),
        "period_end_utc": (
            datetime.fromisoformat(f"{approval.end_date}T23:59:59+09:00")
            .astimezone(timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%S.000Z")
        ),
        "kill_switch_backstop_kst": f"{approval.end_date}T16:00:00",
        "next": f"approve with live-closing-approve --confirm {approval.sha256}",
    }, ensure_ascii=False, indent=2))
    return 0


def closing_approve(args) -> int:
    """Persist one hash-verified live closing-bet period approval (no orders)."""
    from .live_closing import LiveClosingApproval, LiveClosingStore, validate_approval

    now = datetime.now(KST)
    approval = LiveClosingApproval.from_json(args.approval_json)
    validate_approval(approval)
    _approved_account_alias(approval.account_alias)
    if args.confirm != approval.sha256:
        raise RuntimeError("confirmation does not match the exact approval SHA-256")
    store = _store(args.table)
    if not LiveClosingStore(store.ddb, store.table_name).approve_period(approval, approved_at=now):
        raise RuntimeError("this exact period approval already exists; it was not overwritten")
    print(json.dumps({
        "status": "CLOSING_PERIOD_APPROVED",
        "approval_id": approval.approval_id,
        "start_date": approval.start_date,
        "end_date": approval.end_date,
    }, ensure_ascii=False))
    return 0


def closing_run(args) -> int:
    """Run one bounded live closing-bet phase inside the approved period."""
    import boto3
    from .calendar import TradingCalendar
    from .live_closing import (
        CLOSING_LIVE_STRATEGY,
        LiveClosingRuntime,
        LiveClosingStore,
        run_closing_entry,
        run_closing_exit,
        run_closing_reconcile,
    )
    from .notifications import build_notifier

    store = _store(args.table)
    closing_store = LiveClosingStore(store.ddb, store.table_name)
    loaded = closing_store.load_approval(args.approval_id)
    if loaded is None:
        raise RuntimeError("approved live closing period was not found")
    approval = loaded["approval"]
    account_alias = _approved_account_alias(approval.account_alias)
    raw, read = _real_clients()
    s3 = boto3.client("s3")
    paper_bucket = os.getenv("PAPER_BUCKET", "").strip()
    calendar_key = os.getenv("TRADING_CALENDAR_KEY", "config/calendar/current.json")
    base_policy = _policy()
    policy = replace(
        base_policy,
        allowed_strategies=tuple(dict.fromkeys((*base_policy.allowed_strategies, CLOSING_LIVE_STRATEGY))),
        maximum_order_amount=min(base_policy.maximum_order_amount, approval.max_order_amount),
        maximum_total_exposure=min(base_policy.maximum_total_exposure, approval.max_total_exposure),
        maximum_daily_loss=min(base_policy.maximum_daily_loss, approval.max_daily_loss),
        maximum_buy_slippage_pct=max(base_policy.maximum_buy_slippage_pct, 1.0),
    )
    notifier = build_notifier(
        os.getenv("NOTIFICATION_CHANNEL", "disabled"),
        boto3.client("secretsmanager"),
        os.getenv("NOTIFICATION_SECRET_ARN"),
    )

    def load_paper_decision(trade_date: str):
        if not paper_bucket:
            return None
        key = f"runs/{trade_date.replace('-', '/')}/KRX_1520/decision.json"
        try:
            body = s3.get_object(Bucket=paper_bucket, Key=key)["Body"].read().decode("utf-8")
            return json.loads(body)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code in {"NoSuchKey", "404", "NotFound"}:
                return None
            raise

    def load_calendar():
        if not paper_bucket:
            raise RuntimeError("PAPER_BUCKET is required to load trading calendar")
        raw_cal = s3.get_object(Bucket=paper_bucket, Key=calendar_key)["Body"].read().decode("utf-8")
        return TradingCalendar.from_dict(json.loads(raw_cal))

    def submit_order(
        *,
        side: OrderSide,
        code: str,
        name: str,
        quantity: int,
        limit_price: int,
        reference_price: int,
        reference_at: datetime,
        account_alias: str,
        event_id: str,
    ) -> dict[str, Any]:
        now = datetime.now(KST)
        intent = build_order_intent(
            event_id=event_id,
            strategy=CLOSING_LIVE_STRATEGY,
            side=side,
            code=code,
            name=name,
            quantity=quantity,
            limit_price=limit_price,
            reference_price=reference_price,
            reference_at=reference_at,
            created_at=now,
            account_alias=account_alias,
            ttl_seconds=policy.approval_ttl_seconds,
        )
        if not store.create_pending(intent, created_at=now):
            raise RuntimeError("duplicate live closing order intent")
        order_approval = UserApproval(
            intent_id=intent.intent_id,
            challenge=approval_challenge(intent),
            approved_at=now,
            approved_by="USER",
        )
        if not store.approve(intent, order_approval, updated_at=now):
            raise RuntimeError("order approval state changed concurrently")
        if not store.acquire_execution_lock(intent.intent_id, acquired_at=now):
            raise RuntimeError("another live execution is in progress")
        try:
            exit_code = _execute_locked(
                SimpleNamespace(exchange="KRX"),
                store,
                store.load(intent.intent_id),
                account_alias,
                now,
                policy,
            )
        finally:
            store.release_execution_lock(intent.intent_id)
        executed = store.load(intent.intent_id)
        if exit_code != 0 or executed is None or executed.broker_order is None:
            return {"status": "REJECTED" if exit_code == 3 else "FAILED", "intent_id": intent.intent_id}
        return {
            "status": "BROKER_ACCEPTED",
            "intent_id": intent.intent_id,
            "broker_order_no": executed.broker_order.broker_order_no,
        }

    def reconcile_order(intent_id: str) -> dict[str, Any]:
        now = datetime.now(KST)
        stored = store.load(intent_id)
        if stored is None or stored.broker_order is None:
            raise RuntimeError("acknowledged order missing during reconcile")
        broker = KiwoomLiveBroker(read, account_alias=account_alias)
        status = broker.order_status(stored.broker_order, checked_at=now)
        if status.status_text == "NOT_FOUND_REQUIRES_MANUAL_RECONCILIATION":
            store.set_kill_switch(account_alias=account_alias, active=True, updated_at=now)
            raise RuntimeError("broker order not found during reconciliation")
        rec = store.reconcile_fill(stored.broker_order, status)
        return {
            "state": rec.state.value,
            "filled_quantity": status.filled_quantity,
            "remaining_quantity": status.remaining_quantity,
            "average_fill_price": status.average_fill_price,
        }

    def cancel_order(intent_id: str) -> dict[str, Any]:
        now = datetime.now(KST)
        stored = store.load(intent_id)
        if stored is None or stored.broker_order is None:
            return {"status": "NO_ORDER"}
        broker = KiwoomLiveBroker(raw, account_alias=account_alias, read_client=read)
        status = broker.order_status(stored.broker_order, checked_at=now)
        store.reconcile_fill(stored.broker_order, status)
        if status.remaining_quantity <= 0:
            return {"status": "ALREADY_FILLED"}
        cancellation = broker.cancel_order(
            stored.broker_order,
            quantity=status.remaining_quantity,
            requested_at=now,
        )
        store.mark_cancel_acknowledged(cancellation)
        return {"status": "CANCEL_ACKNOWLEDGED", "cancelled_quantity": cancellation.cancelled_quantity}

    def program_and_broker_holdings(alias: str) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
        guard = store.load_account_guard()
        if guard is None or guard.account_alias != alias:
            raise RuntimeError("protected account baseline missing or mismatched")
        broker_holdings = KiwoomLiveBroker(read, account_alias=alias).holdings(exchange="KRX")
        return broker_holdings, guard.protected_holdings, store.program_positions()

    runtime = LiveClosingRuntime(
        live_order_enabled=lambda: os.getenv("LIVE_ORDER_ENABLED", "") == "1",
        kill_switch_active=lambda alias: store.kill_switch_active(account_alias=alias),
        set_kill_switch_on=lambda alias, _reason: store.set_kill_switch(
            account_alias=alias, active=True, updated_at=datetime.now(KST)
        ),
        load_paper_decision=load_paper_decision,
        load_calendar=load_calendar,
        current_quote=lambda code: _current_quote(read, code),
        submit_order=submit_order,
        reconcile_order=reconcile_order,
        cancel_order=cancel_order,
        program_and_broker_holdings=program_and_broker_holdings,
        now=lambda: datetime.now(KST),
        sleep=time.sleep,
        notify=notifier.notify if notifier is not None else None,
    )

    if args.phase == "ENTRY_1522":
        output = run_closing_entry(closing_store, args.approval_id, runtime)
    elif args.phase == "RECONCILE_1531":
        output = run_closing_reconcile(closing_store, args.approval_id, runtime)
    elif args.phase == "EXIT_0910":
        output = run_closing_exit(closing_store, args.approval_id, runtime)
    else:
        raise RuntimeError(f"unsupported closing phase: {args.phase}")
    print(json.dumps(output, ensure_ascii=False))
    return 0 if output.get("status") not in {"FAILED", "HALTED"} else 7
