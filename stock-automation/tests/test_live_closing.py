from __future__ import annotations

import contextlib
import io
import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from stock_automation import cli
from stock_automation.calendar import TradingCalendar
from stock_automation.live_closing import (
    LiveClosingApproval,
    LiveClosingError,
    LiveClosingRuntime,
    LiveClosingStore,
    closing_buy_limit,
    closing_sell_limit,
    run_closing_entry,
    run_closing_exit,
    run_closing_reconcile,
    validate_approval,
)

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]


class FakeDynamo:
    def __init__(self) -> None:
        self.items: dict[str, dict] = {}

    def put_item(self, *, TableName, Item, ConditionExpression=None, **_kwargs):
        pk = Item["pk"]["S"]
        if ConditionExpression == "attribute_not_exists(pk)" and pk in self.items:
            exc = RuntimeError("conditional failed")
            exc.response = {"Error": {"Code": "ConditionalCheckFailedException"}}
            raise exc
        self.items[pk] = dict(Item)

    def get_item(self, *, TableName, Key, **_kwargs):
        pk = Key["pk"]["S"]
        item = self.items.get(pk)
        return {"Item": dict(item)} if item is not None else {}

    def update_item(self, *, TableName, Key, UpdateExpression, ExpressionAttributeValues, **_kwargs):
        pk = Key["pk"]["S"]
        item = self.items[pk]
        if ":pos" in ExpressionAttributeValues:
            item["open_position_json"] = ExpressionAttributeValues[":pos"]
        if ":empty" in ExpressionAttributeValues:
            item["open_position_json"] = ExpressionAttributeValues[":empty"]
            item["cumulative_realized_pnl"] = ExpressionAttributeValues[":cum"]
            item["consecutive_losses"] = ExpressionAttributeValues[":streak"]
            item["last_realized_pnl"] = ExpressionAttributeValues[":pnl"]


def _calendar() -> TradingCalendar:
    return TradingCalendar.from_dict({
        "year": 2026,
        "reviewed_through": "2026-12-30",
        "automatic_schedule_eligible": True,
        "holidays": ["2026-12-25"],
        "special_session_review_dates": ["2026-11-19"],
    })


def _approval() -> LiveClosingApproval:
    return LiveClosingApproval(
        account_alias="main",
        start_date="2026-11-26",
        end_date="2026-12-02",
        approved_dates=("2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02"),
        rule_version="closing-v0.3.2",
    )


def _buy_decision(trade_date: str = "2026-11-26", price: int = 10_000, stop: int = 9_650) -> dict:
    return {
        "event_id": f"SIM-{trade_date.replace('-', '')}-KRX_1520-abc",
        "decision": "BUY",
        "rule_version": "closing-v0.3.2",
        "decided_at": f"{trade_date}T15:20:45+09:00",
        "position": {
            "code": "267850",
            "name": "테스트종목",
            "entry_price": price,
            "stop_price": stop,
        },
    }


class LiveClosingTests(unittest.TestCase):
    def test_validate_approval_rejects_unsafe_capital_loss_or_calendar_dates(self):
        cal = _calendar()
        base = _approval()
        validate_approval(base, calendar=cal)

        with self.assertRaises(LiveClosingError):
            validate_approval(replace(base, max_order_amount=100_001), calendar=cal)
        with self.assertRaises(LiveClosingError):
            validate_approval(replace(base, max_total_exposure=150_000), calendar=cal)
        with self.assertRaises(LiveClosingError):
            validate_approval(replace(base, max_daily_loss=5_001), calendar=cal)
        with self.assertRaises(LiveClosingError):
            validate_approval(replace(base, max_cumulative_loss=10_001), calendar=cal)
        with self.assertRaises(LiveClosingError):
            validate_approval(replace(base, max_consecutive_losses=4), calendar=cal)
        with self.assertRaises(LiveClosingError):
            validate_approval(
                LiveClosingApproval(
                    account_alias="main",
                    start_date="2026-11-28",
                    end_date="2026-11-28",
                    approved_dates=("2026-11-28",),
                    rule_version="closing-v0.3.2",
                ),
                calendar=cal,
            )
        for blocked_day in ("2026-12-25", "2026-11-19"):
            with self.assertRaises(ValueError):
                validate_approval(
                    LiveClosingApproval(
                        account_alias="main",
                        start_date=blocked_day,
                        end_date=blocked_day,
                        approved_dates=(blocked_day,),
                        rule_version="closing-v0.3.2",
                    ),
                    calendar=cal,
                )

    def test_tick_limits_respect_auction_premium_and_exit_discounts(self):
        self.assertEqual(10_080, closing_buy_limit(10_000))
        self.assertEqual(20_150, closing_buy_limit(20_000))
        self.assertEqual(9_900, closing_sell_limit(10_000, retry=False))
        self.assertEqual(9_800, closing_sell_limit(10_000, retry=True))

    def test_full_cycle_entry_reconcile_and_exit_with_realized_pnl(self):
        ddb = FakeDynamo()
        store = LiveClosingStore(ddb, "stock-automation-live")
        approval = _approval()
        store.approve_period(approval, approved_at=datetime(2026, 11, 25, 20, 0, tzinfo=KST))

        clock = [datetime(2026, 11, 26, 15, 22, 5, tzinfo=KST)]
        kill_switches = []
        orders = []
        broker_holdings = {}
        program_holdings = {}
        baseline_holdings = {"005930": 10}
        decisions = [None, _buy_decision("2026-11-26", price=10_000, stop=9_650)]
        poll_idx = [0]

        def load_decision(_day):
            idx = min(poll_idx[0], len(decisions) - 1)
            poll_idx[0] += 1
            return decisions[idx]

        def submit_order(**kwargs):
            orders.append(kwargs)
            intent_id = f"ORD-{len(orders)}"
            if kwargs["side"].value == "BUY":
                broker_holdings[kwargs["code"]] = kwargs["quantity"]
                program_holdings[kwargs["code"]] = kwargs["quantity"]
            return {"status": "BROKER_ACCEPTED", "intent_id": intent_id, "broker_order_no": str(len(orders))}

        def reconcile_order(intent_id):
            if intent_id == "ORD-1":
                qty = orders[0]["quantity"]
                return {"state": "FILLED", "filled_quantity": qty, "remaining_quantity": 0, "average_fill_price": 10_050}
            qty = orders[1]["quantity"]
            return {"state": "FILLED", "filled_quantity": qty, "remaining_quantity": 0, "average_fill_price": 10_300}

        runtime = LiveClosingRuntime(
            live_order_enabled=lambda: True,
            kill_switch_active=lambda _a: False,
            set_kill_switch_on=lambda a, r: kill_switches.append((a, r)),
            load_paper_decision=load_decision,
            load_calendar=_calendar,
            current_quote=lambda _c: (clock[0], 10_000 if not orders else 10_300),
            submit_order=submit_order,
            reconcile_order=reconcile_order,
            cancel_order=lambda _id: {"status": "CANCELLED"},
            program_and_broker_holdings=lambda _a: (dict(broker_holdings), dict(baseline_holdings), dict(program_holdings)),
            now=lambda: clock[0],
            sleep=lambda _s: None,
        )

        # 15:22 entry polls once (None -> BUY), re-sizes strictly under 100k & 5k loss limit
        entry_res = run_closing_entry(store, approval.approval_id, runtime, poll_seconds=10, poll_interval=0)
        self.assertEqual("BUY_SUBMITTED", entry_res["status"])
        self.assertEqual(8, entry_res["quantity"])  # 8 * 10,080 = 80,640 <= 100,000; loss w/ costs <= 5,000
        self.assertEqual(10_080, entry_res["limit_price"])

        # Duplicate 15:22 run is refused cleanly
        dup = run_closing_entry(store, approval.approval_id, runtime)
        self.assertEqual("BLOCKED", dup["status"])
        self.assertEqual("EXISTING_OPEN_POSITION", dup["reason"])
        self.assertEqual(1, len(kill_switches))

        # 15:31 post-close reconciliation locks exact fill price & quantity
        clock[0] = datetime(2026, 11, 26, 15, 31, 30, tzinfo=KST)
        rec_res = run_closing_reconcile(store, approval.approval_id, runtime)
        self.assertEqual("FILLED", rec_res["status"])
        self.assertEqual(8, rec_res["filled_quantity"])
        self.assertEqual(10_050, rec_res["entry_price"])

        # Next day 09:10 exit sells only the 8 program-owned shares (never 005930 baseline)
        clock[0] = datetime(2026, 11, 27, 9, 10, 5, tzinfo=KST)
        exit_res = run_closing_exit(store, approval.approval_id, runtime, retry_wait_seconds=0, final_wait_seconds=0)
        self.assertEqual("EXITED", exit_res["status"])
        self.assertEqual(8, exit_res["quantity"])
        self.assertGreater(exit_res["net_pnl"], 0)
        self.assertEqual(0, exit_res["consecutive_losses"])
        self.assertIsNone(store.load_approval(approval.approval_id)["open_position"])

    def test_partial_fill_and_zero_fill_expiry_handle_quantities_without_post_close_cancel(self):
        ddb = FakeDynamo()
        store = LiveClosingStore(ddb, "stock-automation-live")
        approval = _approval()
        store.approve_period(approval, approved_at=datetime(2026, 11, 25, 20, 0, tzinfo=KST))

        # Partial fill: ordered 9, filled 4
        store.save_open_position(approval.approval_id, {
            "status": "PENDING_FILL", "trade_date": "2026-11-26", "code": "267850", "name": "테스트종목",
            "ordered_quantity": 9, "filled_quantity": 0, "limit_price": 10_080, "entry_price": 10_080, "intent_id": "ORD-1",
        })
        cancellations = []
        runtime = LiveClosingRuntime(
            live_order_enabled=lambda: True,
            kill_switch_active=lambda _a: False,
            set_kill_switch_on=lambda _a, _r: None,
            load_paper_decision=lambda _d: None,
            load_calendar=_calendar,
            current_quote=lambda _c: (datetime(2026, 11, 26, 15, 31, tzinfo=KST), 10_080),
            submit_order=lambda **_kw: {},
            reconcile_order=lambda _id: {"filled_quantity": 4, "average_fill_price": 10_080},
            cancel_order=lambda oid: cancellations.append(oid) or {},
            program_and_broker_holdings=lambda _a: ({"267850": 4}, {}, {"267850": 4}),
            now=lambda: datetime(2026, 11, 26, 15, 31, 10, tzinfo=KST),
        )
        res = run_closing_reconcile(store, approval.approval_id, runtime)
        self.assertEqual("PARTIALLY_FILLED", res["status"])
        self.assertEqual(4, res["filled_quantity"])
        self.assertEqual([], cancellations)

        # Unfilled expiry: ordered 9, filled 0 -> cleared without cancel call
        store.save_open_position(approval.approval_id, {
            "status": "PENDING_FILL", "trade_date": "2026-11-27", "code": "267850", "name": "테스트종목",
            "ordered_quantity": 9, "filled_quantity": 0, "limit_price": 10_080, "entry_price": 10_080, "intent_id": "ORD-2",
        })
        runtime_zero = replace(
            runtime,
            reconcile_order=lambda _id: {"filled_quantity": 0, "average_fill_price": None},
            program_and_broker_holdings=lambda _a: ({}, {}, {}),
            now=lambda: datetime(2026, 11, 27, 15, 31, 10, tzinfo=KST),
        )
        res_zero = run_closing_reconcile(store, approval.approval_id, runtime_zero)
        self.assertEqual("UNFILLED_EXPIRED", res_zero["status"])
        self.assertIsNone(store.load_approval(approval.approval_id)["open_position"])
        self.assertEqual([], cancellations)

    def test_exit_single_retry_and_double_failure_kill_switch(self):
        ddb = FakeDynamo()
        store = LiveClosingStore(ddb, "stock-automation-live")
        approval = _approval()
        store.approve_period(approval, approved_at=datetime(2026, 11, 25, 20, 0, tzinfo=KST))
        store.save_open_position(approval.approval_id, {
            "status": "OPEN", "trade_date": "2026-11-26", "code": "267850", "name": "테스트종목",
            "ordered_quantity": 5, "filled_quantity": 5, "limit_price": 10_000, "entry_price": 10_000, "intent_id": "ORD-1",
        })

        submitted = []
        cancelled = []
        kill_switches = []
        rec_seq = [
            {"filled_quantity": 0, "average_fill_price": None},
            {"filled_quantity": 5, "average_fill_price": 9_800},
        ]

        runtime = LiveClosingRuntime(
            live_order_enabled=lambda: True,
            kill_switch_active=lambda _a: False,
            set_kill_switch_on=lambda a, r: kill_switches.append((a, r)),
            load_paper_decision=lambda _d: None,
            load_calendar=_calendar,
            current_quote=lambda _c: (datetime(2026, 11, 27, 9, 10, tzinfo=KST), 10_000),
            submit_order=lambda **kw: submitted.append(kw) or {"status": "BROKER_ACCEPTED", "intent_id": f"EXIT-{len(submitted)}"},
            reconcile_order=lambda _id: rec_seq.pop(0),
            cancel_order=lambda oid: cancelled.append(oid) or {"status": "CANCELLED"},
            program_and_broker_holdings=lambda _a: ({"267850": 5}, {}, {"267850": 5}),
            now=lambda: datetime(2026, 11, 27, 9, 10, 5, tzinfo=KST),
            sleep=lambda _s: None,
        )
        res = run_closing_exit(store, approval.approval_id, runtime, retry_wait_seconds=0, final_wait_seconds=0)
        self.assertEqual("EXITED", res["status"])
        self.assertEqual([9_900, 9_800], [o["limit_price"] for o in submitted])
        self.assertEqual(["EXIT-1"], cancelled)
        self.assertEqual([], kill_switches)

        # Double-unfilled exit must cancel second attempt and turn kill switch ON
        store.save_open_position(approval.approval_id, {
            "status": "OPEN", "trade_date": "2026-11-27", "code": "267850", "name": "테스트종목",
            "ordered_quantity": 5, "filled_quantity": 5, "limit_price": 10_000, "entry_price": 10_000, "intent_id": "ORD-2",
        })
        runtime_fail = replace(
            runtime,
            reconcile_order=lambda _id: {"filled_quantity": 0, "average_fill_price": None},
        )
        fail_res = run_closing_exit(store, approval.approval_id, runtime_fail, retry_wait_seconds=0, final_wait_seconds=0)
        self.assertEqual("FAILED", fail_res["status"])
        self.assertEqual("SELL_UNFILLED_MANUAL_INTERVENTION_REQUIRED", fail_res["reason"])
        self.assertEqual(1, len(kill_switches))

    def test_circuit_breakers_cumulative_loss_and_consecutive_losses(self):
        ddb = FakeDynamo()
        store = LiveClosingStore(ddb, "stock-automation-live")
        approval = _approval()
        store.approve_period(approval, approved_at=datetime(2026, 11, 25, 20, 0, tzinfo=KST))
        kill_switches = []

        # Three consecutive losing exits trigger CONSECUTIVE_LOSS_CIRCUIT_BREAKER
        for idx, trade_date in enumerate(("2026-11-26", "2026-11-27", "2026-11-30"), start=1):
            store.save_open_position(approval.approval_id, {
                "status": "OPEN", "trade_date": trade_date, "code": "267850", "name": "테스트종목",
                "ordered_quantity": 5, "filled_quantity": 5, "limit_price": 10_000, "entry_price": 10_000, "intent_id": f"ORD-{idx}",
            })
            exit_day = {"2026-11-26": "2026-11-27", "2026-11-27": "2026-11-30", "2026-11-30": "2026-12-01"}[trade_date]
            runtime = LiveClosingRuntime(
                live_order_enabled=lambda: True,
                kill_switch_active=lambda _a: False,
                set_kill_switch_on=lambda a, r: kill_switches.append((a, r)),
                load_paper_decision=lambda _d: None,
                load_calendar=_calendar,
                current_quote=lambda _c: (datetime.fromisoformat(f"{exit_day}T09:10:00+09:00"), 9_900),
                submit_order=lambda **_kw: {"status": "BROKER_ACCEPTED", "intent_id": f"SELL-{idx}"},
                reconcile_order=lambda _id: {"filled_quantity": 5, "average_fill_price": 9_800},
                cancel_order=lambda _id: {},
                program_and_broker_holdings=lambda _a: ({"267850": 5}, {}, {"267850": 5}),
                now=lambda: datetime.fromisoformat(f"{exit_day}T09:10:05+09:00"),
                sleep=lambda _s: None,
            )
            res = run_closing_exit(store, approval.approval_id, runtime, retry_wait_seconds=0, final_wait_seconds=0)
            self.assertEqual("EXITED", res["status"])
        self.assertEqual("CONSECUTIVE_LOSS_CIRCUIT_BREAKER", kill_switches[-1][1])

        # Cumulative -10,000 loss triggers CUMULATIVE_LOSS_CIRCUIT_BREAKER directly on entry
        ddb2 = FakeDynamo()
        store2 = LiveClosingStore(ddb2, "stock-automation-live")
        store2.approve_period(approval, approved_at=datetime(2026, 11, 25, 20, 0, tzinfo=KST))
        store2.record_realized_exit(approval.approval_id, net_pnl=-10_000, cumulative_realized_pnl=-10_000, consecutive_losses=1)
        ks2 = []
        runtime2 = LiveClosingRuntime(
            live_order_enabled=lambda: True,
            kill_switch_active=lambda _a: False,
            set_kill_switch_on=lambda a, r: ks2.append((a, r)),
            load_paper_decision=lambda d: _buy_decision(d),
            load_calendar=_calendar,
            current_quote=lambda _c: (datetime(2026, 11, 26, 15, 22, 0, tzinfo=KST), 10_000),
            submit_order=lambda **_kw: {"status": "BROKER_ACCEPTED", "intent_id": "NEVER"},
            reconcile_order=lambda _id: {},
            cancel_order=lambda _id: {},
            program_and_broker_holdings=lambda _a: ({}, {}, {}),
            now=lambda: datetime(2026, 11, 26, 15, 22, 5, tzinfo=KST),
            sleep=lambda _s: None,
        )
        blocked = run_closing_entry(store2, approval.approval_id, runtime2)
        self.assertEqual("HALTED", blocked["status"])
        self.assertEqual("CUMULATIVE_LOSS_CIRCUIT_BREAKER", blocked["reason"])
        self.assertEqual([("main", "CUMULATIVE_LOSS_CIRCUIT_BREAKER")], ks2)

    def test_entry_blocks_no_trade_wrong_rule_or_outside_approved_dates(self):
        ddb = FakeDynamo()
        store = LiveClosingStore(ddb, "stock-automation-live")
        approval = _approval()
        store.approve_period(approval, approved_at=datetime(2026, 11, 25, 20, 0, tzinfo=KST))

        runtime_no_trade = LiveClosingRuntime(
            live_order_enabled=lambda: True,
            kill_switch_active=lambda _a: False,
            set_kill_switch_on=lambda _a, _r: None,
            load_paper_decision=lambda _d: {
                "decision": "NO_TRADE", "rule_version": "closing-v0.3.2", "decided_at": "2026-11-26T15:20:45+09:00",
            },
            load_calendar=_calendar,
            current_quote=lambda _c: (datetime(2026, 11, 26, 15, 22, 0, tzinfo=KST), 10_000),
            submit_order=lambda **_kw: self.fail("must not submit on NO_TRADE"),
            reconcile_order=lambda _id: {},
            cancel_order=lambda _id: {},
            program_and_broker_holdings=lambda _a: ({}, {}, {}),
            now=lambda: datetime(2026, 11, 26, 15, 22, 5, tzinfo=KST),
            sleep=lambda _s: None,
        )
        self.assertEqual("NO_TRADE", run_closing_entry(store, approval.approval_id, runtime_no_trade)["status"])

        runtime_bad_date = replace(
            runtime_no_trade,
            now=lambda: datetime(2026, 12, 3, 15, 22, 5, tzinfo=KST),
        )
        self.assertEqual("DATE_NOT_APPROVED", run_closing_entry(store, approval.approval_id, runtime_bad_date)["reason"])

    def test_live_closing_template_and_cli_build_contract(self):
        template = json.loads((ROOT / "infra/live-closing.yaml").read_text(encoding="utf-8"))
        self.assertEqual("DISABLED", template["Parameters"]["ScheduleState"]["Default"])
        self.assertEqual(100000, template["Parameters"]["MaxOrderAmount"]["MaxValue"])
        self.assertEqual(100000, template["Parameters"]["MaxTotalExposure"]["MaxValue"])
        self.assertEqual(5000, template["Parameters"]["MaxDailyLoss"]["MaxValue"])

        container = template["Resources"]["ClosingLiveTaskDefinition"]["Properties"]["ContainerDefinitions"][0]
        self.assertEqual("65534:65534", container["User"])
        self.assertTrue(container["ReadonlyRootFilesystem"])
        self.assertEqual(["ALL"], container["LinuxParameters"]["Capabilities"]["Drop"])

        statements = template["Resources"]["ClosingLiveTaskRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
        read_s3 = next(s for s in statements if s["Sid"] == "ReadOnlyPaperDecisionAndCalendar")
        self.assertEqual(["s3:GetObject"], read_s3["Action"])
        deny_s3 = next(s for s in statements if s["Sid"] == "NeverWritePaperS3OrTouchPaperLedger")
        self.assertEqual("Deny", deny_s3["Effect"])
        self.assertIn("s3:PutObject", deny_s3["Action"])
        self.assertIn("s3:DeleteObject", deny_s3["Action"])

        schedules = [r for r in template["Resources"].values() if r["Type"] == "AWS::Scheduler::Schedule"]
        self.assertEqual(8, len(schedules))  # 4 independent NAT schedules + entry + reconcile + exit + backstop

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exit_code = cli.main([
                "live-closing-build",
                "--account-alias", "main",
                "--dates", "2026-11-26,2026-11-27,2026-11-30,2026-12-01,2026-12-02",
            ])
        self.assertEqual(0, exit_code)
        built = json.loads(stdout.getvalue())
        self.assertTrue(built["approval_id"].startswith("LCAP-"))
        self.assertEqual("2026-12-02T16:00:00", built["kill_switch_backstop_kst"])


if __name__ == "__main__":
    unittest.main()
