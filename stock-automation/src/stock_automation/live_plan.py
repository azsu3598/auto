"""Pre-approved broker test plan: approve in the evening, run once in a set window.

The user approves one exact plan (accounts, two low-priced codes, one share per
order, a price cap, one trading date and a 20-minute window) by its SHA-256.
At run time each step builds an ordinary order intent and goes through the same
`authorize_live_order` gates as a manual order (account fingerprint, protected
baseline, exact reconciliation, limits, kill switch, duplicates, execution lock).
Only the moment of approval moves: the stored plan approval replaces the
five-minute per-order approval, and only for orders the plan itself defines.

Steps (fixed, no other orders are possible):
  R1  BUY 1 share of `cancel_code` about 5% below the market (stays unfilled),
      then the supervisor cancels it after `cancel_after_seconds`.
  R2  BUY 1 share of `trade_code` at a marketable limit (within +0.5%).
  R3  SELL that 1 program share at a marketable limit.
Any unexpected state stops the plan. After a failed run a final supervisor sweep
cancels what is still open and the evidence lists what remains. The kill switch is
turned ON in every outcome the process survives, and a separate one-time schedule
covers a task that never started or was killed outright, so regular trading needs
a separate explicit OFF.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from typing import Any, Callable

from .live_execution import _conditional_failure
from .order_safety import OrderSide

KST = timezone(timedelta(hours=9))
PLAN_STRATEGY = "BROKER_TEST"
EARLIEST_START = time(9, 10)
LATEST_END = time(15, 10)
WINDOW_MINUTES = 20
KILL_SWITCH_BACKSTOP_MINUTES = 5
MAX_PLAN_PRICE = 20_000
BELOW_MARKET = 0.95
BUY_MARKETABLE = 1.003
SELL_MARKETABLE = 0.995
SWEEP_PASSES = 2
SWEEP_PAUSE_SECONDS = 5
# ECS kills the task 120 seconds after asking it to stop.
SWEEP_BUDGET_SECONDS = 60
DETAIL_LIMIT = 8_000


class PlanError(RuntimeError):
    """The plan cannot be approved or run as stored."""


class PlanAlreadyClaimed(PlanError):
    """Another run owns this plan; the kill switch belongs to that run."""


@dataclass(frozen=True, slots=True)
class BrokerTestPlan:
    account_alias: str
    trade_date: str
    window_start: str
    cancel_code: str
    cancel_name: str
    trade_code: str
    trade_name: str
    max_limit_price: int
    cancel_after_seconds: int = 60

    def canonical(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @property
    def sha256(self) -> str:
        return sha256(self.canonical().encode()).hexdigest()

    @property
    def plan_id(self) -> str:
        return "PLAN-" + self.sha256[:16]

    def window(self) -> tuple[datetime, datetime]:
        start = datetime.combine(date.fromisoformat(self.trade_date),
                                 time.fromisoformat(self.window_start), KST)
        return start, start + timedelta(minutes=WINDOW_MINUTES)

    @classmethod
    def from_json(cls, text: str) -> "BrokerTestPlan":
        data = json.loads(text)
        if not isinstance(data, dict) or set(data) != set(cls.__dataclass_fields__):
            raise PlanError("plan fields differ from the approved format")
        return cls(**data)


def validate_plan(plan: BrokerTestPlan) -> None:
    if not plan.account_alias.strip():
        raise PlanError("account alias is required")
    for code in (plan.cancel_code, plan.trade_code):
        if not re.fullmatch(r"[0-9]{6}", code):
            raise PlanError("stock codes must be six digits")
    if plan.cancel_code == plan.trade_code:
        # One buy per code per day stays enforced; the two buys need two codes.
        raise PlanError("cancel and trade steps must use different codes")
    if not (plan.cancel_name.strip() and plan.trade_name.strip()):
        raise PlanError("stock names are required")
    if type(plan.max_limit_price) is not int or not 0 < plan.max_limit_price <= MAX_PLAN_PRICE:
        raise PlanError(f"max_limit_price must be 1..{MAX_PLAN_PRICE}")
    if type(plan.cancel_after_seconds) is not int or not 30 <= plan.cancel_after_seconds <= 180:
        raise PlanError("cancel_after_seconds must be 30..180")
    try:
        start, end = plan.window()
    except ValueError as exc:
        raise PlanError("trade_date and window_start must be ISO date and HH:MM") from exc
    if start.weekday() >= 5:
        raise PlanError("trade_date must be a weekday")
    if start.timetz().replace(tzinfo=None) < EARLIEST_START or end.timetz().replace(tzinfo=None) > LATEST_END:
        raise PlanError("the window must lie between 09:10 and 15:10 KST")


def tick_size(price: int) -> int:
    """KRX stock tick size by price (2023 table)."""
    for bound, tick in ((2_000, 1), (5_000, 5), (20_000, 10), (50_000, 50),
                        (200_000, 100), (500_000, 500)):
        if price < bound:
            return tick
    return 1_000


def tick_floor(value: float) -> int:
    price = math.floor(value)
    tick = tick_size(price)
    return price - price % tick


def tick_ceil(value: float) -> int:
    price = math.ceil(value)
    tick = tick_size(price)
    rounded = price if price % tick == 0 else price + tick - price % tick
    # Crossing a tick boundary changes the tick; re-check once.
    tick = tick_size(rounded)
    return rounded if rounded % tick == 0 else rounded + tick - rounded % tick


def step_limit(step: str, current_price: int) -> int:
    if step == "R1":
        return tick_floor(current_price * BELOW_MARKET)
    if step == "R2":
        # Near a tick-size boundary the rounded-up price can pass +0.5%; cap it
        # there, but never below the current price (always a valid tick).
        capped = min(tick_ceil(current_price * BUY_MARKETABLE), tick_floor(current_price * 1.005))
        return max(capped, current_price)
    if step == "R3":
        return tick_floor(current_price * SELL_MARKETABLE)
    raise PlanError("unknown step")


@dataclass(frozen=True, slots=True)
class StepOrder:
    step: str
    side: OrderSide
    code: str
    name: str


def plan_steps(plan: BrokerTestPlan) -> tuple[StepOrder, ...]:
    return (
        StepOrder("R1", OrderSide.BUY, plan.cancel_code, plan.cancel_name),
        StepOrder("R2", OrderSide.BUY, plan.trade_code, plan.trade_name),
        StepOrder("R3", OrderSide.SELL, plan.trade_code, plan.trade_name),
    )


class LivePlanStore:
    """Write-once plan approval and one-shot run claim in the live order table."""

    def __init__(self, ddb: Any, table_name: str) -> None:
        self.ddb = ddb
        self.table_name = table_name

    def approve(self, plan: BrokerTestPlan, *, approved_at: datetime) -> bool:
        try:
            self.ddb.put_item(
                TableName=self.table_name,
                Item={
                    "pk": {"S": "LIVE_PLAN#" + plan.plan_id},
                    "status": {"S": "APPROVED"},
                    "plan_json": {"S": plan.canonical()},
                    "plan_sha256": {"S": plan.sha256},
                    "approved_at": {"S": approved_at.isoformat()},
                    "approved_by": {"S": "USER"},
                },
                ConditionExpression="attribute_not_exists(pk)",
            )
            return True
        except Exception as exc:
            if _conditional_failure(exc):
                return False
            raise

    def load(self, plan_id: str) -> tuple[BrokerTestPlan, dict[str, str]] | None:
        item = self.ddb.get_item(
            TableName=self.table_name, Key={"pk": {"S": "LIVE_PLAN#" + plan_id}}, ConsistentRead=True
        ).get("Item")
        if not item:
            return None
        plan = BrokerTestPlan.from_json(item["plan_json"]["S"])
        return plan, {key: value.get("S", "") for key, value in item.items()}

    def claim_run(self, plan: BrokerTestPlan, *, started_at: datetime) -> bool:
        try:
            self.ddb.update_item(
                TableName=self.table_name,
                Key={"pk": {"S": "LIVE_PLAN#" + plan.plan_id}},
                UpdateExpression="SET #status = :running, started_at = :at",
                ConditionExpression="#status = :approved AND plan_sha256 = :sha",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":running": {"S": "RUNNING"}, ":approved": {"S": "APPROVED"},
                    ":sha": {"S": plan.sha256}, ":at": {"S": started_at.isoformat()},
                },
            )
            return True
        except Exception as exc:
            if _conditional_failure(exc):
                return False
            raise

    def save_progress(self, plan: BrokerTestPlan, *, detail: str) -> None:
        self.ddb.update_item(
            TableName=self.table_name,
            Key={"pk": {"S": "LIVE_PLAN#" + plan.plan_id}},
            UpdateExpression="SET #detail = :detail",
            ConditionExpression="#status = :running",
            ExpressionAttributeNames={"#status": "status", "#detail": "detail"},
            ExpressionAttributeValues={
                ":running": {"S": "RUNNING"}, ":detail": {"S": detail[:DETAIL_LIMIT]},
            },
        )

    def finish(self, plan: BrokerTestPlan, *, status: str, detail: str, finished_at: datetime) -> None:
        self.ddb.update_item(
            TableName=self.table_name,
            Key={"pk": {"S": "LIVE_PLAN#" + plan.plan_id}},
            UpdateExpression="SET #status = :status, #detail = :detail, finished_at = :at",
            ConditionExpression="#status = :running",
            ExpressionAttributeNames={"#status": "status", "#detail": "detail"},
            ExpressionAttributeValues={
                ":status": {"S": status}, ":running": {"S": "RUNNING"},
                ":detail": {"S": detail[:DETAIL_LIMIT]}, ":at": {"S": finished_at.isoformat()},
            },
        )


@dataclass
class PlanRuntime:
    """Side effects the runner needs; the CLI wires real ones, tests inject fakes."""

    clock: Callable[[], datetime]
    sleep: Callable[[float], None]
    quote: Callable[[str], tuple[datetime, int]]
    # Submit one step (step, limit, reference price, quote time, now) through the
    # normal authorization; return the stored order state value.
    submit: Callable[[StepOrder, int, int, datetime, datetime], str]
    # Run one supervisor cycle; return (kill_switch_activated, actions).
    supervise: Callable[[int], tuple[bool, tuple[str, ...]]]
    order_state: Callable[[StepOrder], str]
    program_quantity: Callable[[str], int]
    kill_switch_active: Callable[[], bool]
    set_kill_switch_on: Callable[[], None]
    # Orders the ledger still counts as open, for the failure evidence.
    open_orders: Callable[[], list[dict[str, str]]] = list
    # Called once cleanup starts, so a stop request cannot interrupt it.
    enter_cleanup: Callable[[], None] = lambda: None
    # Evidence for the task log: it survives a failed table write.
    report: Callable[[dict[str, Any]], None] = lambda evidence: None


def run_plan(plan: BrokerTestPlan, stored: dict[str, str], store: LivePlanStore, rt: PlanRuntime) -> dict[str, Any]:
    validate_plan(plan)
    if stored.get("plan_sha256") != plan.sha256 or stored.get("approved_by") != "USER":
        raise PlanError("stored plan approval does not match the plan")
    if stored.get("status") != "APPROVED":
        raise PlanAlreadyClaimed("plan is not in APPROVED state (it runs once)")
    now = rt.clock()
    start, end = plan.window()
    if not start <= now <= end:
        raise PlanError("outside the approved date and window")
    if rt.kill_switch_active():
        raise PlanError("kill switch is ON; turning it OFF is a separate approval")
    if not store.claim_run(plan, started_at=now):
        raise PlanAlreadyClaimed("plan run was already claimed")
    evidence: dict[str, Any] = {"plan_id": plan.plan_id, "steps": []}
    status = "FAILED"
    try:
        for step in plan_steps(plan):
            if rt.clock() > end:
                raise PlanError(f"{step.step}: window ended")
            outcome = _run_step(plan, step, rt)
            evidence["steps"].append(outcome)
            if outcome["result"] != "OK":
                raise PlanError(f"{step.step}: {outcome['result']}")
        status = "COMPLETED"
    except PlanError as exc:
        evidence["stopped"] = str(exc)
    except BaseException as exc:
        # The type only: a broker error message is not stored as evidence.
        evidence["stopped"] = type(exc).__name__
        raise
    finally:
        rt.enter_cleanup()
        # Every outcome ends with the kill switch ON; regular trading needs a new OFF.
        evidence["kill_switch_on"] = ensure_kill_switch_on(rt.set_kill_switch_on, rt.sleep)
        if status != "COMPLETED":
            # Saved first: the sweep can outlast the time ECS allows after a stop.
            _save_interim_evidence(plan, store, rt, evidence)
            _sweep_open_orders(plan, rt, evidence)
        evidence["status"] = status
        rt.report(evidence)
        try:
            store.finish(plan, status=status, detail=json.dumps(evidence, ensure_ascii=False),
                         finished_at=rt.clock())
        except Exception as exc:
            # Keep the original outcome; the task log above has the evidence.
            evidence["finish_failed"] = type(exc).__name__
            rt.report({"plan_id": plan.plan_id, "finish_failed": type(exc).__name__})
    return evidence


def ensure_kill_switch_on(set_on: Callable[[], None], sleep: Callable[[float], None],
                         attempts: int = 3) -> bool:
    for attempt in range(attempts):
        try:
            set_on()
            return True
        except Exception:
            if attempt + 1 < attempts:
                sleep(2)
    return False


def _save_interim_evidence(plan: BrokerTestPlan, store: LivePlanStore, rt: PlanRuntime,
                           evidence: dict[str, Any]) -> None:
    rt.report(evidence)
    try:
        store.save_progress(plan, detail=json.dumps(evidence, ensure_ascii=False))
    except Exception as exc:
        evidence["progress_failed"] = type(exc).__name__


def _sweep_open_orders(plan: BrokerTestPlan, rt: PlanRuntime, evidence: dict[str, Any]) -> None:
    """Cancel what a failed run left open: nobody is watching after the task exits."""
    deadline = rt.clock() + timedelta(seconds=SWEEP_BUDGET_SECONDS)
    sweeps: list[list[str]] = []
    for sweep in range(SWEEP_PASSES):
        if sweep:
            if rt.clock() >= deadline:
                sweeps.append(["SWEEP_BUDGET_SPENT"])
                break
            rt.sleep(SWEEP_PAUSE_SECONDS)
        try:
            sweeps.append(list(rt.supervise(1)[1]))
        except Exception as exc:
            sweeps.append([f"SWEEP_FAILED:{type(exc).__name__}"])
    evidence["sweep"] = sweeps
    try:
        evidence["open_orders"] = rt.open_orders()
    except Exception as exc:
        evidence["open_orders"] = f"READ_FAILED:{type(exc).__name__}"
    try:
        evidence["program_quantity"] = {
            code: rt.program_quantity(code) for code in (plan.cancel_code, plan.trade_code)
        }
    except Exception as exc:
        evidence["program_quantity"] = f"READ_FAILED:{type(exc).__name__}"


def _run_step(plan: BrokerTestPlan, step: StepOrder, rt: PlanRuntime) -> dict[str, Any]:
    observed_at, current = rt.quote(step.code)
    limit = step_limit(step.step, current)
    record: dict[str, Any] = {"step": step.step, "side": step.side.value, "code": step.code,
                              "reference_price": current, "limit_price": limit}
    # The cap limits what is bought; it must not strand the share when selling.
    if limit <= 0 or (step.side == OrderSide.BUY and limit > plan.max_limit_price):
        record["result"] = "LIMIT_ABOVE_APPROVED_CAP"
        return record
    if step.side == OrderSide.SELL and rt.program_quantity(step.code) != 1:
        record["result"] = "PROGRAM_QUANTITY_NOT_ONE"
        return record
    state = rt.submit(step, limit, current, observed_at, rt.clock())
    record["submitted_state"] = state
    if state != "ACKNOWLEDGED":
        record["result"] = "NOT_ACKNOWLEDGED"
        return record
    if step.step == "R1":
        # Leave it unfilled, then let the supervisor cancel the stale remainder.
        rt.sleep(plan.cancel_after_seconds + 5)
        wanted = {"CANCELLED"}
        cycles = 3
    else:
        wanted = {"FILLED"}
        # Long enough for the supervisor to cancel an unfilled remainder itself.
        cycles = plan.cancel_after_seconds // 10 + 3
    for _ in range(cycles):
        killed, actions = rt.supervise(plan.cancel_after_seconds)
        record.setdefault("supervision", []).append(list(actions))
        if killed:
            record["result"] = "KILL_SWITCH_ON"
            return record
        state = rt.order_state(step)
        if state in wanted:
            break
        rt.sleep(10)
    record["final_state"] = state
    record["result"] = "OK" if state in wanted else "UNEXPECTED_STATE"
    return record
