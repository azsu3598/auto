import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from stock_automation.live_broker import BrokerCancellation, BrokerOrder, BrokerOrderStatus
from stock_automation.live_execution import (
    AccountGuard,
    DynamoLiveOrderStore,
    FillReconciliation,
    LiveExecutionResult,
    LiveOrderExecutor,
    LiveOrderSupervisor,
    LiveOrderState,
    StoredLiveOrder,
    apply_order_book,
    holding_mismatches,
)
from stock_automation.order_safety import (
    AccountRiskState,
    AuthorizationStatus,
    OrderAuthorization,
    OrderSide,
    UserApproval,
    approval_challenge,
    build_order_intent,
)

KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 10, 7, 15, 20, tzinfo=KST)


class ConditionalFailure(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeDdb:
    def __init__(self):
        self.items = {}

    def put_item(self, **kwargs):
        key = kwargs["Item"]["pk"]["S"]
        if kwargs.get("ConditionExpression") and key in self.items:
            now = kwargs.get("ExpressionAttributeValues", {}).get(":now")
            expired = now is not None and int(
                self.items[key].get("expires_epoch", {}).get("N", "0")
            ) < int(now["N"])
            if not expired:
                raise ConditionalFailure()
        self.items[key] = dict(kwargs["Item"])

    def delete_item(self, **kwargs):
        key = kwargs["Key"]["pk"]["S"]
        owner = kwargs["ExpressionAttributeValues"][":owner"]
        if self.items.get(key, {}).get("owner") != owner:
            raise ConditionalFailure()
        del self.items[key]

    def get_item(self, **kwargs):
        item = self.items.get(kwargs["Key"]["pk"]["S"])
        return {"Item": dict(item)} if item else {}

    def update_item(self, **kwargs):
        key = kwargs["Key"]["pk"]["S"]
        item = self.items.get(key)
        if item is None:
            raise ConditionalFailure()
        values = kwargs["ExpressionAttributeValues"]
        current = item.get("status", {}).get("S")
        condition = kwargs.get("ConditionExpression", "")
        expected = None
        if ":pending" in condition:
            expected = values[":pending"]["S"]
            if item.get("challenge", {}).get("S") != values[":challenge"]["S"]:
                raise ConditionalFailure()
        elif ":ready" in condition:
            expected = values[":ready"]["S"]
        elif ":cancel_submitting" in condition and ":cancel_submitting" in values:
            expected = values[":cancel_submitting"]["S"]
        elif ":submitting" in condition:
            expected = values[":submitting"]["S"]
        elif ":ack" in condition and ":partial" in condition:
            if current not in {values[":ack"]["S"], values[":partial"]["S"]}:
                raise ConditionalFailure()
            if item.get("broker_order_no") != values[":number"]:
                raise ConditionalFailure()
            if item.get("remaining_quantity") != values[":remaining"]:
                raise ConditionalFailure()
        if expected is not None and current != expected:
            raise ConditionalFailure()
        target_tokens = (
            ":cancel_ack", ":uncertain", ":cancel_submitting", ":ack", ":submitting", ":ready"
        )
        status_value = next(
            (values[name]["S"] for name in target_tokens if name in values), current
        )
        item["status"] = {"S": status_value}
        mappings = {
            ":approval": "approval_json", ":broker": "broker_order_json",
            ":number": "broker_order_no", ":reason": "uncertainty_reason",
            ":updated": "updated_at", ":zero": "last_filled_quantity",
            ":remaining": "remaining_quantity", ":cancellation": "cancellation_json",
            ":cancel_number": "cancellation_order_no",
        }
        for token, field in mappings.items():
            if token in values:
                item[field] = values[token]

    def scan(self, **kwargs):
        return {"Items": [dict(item) for item in self.items.values()]}

    def transact_write_items(self, **kwargs):
        operations = kwargs["TransactItems"]
        # Validate every condition before applying any update.
        for operation in operations:
            update = operation["Update"]
            key = update["Key"]["pk"]["S"]
            item = self.items.get(key)
            values = update["ExpressionAttributeValues"]
            if key.startswith("LIVE_ORDER#"):
                if item is None:
                    raise ConditionalFailure()
                if item.get("broker_order_no", {}).get("S") != values[":number"]["S"]:
                    raise ConditionalFailure()
                if item.get("status", {}).get("S") not in {
                    values[":ack"]["S"], values[":partial"]["S"], values[":cancel_ack"]["S"]
                }:
                    raise ConditionalFailure()
                previous = int(item.get("last_filled_quantity", {}).get("N", "0"))
                if previous != int(values[":previous"]["N"]):
                    raise ConditionalFailure()
            elif ":required" in values:
                if item is None or int(item.get("quantity", {}).get("N", "0")) < int(values[":required"]["N"]):
                    raise ConditionalFailure()
        for operation in operations:
            update = operation["Update"]
            key = update["Key"]["pk"]["S"]
            item = self.items.setdefault(key, {"pk": {"S": key}})
            values = update["ExpressionAttributeValues"]
            if key.startswith("LIVE_ORDER#"):
                item.update({
                    "status": values[":state"],
                    "last_filled_quantity": values[":filled"],
                    "remaining_quantity": values[":remaining"],
                    "broker_status_text": values[":status_text"],
                    "last_reconciled_at": values[":checked"],
                    "updated_at": values[":checked"],
                })
            else:
                quantity = int(item.get("quantity", {}).get("N", "0"))
                item.update({
                    "code": values[":code"],
                    "updated_at": values[":checked"],
                    "quantity": {"N": str(quantity + int(values[":delta"]["N"]))},
                })


class MemoryStore:
    def __init__(self, ready=True):
        self.ready = ready
        self.state = LiveOrderState.READY if ready else LiveOrderState.SUBMITTING
        self.order = None
        self.reason = None
        self.claims = 0

    def claim(self, intent_id, *, claimed_at):
        self.claims += 1
        if not self.ready:
            return False
        self.ready = False
        self.state = LiveOrderState.SUBMITTING
        return True

    def acknowledge(self, order, *, updated_at):
        self.order = order
        self.state = LiveOrderState.ACKNOWLEDGED

    def mark_uncertain(self, intent_id, *, reason, updated_at):
        self.reason = reason
        self.state = LiveOrderState.UNCERTAIN


class FakeBroker:
    def __init__(self, failure=None):
        self.failure = failure
        self.calls = 0

    def submit_limit_order(self, intent, authorization, *, submitted_at, exchange):
        self.calls += 1
        if self.failure:
            raise self.failure
        return BrokerOrder(
            intent.intent_id, "777", intent.side, intent.code, intent.quantity,
            intent.limit_price, exchange, submitted_at,
        )


class SupervisorStore:
    def __init__(self, stored, *, guard=None, positions=None, remaining=4):
        self.stored = tuple(stored)
        self.guard = guard
        self.positions = positions or {}
        self.remaining = remaining
        self.cancel_claims = []
        self.cancellations = []
        self.uncertain = []
        self.kill = False

    def load_account_guard(self):
        return self.guard

    def active_orders(self):
        return self.stored

    def reconcile_fill(self, order, status):
        state = LiveOrderState.PARTIALLY_FILLED if status.filled_quantity else LiveOrderState.ACKNOWLEDGED
        return FillReconciliation(
            order.intent_id, order.broker_order_no, state, status.filled_quantity,
            status.remaining_quantity, status.filled_quantity, status.filled_quantity,
            status.checked_at,
        )

    def claim_cancel(self, order, *, remaining_quantity, requested_at):
        self.cancel_claims.append((order.intent_id, remaining_quantity))
        return True

    def acknowledge_cancel(self, cancellation, *, updated_at):
        self.cancellations.append(cancellation)

    def mark_cancel_uncertain(self, intent_id, *, reason, updated_at):
        self.uncertain.append((intent_id, reason))

    def program_positions(self):
        return dict(self.positions)

    def set_kill_switch(self, *, account_alias, active, updated_at):
        self.kill = active


class SupervisorBroker:
    def __init__(self, order, *, holdings, cancel_failure=None):
        self.order = order
        self.current_holdings = holdings
        self.cancel_failure = cancel_failure
        self.cancel_quantities = []

    def order_status(self, order, *, checked_at):
        return BrokerOrderStatus(
            order.broker_order_no, order.quantity, order.quantity - 4, 4,
            order.limit_price, "부분체결", checked_at,
        )

    def cancel_order(self, order, *, quantity, requested_at):
        self.cancel_quantities.append(quantity)
        if self.cancel_failure:
            raise self.cancel_failure
        return BrokerCancellation(
            order.intent_id, order.broker_order_no, "C-777", quantity, requested_at
        )

    def holdings(self, *, exchange):
        return dict(self.current_holdings)


def intent():
    return build_order_intent(
        event_id="EVENT-1", strategy="CLOSING_BET", side=OrderSide.BUY,
        code="123456", name="테스트", quantity=10, limit_price=10_000,
        reference_price=10_000, reference_at=NOW, created_at=NOW,
        account_alias="main",
    )


def authorization(order):
    return OrderAuthorization(
        AuthorizationStatus.AUTHORIZED, NOW, order.intent_id,
        ("ALL_LIVE_ORDER_GATES_PASSED",),
        approval_challenge(order),
    )


class LiveExecutionTests(unittest.TestCase):
    def test_account_guard_is_write_once_and_round_trips(self):
        ddb = FakeDdb()
        store = DynamoLiveOrderStore(ddb, "table")
        guard = AccountGuard("main", "fingerprint-main", {"123456": 10}, NOW)
        self.assertTrue(store.initialize_account_guard(guard))
        self.assertFalse(store.initialize_account_guard(guard))
        loaded = store.load_account_guard()
        self.assertEqual("fingerprint-main", loaded.account_fingerprint)
        self.assertEqual(10, loaded.protected_quantity("123456"))
        self.assertEqual(0, loaded.protected_quantity("000000"))

    def test_pending_approval_ready_claim_and_ack_are_one_way(self):
        ddb = FakeDdb()
        store = DynamoLiveOrderStore(ddb, "table")
        order_intent = intent()
        self.assertTrue(store.create_pending(order_intent, created_at=NOW))
        self.assertFalse(store.create_pending(order_intent, created_at=NOW))
        user_approval = UserApproval(
            order_intent.intent_id, approval_challenge(order_intent), NOW, "USER"
        )
        self.assertTrue(store.approve(order_intent, user_approval, updated_at=NOW))
        self.assertTrue(store.claim(order_intent.intent_id, claimed_at=NOW))
        self.assertFalse(store.claim(order_intent.intent_id, claimed_at=NOW))
        broker_order = BrokerOrder(
            order_intent.intent_id, "777", OrderSide.BUY, "123456", 10, 10_000,
            "KRX", NOW,
        )
        store.acknowledge(broker_order, updated_at=NOW)
        loaded = store.load(order_intent.intent_id)
        self.assertEqual(LiveOrderState.ACKNOWLEDGED, loaded.state)
        self.assertEqual("777", loaded.broker_order.broker_order_no)
        self.assertEqual(
            frozenset({order_intent.intent_id}), store.submitted_intent_ids()
        )

    def test_partial_and_full_fills_update_program_quantity_by_delta_once(self):
        ddb = FakeDdb()
        store = DynamoLiveOrderStore(ddb, "table")
        order_intent = intent()
        store.create_pending(order_intent, created_at=NOW)
        store.approve(
            order_intent,
            UserApproval(order_intent.intent_id, approval_challenge(order_intent), NOW, "USER"),
            updated_at=NOW,
        )
        store.claim(order_intent.intent_id, claimed_at=NOW)
        order = BrokerOrder(
            order_intent.intent_id, "777", OrderSide.BUY, "123456", 10, 10_000,
            "KRX", NOW,
        )
        store.acknowledge(order, updated_at=NOW)

        partial_status = BrokerOrderStatus(
            "777", 10, 6, 4, 10_020, "부분체결", NOW + timedelta(seconds=10)
        )
        partial = store.reconcile_fill(order, partial_status)
        repeated = store.reconcile_fill(order, partial_status)
        full = store.reconcile_fill(
            order,
            BrokerOrderStatus(
                "777", 10, 10, 0, 10_030, "체결", NOW + timedelta(seconds=20)
            ),
        )
        self.assertEqual(LiveOrderState.PARTIALLY_FILLED, partial.state)
        self.assertEqual(6, partial.fill_delta)
        self.assertEqual(0, repeated.fill_delta)
        self.assertEqual(LiveOrderState.FILLED, full.state)
        self.assertEqual(4, full.fill_delta)
        self.assertEqual(10, store.program_quantity("123456"))

    def test_cancel_state_transition_is_claimed_once_and_acknowledged(self):
        ddb = FakeDdb()
        store = DynamoLiveOrderStore(ddb, "table")
        order_intent = intent()
        store.create_pending(order_intent, created_at=NOW)
        store.approve(
            order_intent,
            UserApproval(order_intent.intent_id, approval_challenge(order_intent), NOW, "USER"),
            updated_at=NOW,
        )
        store.claim(order_intent.intent_id, claimed_at=NOW)
        order = BrokerOrder(
            order_intent.intent_id, "777", OrderSide.BUY, "123456", 10, 10_000,
            "KRX", NOW,
        )
        store.acknowledge(order, updated_at=NOW)
        store.reconcile_fill(
            order,
            BrokerOrderStatus(
                "777", 10, 6, 4, 10_020, "부분체결", NOW + timedelta(seconds=10)
            ),
        )
        self.assertTrue(store.claim_cancel(
            order, remaining_quantity=4, requested_at=NOW + timedelta(seconds=181)
        ))
        self.assertFalse(store.claim_cancel(
            order, remaining_quantity=4, requested_at=NOW + timedelta(seconds=182)
        ))
        store.acknowledge_cancel(
            BrokerCancellation(
                order.intent_id, "777", "C-777", 4, NOW + timedelta(seconds=181)
            ),
            updated_at=NOW + timedelta(seconds=181),
        )
        self.assertEqual(
            LiveOrderState.CANCEL_ACKNOWLEDGED, store.load(order.intent_id).state
        )

    def test_kill_switch_defaults_on_and_requires_matching_account_control(self):
        ddb = FakeDdb()
        store = DynamoLiveOrderStore(ddb, "table")
        self.assertTrue(store.kill_switch_active(account_alias="main"))
        store.set_kill_switch(account_alias="main", active=False, updated_at=NOW)
        self.assertFalse(store.kill_switch_active(account_alias="main"))
        self.assertTrue(store.kill_switch_active(account_alias="different"))

    def test_executor_claims_before_call_and_records_ack(self):
        store = MemoryStore()
        broker = FakeBroker()
        order_intent = intent()
        result = LiveOrderExecutor(broker, store).execute(
            order_intent, authorization(order_intent), submitted_at=NOW
        )
        self.assertEqual(LiveOrderState.ACKNOWLEDGED, result.state)
        self.assertEqual(1, broker.calls)
        self.assertEqual(LiveOrderState.ACKNOWLEDGED, store.state)

    def test_unknown_broker_result_locks_order_without_retry(self):
        store = MemoryStore()
        broker = FakeBroker(TimeoutError("unknown"))
        order_intent = intent()
        executor = LiveOrderExecutor(broker, store)
        first = executor.execute(order_intent, authorization(order_intent), submitted_at=NOW)
        second = executor.execute(order_intent, authorization(order_intent), submitted_at=NOW)
        self.assertEqual(LiveOrderState.UNCERTAIN, first.state)
        self.assertEqual("DUPLICATE_OR_NON_READY_ORDER_BLOCKED", second.detail)
        self.assertEqual(1, broker.calls)

    def test_executor_rejects_expired_or_mutated_authorization_before_claim(self):
        order_intent = intent()
        expired_store = MemoryStore()
        with self.assertRaises(PermissionError):
            LiveOrderExecutor(FakeBroker(), expired_store).execute(
                order_intent,
                authorization(order_intent),
                submitted_at=order_intent.expires_at + timedelta(seconds=1),
            )
        self.assertEqual(0, expired_store.claims)

        changed = build_order_intent(
            event_id=order_intent.event_id,
            strategy=order_intent.strategy,
            side=order_intent.side,
            code=order_intent.code,
            name=order_intent.name,
            quantity=order_intent.quantity,
            limit_price=order_intent.limit_price,
            reference_price=9_900,
            reference_at=order_intent.reference_at,
            created_at=order_intent.created_at,
            account_alias=order_intent.account_alias,
        )
        changed_store = MemoryStore()
        with self.assertRaises(PermissionError):
            LiveOrderExecutor(FakeBroker(), changed_store).execute(
                changed, authorization(order_intent), submitted_at=NOW
            )
        self.assertEqual(0, changed_store.claims)

    def test_holding_mismatch_requires_exact_baseline_plus_program_quantity(self):
        self.assertEqual(
            {}, holding_mismatches({"123456": 16}, {"123456": 10}, {"123456": 6})
        )
        self.assertEqual(
            {"123456": (16, 15)},
            holding_mismatches({"123456": 15}, {"123456": 10}, {"123456": 6}),
        )

    def test_supervisor_cancels_only_remaining_quantity_after_timeout(self):
        order_intent = intent()
        order = BrokerOrder(
            order_intent.intent_id, "777", OrderSide.BUY, "123456", 10, 10_000,
            "KRX", NOW,
        )
        guard = AccountGuard("main", "fp", {"123456": 10}, NOW)
        stored = StoredLiveOrder(order_intent, LiveOrderState.ACKNOWLEDGED, broker_order=order)
        store = SupervisorStore([stored], guard=guard, positions={"123456": 6})
        broker = SupervisorBroker(order, holdings={"123456": 16})
        result = LiveOrderSupervisor(
            broker, store, account_alias="main", max_unfilled_seconds=180
        ).run_once(checked_at=NOW + timedelta(seconds=181), observed_account_fingerprint="fp")
        self.assertEqual([4], broker.cancel_quantities)
        self.assertEqual(1, len(store.cancellations))
        self.assertFalse(result.kill_switch_activated)

    def supervised_buy(self):
        order_intent = intent()
        order = BrokerOrder(
            order_intent.intent_id, "777", OrderSide.BUY, "123456", 10, 10_000, "KRX", NOW,
        )
        guard = AccountGuard("main", "fp", {}, NOW)
        return order, StoredLiveOrder(order_intent, LiveOrderState.ACKNOWLEDGED, broker_order=order), guard

    def test_fill_landing_between_the_reads_is_rechecked_before_any_kill(self):
        order, stored, guard = self.supervised_buy()

        class RacingStore(SupervisorStore):
            def reconcile_fill(self, order, status):
                # The second read of the order is the one that sees the fill.
                self.reconciled = getattr(self, "reconciled", 0) + 1
                if self.reconciled == 2:
                    self.positions = {"123456": 10}
                return super().reconcile_fill(order, status)

        store = RacingStore([stored], guard=guard, positions={})
        broker = SupervisorBroker(order, holdings={"123456": 10})
        result = LiveOrderSupervisor(broker, store, account_alias="main").run_once(
            checked_at=NOW + timedelta(seconds=5), observed_account_fingerprint="fp")
        self.assertFalse(result.kill_switch_activated)
        self.assertIn("HOLDINGS_RECHECKED", result.actions)
        self.assertEqual({}, result.holding_mismatches)

    def test_mismatch_that_survives_the_recheck_or_has_no_open_order_turns_on_the_kill_switch(self):
        order, stored, guard = self.supervised_buy()
        for active, holdings in (([stored], {"123456": 10}), ([], {"123456": 10}),
                                 ([stored], {"123456": 10, "999999": 1})):
            with self.subTest(active=len(active), holdings=holdings):
                store = SupervisorStore(active, guard=guard, positions={})
                broker = SupervisorBroker(order, holdings=holdings)
                result = LiveOrderSupervisor(broker, store, account_alias="main").run_once(
                    checked_at=NOW + timedelta(seconds=5), observed_account_fingerprint="fp")
                self.assertTrue(result.kill_switch_activated)
                self.assertIn("HOLDINGS_MISMATCH", result.actions)

    def test_failed_acknowledgement_keeps_the_broker_order_number(self):
        order_intent = intent()
        store = mock.Mock()
        store.claim.return_value = True
        store.acknowledge.side_effect = ConnectionError()
        result = LiveOrderExecutor(FakeBroker(), store).execute(
            order_intent, authorization(order_intent), submitted_at=NOW, exchange="KRX")
        self.assertEqual(LiveOrderState.UNCERTAIN, result.state)
        self.assertEqual("777", result.broker_order_no)
        self.assertIn("777", store.mark_uncertain.call_args.kwargs["reason"])

    def test_order_number_survives_when_both_ledger_writes_fail(self):
        order_intent = intent()
        store = mock.Mock()
        store.claim.return_value = True
        store.acknowledge.side_effect = ConnectionError()
        store.mark_uncertain.side_effect = ConnectionError()
        with mock.patch("builtins.print") as printed:
            result = LiveOrderExecutor(FakeBroker(), store).execute(
                order_intent, authorization(order_intent), submitted_at=NOW, exchange="KRX")
        self.assertEqual("777", result.broker_order_no)
        self.assertIn("777", printed.call_args.args[0])
        self.assertIn("ledger not updated", result.detail)

    def test_supervisor_cancel_uncertainty_and_restart_ambiguity_turn_on_kill_switch(self):
        order_intent = intent()
        order = BrokerOrder(
            order_intent.intent_id, "777", OrderSide.BUY, "123456", 10, 10_000,
            "KRX", NOW,
        )
        guard = AccountGuard("main", "fp", {"123456": 10}, NOW)
        acknowledged = StoredLiveOrder(
            order_intent, LiveOrderState.ACKNOWLEDGED, broker_order=order
        )
        store = SupervisorStore([acknowledged], guard=guard, positions={"123456": 6})
        broker = SupervisorBroker(
            order, holdings={"123456": 16}, cancel_failure=TimeoutError("unknown")
        )
        result = LiveOrderSupervisor(broker, store, account_alias="main").run_once(
            checked_at=NOW + timedelta(seconds=181), observed_account_fingerprint="fp"
        )
        self.assertTrue(result.kill_switch_activated)
        self.assertTrue(store.kill)
        self.assertEqual(1, len(store.uncertain))

        ambiguous = StoredLiveOrder(order_intent, LiveOrderState.SUBMITTING)
        restarted = SupervisorStore([ambiguous], guard=guard)
        result = LiveOrderSupervisor(
            SupervisorBroker(order, holdings={"123456": 10}), restarted,
            account_alias="main",
        ).run_once(checked_at=NOW + timedelta(seconds=10), observed_account_fingerprint="fp")
        self.assertTrue(result.kill_switch_activated)
        self.assertIn(f"{order_intent.intent_id}:AMBIGUOUS_ORDER_STATE", result.actions)

    def test_execution_lock_allows_one_owner_until_release_or_expiry(self):
        store = DynamoLiveOrderStore(FakeDdb(), "live")
        self.assertTrue(store.acquire_execution_lock("A", acquired_at=NOW))
        self.assertFalse(store.acquire_execution_lock("B", acquired_at=NOW + timedelta(seconds=60)))
        store.release_execution_lock("B")  # not the owner: lock is kept
        self.assertFalse(store.acquire_execution_lock("B", acquired_at=NOW + timedelta(seconds=61)))
        store.release_execution_lock("A")
        self.assertTrue(store.acquire_execution_lock("B", acquired_at=NOW + timedelta(seconds=62)))
        # An abandoned lease expires so a crash cannot block trading forever.
        self.assertTrue(store.acquire_execution_lock("C", acquired_at=NOW + timedelta(seconds=300)))

    def test_order_book_adds_open_buys_same_code_and_ambiguous_orders(self):
        current = intent()
        def stored(code, state, *, event, created=NOW, side=OrderSide.BUY):
            order = build_order_intent(
                event_id=event, strategy="CLOSING_BET", side=side, code=code,
                name="x", quantity=5, limit_price=10_000, reference_price=10_000,
                reference_at=created, created_at=created, account_alias="main",
            )
            return StoredLiveOrder(order, state)
        open_buy = stored("111111", LiveOrderState.ACKNOWLEDGED, event="E1")
        same_filled = stored("123456", LiveOrderState.FILLED, event="E2")
        same_rejected = stored("123456", LiveOrderState.REJECTED, event="E3")
        same_yesterday = stored("123456", LiveOrderState.FILLED, event="E4", created=NOW - timedelta(days=1))
        uncertain = stored("222222", LiveOrderState.UNCERTAIN, event="E5")
        base = AccountRiskState(
            account_alias="main", available_cash=600_000, current_exposure=40_000,
            realized_daily_pnl=0, open_positions=1, owned_quantity=0, kill_switch_active=False,
        )
        result = apply_order_book(
            base, current,
            active=(open_buy, uncertain),
            submitted=(open_buy, same_filled, same_rejected, same_yesterday, uncertain),
            program_positions={"333333": 4},
        )
        self.assertEqual(90_000, result.current_exposure)  # 40,000 + open buy 50,000
        self.assertEqual(2, result.open_positions)  # 333333 held + 111111 pending
        self.assertEqual(1, result.same_code_buy_orders_today)
        self.assertEqual(1, result.ambiguous_orders)


if __name__ == "__main__":
    unittest.main()
