import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from stock_automation import live_cli
from stock_automation.live_execution import DynamoLiveOrderStore
from stock_automation.live_plan import (
    BrokerTestPlan,
    LivePlanStore,
    PlanError,
    PlanRuntime,
    run_plan,
    step_limit,
    tick_ceil,
    tick_floor,
    tick_size,
    validate_plan,
)

KST = timezone(timedelta(hours=9))


class ConditionalFailure(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakePlanDdb:
    """Conditions used by LivePlanStore: write-once put and status/sha guarded updates."""

    def __init__(self):
        self.items = {}

    def put_item(self, **kwargs):
        key = kwargs["Item"]["pk"]["S"]
        if key in self.items:
            raise ConditionalFailure()
        self.items[key] = dict(kwargs["Item"])

    def get_item(self, **kwargs):
        item = self.items.get(kwargs["Key"]["pk"]["S"])
        return {"Item": dict(item)} if item else {}

    def update_item(self, **kwargs):
        item = self.items.get(kwargs["Key"]["pk"]["S"])
        values = kwargs["ExpressionAttributeValues"]
        if item is None:
            raise ConditionalFailure()
        expected = values.get(":approved", values.get(":running"))
        if item["status"] != expected or (":sha" in values and item["plan_sha256"] != values[":sha"]):
            raise ConditionalFailure()
        new = values[":running"] if ":approved" in values else values.get(":status", item["status"])
        item["status"] = new
        for token, field in ((":detail", "detail"), (":at", "updated_at")):
            if token in values:
                item[field] = values[token]


def plan(**overrides):
    values = dict(account_alias="main", trade_date="2026-11-06", window_start="14:45",
                  cancel_code="111111", cancel_name="취소시험", trade_code="222222",
                  trade_name="체결시험", max_limit_price=5_000, cancel_after_seconds=60)
    values.update(overrides)
    return BrokerTestPlan(**values)


class Script:
    """Scripted runtime: per-step submit state and the state seen after supervision."""

    def __init__(self, *, after=None, submitted=None, killed=False, program=1, kill_on=False):
        self.now = datetime(2026, 11, 6, 14, 46, tzinfo=KST)
        self.after = after or {"R1": "CANCELLED", "R2": "FILLED", "R3": "FILLED"}
        self.submitted_state = submitted or {}
        self.killed = killed
        self.program = program
        self.kill_on = kill_on
        self.submitted = []
        self.sleeps = []
        self.kill_set = 0
        self.current = None

    def runtime(self):
        return PlanRuntime(
            clock=lambda: self.now,
            sleep=self.sleep,
            quote=lambda code: (self.now, 3_000),
            submit=self.submit,
            supervise=lambda seconds: (self.killed, ("SUPERVISED",)),
            order_state=lambda step: self.after[step.step],
            program_quantity=lambda code: self.program,
            kill_switch_active=lambda: self.kill_on,
            set_kill_switch_on=self.set_kill,
        )

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)

    def submit(self, step, limit, reference, observed_at, now):
        self.submitted.append((step.step, step.side.value, step.code, limit, reference))
        return self.submitted_state.get(step.step, "ACKNOWLEDGED")

    def set_kill(self):
        self.kill_set += 1


def approved_store(p):
    store = LivePlanStore(FakePlanDdb(), "live")
    store.approve(p, approved_at=datetime(2026, 11, 5, 21, 0, tzinfo=KST))
    return store


class TickTests(unittest.TestCase):
    def test_krx_tick_table_and_rounding(self):
        self.assertEqual([tick_size(p) for p in (1_999, 2_000, 4_999, 5_000, 19_999, 20_000, 49_999, 50_000)],
                         [1, 5, 5, 10, 10, 50, 50, 100])
        self.assertEqual(tick_floor(3_007.9), 3_005)
        self.assertEqual(tick_ceil(3_001), 3_005)
        self.assertEqual(tick_ceil(19_995.5), 20_000)

    def test_marketable_buy_stays_within_the_slippage_policy(self):
        for price in range(1_000, 20_001, 7):
            price -= price % tick_size(price)
            limit = step_limit("R2", price)
            self.assertEqual(limit % tick_size(limit), 0)
            self.assertGreaterEqual(limit, price)
            self.assertLessEqual((limit / price - 1) * 100, 0.5, price)
            self.assertLess(step_limit("R1", price), price * 0.96)
            self.assertLessEqual(step_limit("R3", price), price)


class PlanValidationTests(unittest.TestCase):
    def test_valid_plan_identity_is_its_exact_content(self):
        p = plan()
        validate_plan(p)
        self.assertEqual(p.plan_id, "PLAN-" + p.sha256[:16])
        self.assertEqual(BrokerTestPlan.from_json(p.canonical()), p)
        self.assertNotEqual(plan(max_limit_price=5_010).sha256, p.sha256)
        with self.assertRaises(PlanError):
            BrokerTestPlan.from_json(json.dumps({**json.loads(p.canonical()), "quantity": 10}))

    def test_unsafe_plans_are_rejected(self):
        for overrides in (
            {"trade_code": "111111"},              # one buy per code per day stays enforced
            {"max_limit_price": 20_001},
            {"max_limit_price": 0},
            {"trade_date": "2026-11-07"},          # Saturday
            {"window_start": "09:00"},
            {"window_start": "14:51"},             # ends after 15:10
            {"cancel_code": "12345"},
            {"cancel_after_seconds": 10},
            {"account_alias": " "},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(PlanError):
                validate_plan(plan(**overrides))


class PlanStoreTests(unittest.TestCase):
    def test_approval_is_write_once_and_the_run_is_claimed_once(self):
        p = plan()
        store = approved_store(p)
        self.assertFalse(store.approve(p, approved_at=datetime(2026, 11, 5, 22, tzinfo=KST)))
        loaded, stored = store.load(p.plan_id)
        self.assertEqual((loaded, stored["status"], stored["plan_sha256"]), (p, "APPROVED", p.sha256))
        self.assertTrue(store.claim_run(p, started_at=datetime(2026, 11, 6, 14, 46, tzinfo=KST)))
        self.assertFalse(store.claim_run(p, started_at=datetime(2026, 11, 6, 14, 47, tzinfo=KST)))


class RunPlanTests(unittest.TestCase):
    def run_script(self, script, p=None):
        p = p or plan()
        store = approved_store(p)
        _, stored = store.load(p.plan_id)
        evidence = run_plan(p, stored, store, script.runtime())
        return evidence, store.load(p.plan_id)[1]

    def test_complete_plan_places_exactly_three_one_share_orders_then_kill_switch_on(self):
        script = Script()
        evidence, stored = self.run_script(script)
        self.assertEqual(evidence["status"], "COMPLETED")
        self.assertEqual(stored["status"], "COMPLETED")
        self.assertEqual([x[:3] for x in script.submitted],
                         [("R1", "BUY", "111111"), ("R2", "BUY", "222222"), ("R3", "SELL", "222222")])
        self.assertEqual([x[3] for x in script.submitted], [2_850, 3_010, 2_985])
        self.assertIn(65, script.sleeps)               # R1 left unfilled past the cancel time
        self.assertEqual(script.kill_set, 1)

    def test_unfilled_marketable_buy_stops_before_any_sell(self):
        script = Script(after={"R1": "CANCELLED", "R2": "ACKNOWLEDGED", "R3": "FILLED"})
        evidence, stored = self.run_script(script)
        self.assertEqual((evidence["status"], stored["status"]), ("FAILED", "FAILED"))
        self.assertEqual([x[0] for x in script.submitted], ["R1", "R2"])
        self.assertIn("R2: UNEXPECTED_STATE", evidence["stopped"])
        self.assertEqual(script.kill_set, 1)

    def test_supervisor_kill_switch_or_rejection_stops_the_plan(self):
        for script, reason in ((Script(killed=True), "R1: KILL_SWITCH_ON"),
                               (Script(submitted={"R1": "READY"}), "R1: NOT_ACKNOWLEDGED")):
            with self.subTest(reason=reason):
                evidence, _ = self.run_script(script)
                self.assertEqual(evidence["status"], "FAILED")
                self.assertEqual(evidence["stopped"], reason)
                self.assertEqual(len(script.submitted), 1)
                self.assertEqual(script.kill_set, 1)

    def test_price_cap_and_program_quantity_are_checked_before_submitting(self):
        script = Script()
        evidence, _ = self.run_script(script, plan(max_limit_price=2_800))
        self.assertEqual(evidence["stopped"], "R1: LIMIT_ABOVE_APPROVED_CAP")
        self.assertEqual(script.submitted, [])
        script = Script()
        evidence, _ = self.run_script(script, plan(max_limit_price=2_900))
        self.assertEqual(evidence["stopped"], "R2: LIMIT_ABOVE_APPROVED_CAP")
        self.assertEqual([x[0] for x in script.submitted], ["R1"])
        script = Script(program=2)
        evidence, _ = self.run_script(script)
        self.assertEqual(evidence["stopped"], "R3: PROGRAM_QUANTITY_NOT_ONE")
        self.assertEqual([x[0] for x in script.submitted], ["R1", "R2"])

    def test_run_refuses_outside_window_with_kill_switch_on_or_when_already_run(self):
        p = plan()
        for now, kill_on in ((datetime(2026, 11, 6, 14, 44, tzinfo=KST), False),
                             (datetime(2026, 11, 6, 15, 6, tzinfo=KST), False),
                             (datetime(2026, 11, 5, 14, 46, tzinfo=KST), False),
                             (datetime(2026, 11, 6, 14, 46, tzinfo=KST), True)):
            with self.subTest(now=now, kill_on=kill_on):
                store = approved_store(p)
                script = Script(kill_on=kill_on)
                script.now = now
                with self.assertRaises(PlanError):
                    run_plan(p, store.load(p.plan_id)[1], store, script.runtime())
                self.assertEqual((script.submitted, script.kill_set), ([], 0))
                self.assertEqual(store.load(p.plan_id)[1]["status"], "APPROVED")
        store = approved_store(p)
        stored = store.load(p.plan_id)[1]
        run_plan(p, stored, store, Script().runtime())
        with self.assertRaises(PlanError):
            run_plan(p, store.load(p.plan_id)[1], store, Script().runtime())
        tampered = dict(stored, plan_sha256="0" * 64)
        with self.assertRaises(PlanError):
            run_plan(p, tampered, approved_store(p), Script().runtime())

    def test_unexpected_error_still_turns_the_kill_switch_on_and_marks_failure(self):
        script = Script()
        def broken(*args):
            raise RuntimeError("network")
        p = plan()
        store = approved_store(p)
        runtime = script.runtime()
        runtime.submit = broken
        with self.assertRaises(RuntimeError):
            run_plan(p, store.load(p.plan_id)[1], store, runtime)
        self.assertEqual(script.kill_set, 1)
        self.assertEqual(store.load(p.plan_id)[1]["status"], "FAILED")


class PlanStrategyGateTests(unittest.TestCase):
    def test_broker_test_orders_are_refused_by_the_default_policy(self):
        from dataclasses import replace
        from stock_automation.live_plan import PLAN_STRATEGY
        from stock_automation.order_safety import (AccountRiskState, LiveOrderPolicy, OrderSide,
            UserApproval, approval_challenge, authorize_live_order, build_order_intent)
        now = datetime(2026, 11, 6, 14, 46, tzinfo=KST)
        intent = build_order_intent(event_id="PLAN-x-R2", strategy=PLAN_STRATEGY, side=OrderSide.BUY,
            code="222222", name="체결시험", quantity=1, limit_price=3_010, reference_price=3_000,
            reference_at=now, created_at=now, account_alias="main")
        approval = UserApproval(intent.intent_id, approval_challenge(intent), now, "USER")
        state = AccountRiskState(account_alias="main", available_cash=100_000, current_exposure=0,
            realized_daily_pnl=0, open_positions=0, owned_quantity=0, kill_switch_active=False,
            observed_account_fingerprint="f" * 64, holdings_reconciled=True)
        default = LiveOrderPolicy(live_order_enabled=True, expected_account_fingerprint="f" * 64)
        refused = authorize_live_order(intent, approval=approval, state=state, policy=default, checked_at=now)
        self.assertEqual(refused.reason_codes, ("STRATEGY_NOT_ALLOWED",))
        plan_policy = replace(default, allowed_strategies=(*default.allowed_strategies, PLAN_STRATEGY))
        self.assertTrue(authorize_live_order(intent, approval=approval, state=state,
                                             policy=plan_policy, checked_at=now).authorized)
        # Every other gate still applies to plan orders, e.g. the kill switch.
        blocked = authorize_live_order(intent, approval=approval, state=replace(state, kill_switch_active=True),
                                       policy=plan_policy, checked_at=now)
        self.assertEqual(blocked.reason_codes, ("KILL_SWITCH_ACTIVE",))


class PlanCliTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"LIVE_APPROVED_ACCOUNT_ALIAS": "main"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.ddb = FakePlanDdb()
        self.store = patch.object(live_cli, "_store", return_value=DynamoLiveOrderStore(self.ddb, "live"))
        self.store.start()
        self.addCleanup(self.store.stop)

    def approve(self, p, confirm, now):
        clock = SimpleNamespace(now=lambda tz=None: now)
        with patch.object(live_cli, "datetime", clock), redirect_stdout(io.StringIO()) as out:
            live_cli.plan_approve(SimpleNamespace(plan_json=p.canonical(), confirm=confirm, table=None))
        return out.getvalue()

    def test_approve_requires_exact_hash_alias_and_a_future_window(self):
        p = plan()
        evening = datetime(2026, 11, 5, 21, 0, tzinfo=KST)
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            self.approve(p, "0" * 64, evening)
        with self.assertRaisesRegex(RuntimeError, "before its window"):
            self.approve(p, p.sha256, datetime(2026, 11, 6, 14, 45, tzinfo=KST))
        with self.assertRaisesRegex(RuntimeError, "approved"):
            self.approve(plan(account_alias="other"), plan(account_alias="other").sha256, evening)
        self.assertIn("PLAN_APPROVED", self.approve(p, p.sha256, evening))
        self.assertEqual(self.ddb.items["LIVE_PLAN#" + p.plan_id]["status"]["S"], "APPROVED")
        with self.assertRaisesRegex(RuntimeError, "already approved"):
            self.approve(p, p.sha256, evening)

    def test_run_requires_confirmation_and_live_order_enabled(self):
        with self.assertRaisesRegex(RuntimeError, "RUN_APPROVED_BROKER_TEST_PLAN"):
            live_cli.plan_run(SimpleNamespace(plan_id="PLAN-x", confirm="yes", table=None))
        with patch.dict(os.environ, {"LIVE_ORDER_ENABLED": "0"}):
            with self.assertRaisesRegex(RuntimeError, "LIVE_ORDER_ENABLED"):
                live_cli.plan_run(SimpleNamespace(plan_id="PLAN-x", confirm="RUN_APPROVED_BROKER_TEST_PLAN", table=None))


class PlanFailureCleanupTests(unittest.TestCase):
    """A failed run has nobody watching it afterwards."""

    def run_failing(self, script, p=None):
        p = p or plan()
        store = approved_store(p)
        return run_plan(p, store.load(p.plan_id)[1], store, script.runtime()), store, p

    def test_unfilled_buy_waits_long_enough_for_the_supervisor_to_cancel_it(self):
        for seconds in (30, 60, 180):
            with self.subTest(seconds=seconds):
                script = Script(after={"R1": "CANCELLED", "R2": "ACKNOWLEDGED", "R3": "FILLED"})
                self.run_failing(script, plan(cancel_after_seconds=seconds))
                r2_waits = script.sleeps[1:]
                self.assertGreater(sum(r2_waits), seconds)

    def test_failed_run_sweeps_open_orders_and_lists_what_remains(self):
        script = Script(after={"R1": "ACKNOWLEDGED", "R2": "FILLED", "R3": "FILLED"}, program=0)
        calls = []
        runtime = script.runtime()
        runtime.supervise = lambda seconds: (calls.append(seconds), (False, ("SWEPT",)))[1]
        runtime.open_orders = lambda: [{"intent_id": "I", "broker_order_no": "77"}]
        p = plan()
        store = approved_store(p)
        evidence = run_plan(p, store.load(p.plan_id)[1], store, runtime)
        self.assertEqual("FAILED", evidence["status"])
        self.assertEqual([1, 1], calls[-2:])
        self.assertEqual([["SWEPT"], ["SWEPT"]], evidence["sweep"])
        self.assertEqual([{"intent_id": "I", "broker_order_no": "77"}], evidence["open_orders"])
        self.assertEqual({"111111": 0, "222222": 0}, evidence["program_quantity"])
        self.assertTrue(evidence["kill_switch_on"])
        self.assertEqual(1, script.kill_set)

    def test_unexpected_exception_still_sweeps_and_keeps_only_its_type(self):
        script = Script()
        runtime = script.runtime()
        calls = []

        def supervise(seconds):
            calls.append(seconds)
            if len(calls) == 1:
                raise ConnectionError("account 12345678 refused")
            return False, ("SWEPT",)

        runtime.supervise = supervise
        p = plan()
        store = approved_store(p)
        with self.assertRaises(ConnectionError):
            run_plan(p, store.load(p.plan_id)[1], store, runtime)
        loaded = store.load(p.plan_id)[1]
        self.assertEqual("FAILED", loaded["status"])
        self.assertIn('"stopped": "ConnectionError"', loaded["detail"])
        self.assertNotIn("12345678", loaded["detail"])
        self.assertEqual([60, 1, 1], calls)
        self.assertEqual(1, script.kill_set)

    def test_a_failing_sweep_still_finishes_the_plan(self):
        script = Script(after={"R1": "ACKNOWLEDGED", "R2": "FILLED", "R3": "FILLED"})
        runtime = script.runtime()
        calls = []

        def supervise(seconds):
            calls.append(seconds)
            if seconds == 1:
                raise TimeoutError()
            return False, ("OK",)

        runtime.supervise = supervise
        p = plan()
        store = approved_store(p)
        evidence = run_plan(p, store.load(p.plan_id)[1], store, runtime)
        self.assertEqual([["SWEEP_FAILED:TimeoutError"]] * 2, evidence["sweep"])
        self.assertEqual("FAILED", store.load(p.plan_id)[1]["status"])

    def test_sweep_stops_at_its_time_budget_and_interim_evidence_is_already_stored(self):
        script = Script(after={"R1": "ACKNOWLEDGED", "R2": "FILLED", "R3": "FILLED"})
        runtime = script.runtime()
        details = []

        def slow(seconds):
            if seconds == 1:
                details.append(store.load(p.plan_id)[1].get("detail", ""))
                script.now += timedelta(seconds=240)
            return False, ("SLOW",)

        runtime.supervise = slow
        p = plan()
        store = approved_store(p)
        evidence = run_plan(p, store.load(p.plan_id)[1], store, runtime)
        self.assertEqual([["SLOW"], ["SWEEP_BUDGET_SPENT"]], evidence["sweep"])
        self.assertIn('"steps"', details[0])

    def test_a_failed_finish_keeps_the_original_error_and_reports_the_evidence(self):
        script = Script()
        runtime = script.runtime()
        reports = []
        runtime.report = lambda evidence: reports.append(json.dumps(evidence))

        def broken(_seconds):
            raise ConnectionError("original")

        runtime.supervise = broken
        p = plan()
        store = approved_store(p)
        stored = store.load(p.plan_id)[1]
        store.finish = patch.object(store, "finish", side_effect=TimeoutError()).start()
        self.addCleanup(patch.stopall)
        with self.assertRaises(ConnectionError):
            run_plan(p, stored, store, runtime)
        self.assertIn('"status": "FAILED"', reports[-2])
        self.assertIn("TimeoutError", reports[-1])

    def test_cleanup_is_shielded_before_anything_else_runs(self):
        order = []
        runtime = Script().runtime()
        runtime.enter_cleanup = lambda: order.append("shield")
        runtime.set_kill_switch_on = lambda: order.append("kill")
        p = plan()
        store = approved_store(p)
        run_plan(p, store.load(p.plan_id)[1], store, runtime)
        self.assertEqual(["shield", "kill"], order)

    def test_kill_switch_goes_on_before_the_sweep(self):
        order = []
        script = Script(after={"R1": "ACKNOWLEDGED", "R2": "FILLED", "R3": "FILLED"})
        runtime = script.runtime()
        runtime.set_kill_switch_on = lambda: order.append("kill")
        runtime.supervise = lambda seconds: (order.append(seconds), (False, ()))[1]
        p = plan()
        store = approved_store(p)
        run_plan(p, store.load(p.plan_id)[1], store, runtime)
        self.assertEqual(["kill", 1, 1], order[-3:])

    def test_interrupted_run_keeps_the_exit_type_as_evidence(self):
        script = Script()
        runtime = script.runtime()
        stops = []

        def stopped(_seconds):
            # The first stop request only: cleanup ignores the later ones.
            if not stops:
                stops.append(1)
                raise SystemExit(143)
            return False, ()

        runtime.supervise = stopped
        p = plan()
        store = approved_store(p)
        with self.assertRaises(SystemExit):
            run_plan(p, store.load(p.plan_id)[1], store, runtime)
        self.assertIn('"stopped": "SystemExit"', store.load(p.plan_id)[1]["detail"])

    def test_completed_run_does_not_sweep(self):
        evidence, _store, _p = self.run_failing(Script())
        self.assertEqual("COMPLETED", evidence["status"])
        self.assertNotIn("sweep", evidence)

    def test_kill_switch_write_is_retried_and_a_failure_is_recorded(self):
        script = Script()
        runtime = script.runtime()
        attempts = []

        def flaky():
            attempts.append(1)
            if len(attempts) < 3:
                raise ConnectionError()

        runtime.set_kill_switch_on = flaky
        p = plan()
        store = approved_store(p)
        self.assertTrue(run_plan(p, store.load(p.plan_id)[1], store, runtime)["kill_switch_on"])
        self.assertEqual(3, len(attempts))

        def broken():
            raise ConnectionError()

        p = plan(cancel_code="333333")
        store = approved_store(p)
        runtime = Script().runtime()
        runtime.set_kill_switch_on = broken
        self.assertFalse(run_plan(p, store.load(p.plan_id)[1], store, runtime)["kill_switch_on"])
        self.assertEqual("COMPLETED", store.load(p.plan_id)[1]["status"])

    def test_buy_cap_does_not_block_the_sell_that_exits(self):
        script = Script()
        runtime = script.runtime()
        prices = {"111111": 3_000, "222222": 3_000}

        def quote(code):
            price = prices[code]
            if script.submitted and script.submitted[-1][0] == "R2":
                price = 6_000  # above max_limit_price 5,000 after the buy filled
            return script.now, price

        runtime.quote = quote
        p = plan()
        store = approved_store(p)
        evidence = run_plan(p, store.load(p.plan_id)[1], store, runtime)
        self.assertEqual("COMPLETED", evidence["status"])
        self.assertEqual("R3", script.submitted[-1][0])


if __name__ == "__main__":
    unittest.main()
