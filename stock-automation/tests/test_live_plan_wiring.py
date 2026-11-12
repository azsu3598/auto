"""plan_run through the real broker, store and supervisor on a fake Kiwoom and table."""
import hashlib
import io
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime as RealDatetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from stock_automation import live_cli
from stock_automation.live_execution import AccountGuard, DynamoLiveOrderStore
from stock_automation.live_plan import BrokerTestPlan, LivePlanStore
from stock_automation.providers.reliable import KiwoomRetryPolicy, ReliableKiwoomClient
from test_live_execution import ConditionalFailure, FakeDdb

KST = timezone(timedelta(hours=9))
START = RealDatetime(2026, 11, 10, 14, 45, 1, tzinfo=KST)
ORDER_APIS = {"kt10000", "kt10001", "kt10003"}
SALT = "s" * 16
FINGERPRINT = hashlib.sha256((SALT + "|12345678").encode()).hexdigest()
ENV = {
    "LIVE_ORDER_ENABLED": "1", "KIWOOM_MODE": "real", "LIVE_APPROVED_ACCOUNT_ALIAS": "main",
    "KIWOOM_ACCOUNT_NUMBER": "12345678", "LIVE_ACCOUNT_FINGERPRINT_SALT": SALT,
    "LIVE_APPROVED_ACCOUNT_FINGERPRINT": FINGERPRINT,
}


class Clock:
    now = START


class FrozenDatetime(RealDatetime):
    @classmethod
    def now(cls, tz=None):
        return Clock.now


class Table(FakeDdb):
    def update_item(self, **kwargs):
        key = kwargs["Key"]["pk"]["S"]
        if not key.startswith("LIVE_PLAN#"):
            return super().update_item(**kwargs)
        item = self.items[key]
        values = kwargs["ExpressionAttributeValues"]
        if item["status"] != values.get(":approved", values.get(":running")):
            raise ConditionalFailure()
        if ":approved" in values:
            item["status"] = values[":running"]
        elif ":status" in values:
            item["status"] = values[":status"]
        if ":detail" in values:
            item["detail"] = values[":detail"]


class Response:
    def __init__(self, body):
        self.body = body
        self.continuation = SimpleNamespace(cont_yn="N", next_key=None)


class Kiwoom:
    def __init__(self, *, fills=("222222",), confirm_cancel=True, short_numbers=False, fail=None):
        self.fills = set(fills)
        self.confirm_cancel = confirm_cancel
        self.short_numbers = short_numbers
        self.fail = fail  # (api id, first failing call number, exception)
        self.rows = []
        self.held = {}
        self.calls = []
        self.number = 1000

    def fetch_page(self, *, api_id, path, body, cont_yn=None, next_key=None):
        Clock.now += timedelta(seconds=0.3)
        self.calls.append(api_id)
        if self.fail and api_id == self.fail[0] and self.calls.count(api_id) >= self.fail[1]:
            raise self.fail[2]
        if api_id == "ka00001":
            return Response({"return_code": 0, "acctNo": "1234567811"})
        if api_id == "ka10007":
            return Response({"return_code": 0, "cur_prc": "+3000", "date": Clock.now.strftime("%Y%m%d"),
                             "tm": Clock.now.strftime("%H%M%S")})
        if api_id == "kt00001":
            return Response({"return_code": 0, "ord_alow_amt": "000000000100000"})
        if api_id == "ka10074":
            return Response({"return_code": 0, "rlzt_pl": "0"})
        if api_id == "kt00018":
            return Response({"return_code": 0, "acnt_evlt_remn_indv_tot": [
                {"stk_cd": "A" + code, "rmnd_qty": str(quantity), "trde_able_qty": str(quantity),
                 "evlt_amt": str(quantity * 3000)}
                for code, quantity in self.held.items() if quantity]})
        if api_id == "kt00007":
            return Response({"return_code": 0, "acnt_ord_cntr_prps_dtl": [dict(row) for row in self.rows]})
        self.number += 1
        number = "%07d" % self.number
        if api_id in ("kt10000", "kt10001"):
            filled = body["stk_cd"] in self.fills
            self.rows.append({
                "ord_no": number, "stk_cd": "A" + body["stk_cd"], "ord_qty": "1", "ori_ord": "0000000",
                "cntr_qty": "1" if filled else "0", "ord_remnq": "0" if filled else "1",
                "acpt_tp": "접수", "io_tp_nm": "현금매수", "cntr_uv": "0", "mdfy_cncl": "",
            })
            if filled:
                change = 1 if api_id == "kt10000" else -1
                self.held[body["stk_cd"]] = self.held.get(body["stk_cd"], 0) + change
            return Response({"return_code": 0, "ord_no": number[-5:] if self.short_numbers else number,
                             "dmst_stex_tp": "KRX"})
        original = next(row for row in self.rows if row["ord_no"] == body["orig_ord_no"])
        original["ord_remnq"] = "0"
        self.rows.append({
            "ord_no": number, "stk_cd": original["stk_cd"], "ord_qty": "1", "cntr_qty": "0", "ord_remnq": "0",
            "cnfm_qty": "1" if self.confirm_cancel else "0", "acpt_tp": "확인", "io_tp_nm": "매수취소",
            "ori_ord": original["ord_no"], "mdfy_cncl": "취소확인",
        })
        return Response({"return_code": 0, "ord_no": number, "base_orig_ord_no": original["ord_no"],
                         "cncl_qty": "000000000001"})

    def open_orders(self):
        cancelled = {row["ori_ord"] for row in self.rows if row.get("mdfy_cncl")}
        return [row["ord_no"] for row in self.rows
                if row["ord_remnq"] != "0" and row["ord_no"] not in cancelled]


class OrdersOnly:
    """The raw client: anything but an order or a cancellation is a wiring mistake."""

    def __init__(self, kiwoom):
        self.kiwoom = kiwoom

    def fetch_page(self, *, api_id, **kwargs):
        if api_id not in ORDER_APIS:
            raise AssertionError(f"{api_id} must go through the read client")
        return self.kiwoom.fetch_page(api_id=api_id, **kwargs)


class Result:
    pass


def run(kiwoom, *, start=START, cancel_after=60, kill_switch_off=True):
    Clock.now = start
    table = Table()
    store = DynamoLiveOrderStore(table, "live")
    approved_at = RealDatetime(2026, 11, 9, 21, tzinfo=KST)
    plan = BrokerTestPlan("main", "2026-11-10", "14:45", "111111", "a", "222222", "b", 5000, cancel_after)
    LivePlanStore(table, "live").approve(plan, approved_at=approved_at)
    store.initialize_account_guard(AccountGuard("main", FINGERPRINT, {}, approved_at))
    if kill_switch_off:
        store.set_kill_switch(account_alias="main", active=False, updated_at=Clock.now)
    read = ReliableKiwoomClient(kiwoom, KiwoomRetryPolicy(min_interval_seconds=0, max_attempts=1))

    def advance(seconds):
        Clock.now += timedelta(seconds=seconds)

    result = Result()
    result.code = result.error = None
    out = io.StringIO()
    args = SimpleNamespace(plan_id=plan.plan_id, confirm="RUN_APPROVED_BROKER_TEST_PLAN", table=None)
    with patch.dict(os.environ, ENV), patch.object(live_cli, "_store", return_value=store), \
            patch.object(live_cli, "_real_clients", return_value=(OrdersOnly(kiwoom), read)), \
            patch.object(live_cli, "datetime", FrozenDatetime), patch("time.sleep", advance), \
            patch.object(live_cli.signal, "signal"), redirect_stdout(out):
        try:
            result.code = live_cli.plan_run(args)
        except Exception as exc:
            result.error = exc
    item = table.items["LIVE_PLAN#" + plan.plan_id]
    result.status = item["status"]["S"]
    result.detail = item.get("detail", {}).get("S", "")
    result.states = [item["status"]["S"] for key, item in table.items.items() if key.startswith("LIVE_ORDER#")]
    result.kill_on = store.kill_switch_active(account_alias="main")
    result.log = out.getvalue()
    return result


class PlanRunWiringTests(unittest.TestCase):
    def test_full_plan_uses_each_client_for_its_own_calls(self):
        kiwoom = Kiwoom()
        result = run(kiwoom)
        self.assertEqual(0, result.code)
        self.assertEqual(("COMPLETED", ["CANCELLED", "FILLED", "FILLED"]), (result.status, result.states))
        self.assertTrue(result.kill_on)
        self.assertEqual((2, 1, 1), tuple(kiwoom.calls.count(api) for api in ("kt10000", "kt10001", "kt10003")))
        self.assertEqual({"222222": 0}, kiwoom.held)
        self.assertIn('"status": "COMPLETED"', result.log)

    def test_short_order_numbers_from_the_order_response_still_match(self):
        kiwoom = Kiwoom(short_numbers=True)
        result = run(kiwoom)
        self.assertEqual("COMPLETED", result.status)

    def test_unfilled_buy_is_cancelled_at_every_allowed_wait(self):
        for seconds in (30, 60, 180):
            with self.subTest(seconds=seconds):
                kiwoom = Kiwoom(fills=())
                result = run(kiwoom, cancel_after=seconds)
                self.assertEqual(("FAILED", 6), (result.status, result.code))
                self.assertEqual(2, kiwoom.calls.count("kt10003"))
                self.assertEqual([], kiwoom.open_orders())
                self.assertTrue(result.kill_on)

    def test_account_read_failure_during_supervision_still_cancels(self):
        for failure in (ConnectionError("down"), TimeoutError("slow")):
            with self.subTest(failure=failure):
                kiwoom = Kiwoom(fail=("ka00001", 2, failure))
                result = run(kiwoom)
                self.assertEqual("FAILED", result.status)
                self.assertEqual(1, kiwoom.calls.count("kt10003"))
                self.assertEqual([], kiwoom.open_orders())
                self.assertTrue(result.kill_on)

    def test_unconfirmed_cancellation_stops_before_any_second_order(self):
        kiwoom = Kiwoom(confirm_cancel=False)
        result = run(kiwoom)
        self.assertEqual(("FAILED", ["CANCEL_ACKNOWLEDGED"]), (result.status, result.states))
        self.assertEqual(1, kiwoom.calls.count("kt10000"))
        self.assertEqual(0, kiwoom.calls.count("kt10001"))

    def test_status_read_failure_lists_the_open_order_as_evidence(self):
        kiwoom = Kiwoom(fail=("kt00007", 1, ConnectionError("down")))
        result = run(kiwoom)
        self.assertEqual("FAILED", result.status)
        self.assertTrue(result.kill_on)
        self.assertEqual(["0001001"], kiwoom.open_orders())
        self.assertIn("0001001", result.detail)

    def test_refusal_before_the_plan_starts_turns_the_switch_on(self):
        late = RealDatetime(2026, 11, 10, 15, 6, tzinfo=KST)
        kiwoom = Kiwoom()
        result = run(kiwoom, start=late)
        self.assertEqual("APPROVED", result.status)
        self.assertTrue(result.kill_on)
        self.assertEqual([], [api for api in kiwoom.calls if api in ORDER_APIS])


if __name__ == "__main__":
    unittest.main()
