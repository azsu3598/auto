import json
import os
import signal
import unittest
from types import SimpleNamespace
from unittest import mock

from stock_automation import live_cli


class Response:
    def __init__(self, body, cont_yn="N"):
        self.body = body
        self.continuation = SimpleNamespace(cont_yn=cont_yn, next_key="NEXT" if cont_yn == "Y" else None)


class QuoteClient:
    def __init__(self, body):
        self.body = body

    def fetch_page(self, **kwargs):
        return Response(self.body)


class AccountClient:
    def __init__(self, numbers):
        self.numbers = numbers
        self.calls = 0

    def fetch_page(self, **kwargs):
        index = self.calls
        self.calls += 1
        more = "Y" if index + 1 < len(self.numbers) else "N"
        return Response({"return_code": 0, "acctNo": self.numbers[index]}, more)


ACCOUNT_ENV = {
    "KIWOOM_ACCOUNT_NUMBER": "1234-5678",
    "LIVE_ACCOUNT_FINGERPRINT_SALT": "s" * 16,
}


class LiveCliSafetyTests(unittest.TestCase):
    def test_quote_without_broker_time_is_rejected(self):
        client = QuoteClient({"return_code": 0, "cur_prc": "+10000"})
        with self.assertRaisesRegex(RuntimeError, "quote time"):
            live_cli._current_quote(client, "123456")

    def test_quote_time_comes_from_broker_response(self):
        client = QuoteClient({"return_code": 0, "cur_prc": "-10000", "date": "20261007", "tm": "152001"})
        observed_at, price = live_cli._current_quote(client, "123456")
        self.assertEqual(10_000, price)
        self.assertEqual("2026-10-07T15:20:01+09:00", observed_at.isoformat())

    def test_fingerprint_requires_the_broker_token_to_use_exactly_the_configured_account(self):
        with mock.patch.dict(os.environ, ACCOUNT_ENV):
            fingerprint = live_cli._verified_account_fingerprint(AccountClient(["12345678"]), "main")
            self.assertEqual(live_cli._account_fingerprint(), fingerprint)
            with self.assertRaisesRegex(RuntimeError, "broker account"):
                live_cli._verified_account_fingerprint(AccountClient(["87654321"]), "main")
            with self.assertRaisesRegex(RuntimeError, "broker account"):
                live_cli._verified_account_fingerprint(AccountClient(["12345678", "99999999"]), "main")
            with self.assertRaisesRegex(RuntimeError, "broker account"):
                live_cli._verified_account_fingerprint(AccountClient([""]), "main")

    def test_eight_digit_account_matches_the_kiwoom_ten_digit_form_only_as_its_prefix(self):
        with mock.patch.dict(os.environ, ACCOUNT_ENV):
            expected = live_cli._account_fingerprint()
            # ka00001: 8-digit account followed by 2 classification digits.
            for broker in ("1234567811", "1234567831"):
                self.assertEqual(expected, live_cli._verified_account_fingerprint(AccountClient([broker]), "main"))
            for numbers in (["9912345678"], ["1234567811", "1234567831"], ["1234567811", "99999999"],
                            ["123456781"], ["12345678111"]):
                with self.assertRaisesRegex(RuntimeError, "broker account"):
                    live_cli._verified_account_fingerprint(AccountClient(numbers), "main")
        with mock.patch.dict(os.environ, {**ACCOUNT_ENV, "KIWOOM_ACCOUNT_NUMBER": "1234567811"}):
            live_cli._verified_account_fingerprint(AccountClient(["1234567811"]), "main")
            for broker in ("1234567831", "12345678"):
                with self.assertRaisesRegex(RuntimeError, "broker account"):
                    live_cli._verified_account_fingerprint(AccountClient([broker]), "main")
        with mock.patch.dict(os.environ, {**ACCOUNT_ENV, "KIWOOM_ACCOUNT_NUMBER": "1234567"}):
            with self.assertRaisesRegex(RuntimeError, "broker account"):
                live_cli._verified_account_fingerprint(AccountClient(["1234567811"]), "main")

    def test_account_mismatch_reports_only_counts_and_lengths(self):
        cases = {
            ("87654321",): "broker_accounts=1 broker_digits=[8] configured_digits=8 relation=DIFFERENT",
            ("12345678", "99999999"): "broker_accounts=2 broker_digits=[8,8] configured_digits=8 relation=CONFIGURED_IN_LIST",
            ("9912345678",): "broker_accounts=1 broker_digits=[10] configured_digits=8 relation=CONFIGURED_INSIDE_BROKER",
            ("",): "broker_accounts=0 broker_digits=[] configured_digits=8 relation=DIFFERENT",
        }
        with mock.patch.dict(os.environ, ACCOUNT_ENV):
            for numbers, shape in cases.items():
                with self.assertRaises(RuntimeError) as raised:
                    live_cli._verified_account_fingerprint(AccountClient(list(numbers)), "main")
                message = str(raised.exception)
                self.assertIn(shape, message)
                self.assertNotIn("12345678", message)
                self.assertNotIn("8765", message)
        self.assertIn(
            "relation=BROKER_INSIDE_CONFIGURED",
            live_cli._account_mismatch_shape("1234567811", ("12345678",)),
        )


class PlanRunKillSwitchTests(unittest.TestCase):
    """The switch was turned OFF for this run alone; every exit must turn it ON."""

    def test_a_refused_duplicate_leaves_the_switch_to_the_run_that_owns_the_plan(self):
        store, raised = self.run_plan_with(live_cli.PlanAlreadyClaimed("claimed"))
        self.assertIs(live_cli.PlanAlreadyClaimed, raised)
        store.set_kill_switch.assert_not_called()

    def test_real_sigterm_exits_through_the_cleanup_and_later_ones_are_ignored(self):
        previous = signal.signal(signal.SIGTERM, signal.SIG_DFL)
        self.addCleanup(signal.signal, signal.SIGTERM, previous)
        store = mock.Mock()

        def stopped(_args, _store):
            signal.raise_signal(signal.SIGTERM)

        args = SimpleNamespace(confirm="RUN_APPROVED_BROKER_TEST_PLAN", table="t")
        with mock.patch.object(live_cli, "_store", return_value=store), \
                mock.patch.object(live_cli, "_plan_run", stopped):
            with self.assertRaises(SystemExit) as raised:
                live_cli.plan_run(args)
        self.assertEqual(143, raised.exception.code)
        store.set_kill_switch.assert_called_once()
        signal.raise_signal(signal.SIGTERM)  # ignored during cleanup

    def test_exit_is_not_success_when_the_switch_was_not_confirmed_on(self):
        store = mock.Mock()
        store.set_kill_switch.side_effect = ConnectionError()
        args = SimpleNamespace(confirm="RUN_APPROVED_BROKER_TEST_PLAN", table="t")
        with mock.patch.object(live_cli, "_store", return_value=store), \
                mock.patch.object(live_cli, "_plan_run", return_value=0), \
                mock.patch.object(live_cli.signal, "signal"), mock.patch.object(live_cli.time, "sleep"), \
                mock.patch("builtins.print"):
            self.assertEqual(6, live_cli.plan_run(args))

    def run_plan_with(self, failure):
        store = mock.Mock()
        args = SimpleNamespace(confirm="RUN_APPROVED_BROKER_TEST_PLAN", table="t")
        env = {"LIVE_APPROVED_ACCOUNT_ALIAS": "main"}
        with mock.patch.dict(os.environ, env), mock.patch.object(live_cli, "_store", return_value=store), \
                mock.patch.object(live_cli, "_plan_run", side_effect=failure), \
                mock.patch.object(live_cli.signal, "signal"):
            try:
                live_cli.plan_run(args)
            except BaseException as exc:
                return store, type(exc)
        return store, None

    def test_refused_failed_and_stopped_runs_all_turn_the_switch_on(self):
        for failure in (RuntimeError("approved plan was not found"), ConnectionError(), SystemExit(143)):
            with self.subTest(failure=failure):
                store, raised = self.run_plan_with(failure)
                self.assertIs(type(failure), raised)
                self.assertTrue(store.set_kill_switch.call_args.kwargs["active"])
                self.assertEqual("main", store.set_kill_switch.call_args.kwargs["account_alias"])

    def test_sigterm_becomes_a_normal_exit_once(self):
        with mock.patch.object(live_cli.signal, "signal") as handler:
            with self.assertRaises(SystemExit):
                live_cli._exit_on_sigterm(15, None)
        handler.assert_called_once_with(live_cli.signal.SIGTERM, live_cli.signal.SIG_IGN)

    def test_wrong_confirmation_touches_nothing(self):
        with mock.patch.object(live_cli, "_store") as store:
            with self.assertRaises(RuntimeError):
                live_cli.plan_run(SimpleNamespace(confirm="NO", table="t"))
        store.assert_not_called()

    def test_plan_build_prints_the_schedule_values_for_the_stack(self):
        args = SimpleNamespace(account_alias="main", trade_date="2026-11-09", window_start="14:45",
                               cancel_code="111111", cancel_name="A", trade_code="222222", trade_name="B",
                               max_limit_price=10_000, cancel_after_seconds=60)
        with mock.patch("builtins.print") as printed:
            live_cli.plan_build(args)
        output = json.loads(printed.call_args.args[0])
        self.assertEqual("2026-11-09T14:45:00", output["plan_run_at"])
        self.assertEqual("2026-11-09T15:10:00", output["plan_kill_switch_at"])

    def test_supervision_treats_any_account_read_failure_as_unverifiable(self):
        result = SimpleNamespace(kill_switch_activated=True, checked_at=mock.Mock(isoformat=lambda: "t"),
                                 inspected_orders=0, actions=(), holding_mismatches={})
        supervisor = mock.Mock()
        supervisor.return_value.run_once.return_value = result
        args = SimpleNamespace(confirm="SUPERVISE_REAL_ORDERS", account_alias="main", table="t",
                               max_unfilled_seconds=180, exchange="KRX")
        env = {"LIVE_ORDER_ENABLED": "1", "LIVE_APPROVED_ACCOUNT_ALIAS": "main"}
        with mock.patch.dict(os.environ, env), mock.patch.object(live_cli, "_store"), \
                mock.patch.object(live_cli, "_real_clients", return_value=(mock.Mock(), mock.Mock())), \
                mock.patch.object(live_cli, "_verified_account_fingerprint", side_effect=ConnectionError()), \
                mock.patch.object(live_cli, "LiveOrderSupervisor", supervisor):
            self.assertEqual(5, live_cli.supervise(args))
        self.assertEqual("", supervisor.return_value.run_once.call_args.kwargs["observed_account_fingerprint"])

    def test_supervision_cancels_on_the_raw_client_and_reads_on_the_retrying_one(self):
        raw, read = mock.Mock(), mock.Mock()
        result = SimpleNamespace(kill_switch_activated=False, checked_at=mock.Mock(isoformat=lambda: "t"),
                                 inspected_orders=0, actions=(), holding_mismatches={})
        supervisor = mock.Mock()
        supervisor.return_value.run_once.return_value = result
        args = SimpleNamespace(confirm="SUPERVISE_REAL_ORDERS", account_alias="main", table="t",
                               max_unfilled_seconds=180, exchange="KRX")
        env = {"LIVE_ORDER_ENABLED": "1", "LIVE_APPROVED_ACCOUNT_ALIAS": "main"}
        with mock.patch.dict(os.environ, env), mock.patch.object(live_cli, "_store"),                 mock.patch.object(live_cli, "_real_clients", return_value=(raw, read)),                 mock.patch.object(live_cli, "_verified_account_fingerprint", return_value="fp"),                 mock.patch.object(live_cli, "LiveOrderSupervisor", supervisor), mock.patch("builtins.print"):
            live_cli.supervise(args)
        broker = supervisor.call_args.args[0]
        self.assertIs(raw, broker.client)
        self.assertIs(read, broker.read_client)


if __name__ == "__main__":
    unittest.main()
