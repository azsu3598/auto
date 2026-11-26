from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from stock_automation.config import StrategyConfig
from stock_automation.dart import BLOCKING_RISK_FLAGS
from stock_automation.engine import ClosingBetEngine
from stock_automation.medium_term import MediumTermEngine
from stock_automation.ledger import DuplicateDecisionError, JsonlLedger
from stock_automation.models import DecisionType, MarketSnapshot, Quote, Session

KST = timezone(timedelta(hours=9))


def quote(**overrides) -> Quote:
    values = dict(
        code="123456",
        name="테스트",
        observed_at=datetime(2026, 10, 6, 15, 20, tzinfo=KST),
        price=20_000,
        open_price=19_000,
        high_price=20_100,
        low_price=18_900,
        volume=1_800_000,
        trading_value=36_000_000_000,
        previous_volume=1_000_000,
        day_change_pct=5.0,
        ma5=19_400,
        ma20=18_900,
        ma120=17_000,
        five_min_ma20=19_700,
        five_min_ma20_slope=0.4,
        support_price=19_400,
        nxt_eligible=False,
        theme="robot",
        catalyst="confirmed contract",
        catalyst_score=0.8,
        catalyst_verified=True,
        market="KOSPI",
        institution_net=500_000_000,
        program_net=300_000_000,
        best_ask=20_000,
        best_bid=19_990,
        total_ask_size=100_000,
        total_bid_size=90_000,
    )
    values.update(overrides)
    return Quote(**values)


def snapshot(*quotes: Quote, session: Session = Session.KRX_1520, delayed: bool = False):
    return MarketSnapshot(
        captured_at=datetime(2026, 10, 6, 15, 20, 30, tzinfo=KST),
        session=session,
        kospi_change_pct=0.2,
        kosdaq_change_pct=0.5,
        quotes=tuple(quotes),
        source="fixture",
        delayed=delayed,
    )


class ClosingBetEngineTests(unittest.TestCase):
    def test_empty_verified_universe_is_recorded_as_no_trade(self):
        current = datetime(2026, 10, 7, 15, 20, tzinfo=KST)
        snapshot = MarketSnapshot(
            captured_at=current,
            session=Session.KRX_1520,
            kospi_change_pct=0.0,
            kosdaq_change_pct=0.0,
            quotes=(),
            source="KIWOOM_REST",
            delayed=False,
        )
        decision = ClosingBetEngine().evaluate(snapshot, cash=600_000)
        self.assertEqual(DecisionType.NO_TRADE, decision.decision)
        self.assertEqual(("MARKET_DATA_UNAVAILABLE",), decision.reason_codes)
        self.assertIn("시세 자료", decision.notes)

    def test_empty_prior_screen_is_not_reported_as_missing_market_data(self):
        current = datetime(2026, 10, 7, 15, 20, tzinfo=KST)
        empty = MarketSnapshot(
            captured_at=current,
            session=Session.KRX_1520,
            kospi_change_pct=0.0,
            kosdaq_change_pct=0.0,
            quotes=(),
            source="KIWOOM_REST",
            delayed=False,
        )
        decision = ClosingBetEngine().evaluate(
            empty, cash=600_000, prior_screen_empty=True
        )
        self.assertEqual(DecisionType.NO_TRADE, decision.decision)
        self.assertEqual(("NO_QUALIFYING_CANDIDATE",), decision.reason_codes)
        self.assertIn("후보 선별", decision.notes)

    def test_quotes_filtered_out_are_reported_as_no_qualifying_candidate(self):
        decision = ClosingBetEngine().evaluate(
            snapshot(quote(trading_value=1_000_000_000)), cash=600_000
        )
        self.assertEqual(DecisionType.NO_TRADE, decision.decision)
        self.assertEqual(("NO_QUALIFYING_CANDIDATE",), decision.reason_codes)
        self.assertIn("선별·위험 기준", decision.notes)

    def test_selects_one_paper_position_with_bounded_risk(self):
        decision = ClosingBetEngine().evaluate(snapshot(quote()), cash=600_000)
        self.assertEqual(DecisionType.BUY, decision.decision)
        self.assertIsNotNone(decision.position)
        self.assertLessEqual(
            (decision.position.entry_price - decision.position.emergency_stop)
            * decision.position.quantity,
            10_000,
        )
        self.assertLessEqual(decision.position.invested_amount, 240_000)
        self.assertIn("PAPER_EXECUTION_ONLY", decision.reason_codes)

    def test_krx_strategy_evaluates_nxt_eligible_stock_by_default(self):
        decision = ClosingBetEngine().evaluate(
            snapshot(quote(nxt_eligible=True)), cash=600_000
        )
        self.assertEqual(DecisionType.BUY, decision.decision)

    def test_krx_strategy_can_still_exclude_nxt_eligible_stock(self):
        decision = ClosingBetEngine(StrategyConfig(exclude_nxt_eligible_in_krx=True)).evaluate(
            snapshot(quote(nxt_eligible=True)), cash=600_000
        )
        self.assertEqual(DecisionType.NO_TRADE, decision.decision)

    def test_nxt_session_can_be_explicitly_enabled(self):
        q = quote(
            nxt_eligible=True,
            observed_at=datetime(2026, 10, 6, 19, 55, tzinfo=KST),
        )
        snap = MarketSnapshot(
            captured_at=datetime(2026, 10, 6, 19, 55, 30, tzinfo=KST),
            session=Session.NXT_1955,
            kospi_change_pct=0.2,
            kosdaq_change_pct=0.5,
            quotes=(q,),
            source="fixture",
        )
        engine = ClosingBetEngine(StrategyConfig(session=Session.NXT_1955))
        self.assertEqual(DecisionType.BUY, engine.evaluate(snap, cash=600_000).decision)

    def test_rejects_stale_quote(self):
        old = quote(observed_at=datetime(2026, 10, 6, 15, 10, tzinfo=KST))
        decision = ClosingBetEngine().evaluate(snapshot(old), cash=600_000)
        self.assertEqual(DecisionType.NO_TRADE, decision.decision)

    def test_rejection_reasons_name_first_failed_filter_per_code(self):
        engine = ClosingBetEngine(StrategyConfig(exclude_nxt_eligible_in_krx=True))
        snap = snapshot(
            quote(code="000001"),
            quote(code="000002", trading_value=1_000_000_000),
            # An unverified catalyst only lowers the score; it is not a rejection.
            quote(code="000003", catalyst_verified=False),
            quote(code="000004", observed_at=datetime(2026, 10, 6, 15, 10, tzinfo=KST)),
            quote(code="000005", nxt_eligible=True),
            # Fails both volume ratio and RSI; the earlier gate is reported.
            quote(code="000006", volume=500_000, rsi14=86.0),
        )
        self.assertEqual(
            {
                "000002": "LOW_TRADING_VALUE",
                "000004": "STALE_QUOTE",
                "000005": "NXT_ELIGIBLE_EXCLUDED",
                "000006": "LOW_VOLUME_RATIO",
            },
            engine.rejection_reasons(snap),
        )

    def test_rejection_reasons_match_ranking_membership(self):
        engine = ClosingBetEngine()
        snap = snapshot(
            quote(code="000001", theme="a"),
            quote(code="000002", theme="b", rsi14=86.0, vwap=19_700),
        )
        rejected = engine.rejection_reasons(snap)
        ranked = {c.quote.code for c in engine.rank_candidates(snap)}
        self.assertEqual({"000002"}, set(rejected))
        self.assertEqual({"000001"}, ranked)
        self.assertEqual("RSI_OUT_OF_RANGE", rejected["000002"])

    def test_rejection_reasons_fail_closed_on_delayed_snapshot(self):
        with self.assertRaisesRegex(ValueError, "delayed"):
            ClosingBetEngine().rejection_reasons(snapshot(quote(), delayed=True))

    def test_keeps_only_one_candidate_per_theme(self):
        first = quote(code="111111", name="A", theme="battery")
        second = quote(code="222222", name="B", theme="battery", trading_value=30_000_000_000)
        decision = ClosingBetEngine().evaluate(snapshot(first, second), cash=600_000)
        self.assertEqual(1, len(decision.candidates))

    def test_append_only_ledger_rejects_duplicate_schedule(self):
        decision = ClosingBetEngine().evaluate(snapshot(quote()), cash=600_000)
        with tempfile.TemporaryDirectory() as directory:
            ledger = JsonlLedger(Path(directory) / "events.jsonl")
            ledger.append(decision)
            with self.assertRaises(DuplicateDecisionError):
                ledger.append(decision)
            self.assertEqual(1, len(ledger.read_all()))

    def test_delayed_snapshot_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "delayed"):
            ClosingBetEngine().evaluate(snapshot(quote(), delayed=True), cash=600_000)

    def test_overheated_rsi_is_rejected(self):
        decision = ClosingBetEngine().evaluate(
            snapshot(quote(rsi14=86.0, vwap=19_700)), cash=600_000
        )
        self.assertEqual(DecisionType.NO_TRADE, decision.decision)

    def test_catalyst_is_scored_not_required(self):
        engine = ClosingBetEngine()
        verified = engine.rank_candidates(snapshot(quote()))[0]
        unverified = engine.rank_candidates(snapshot(quote(catalyst_verified=False)))[0]
        missing = engine.rank_candidates(snapshot(quote(catalyst="", catalyst_score=0.0)))[0]
        # Verified: 0.8 * 6 + 4; unverified keeps only the theme score; none adds nothing.
        self.assertAlmostEqual(4.0, verified.score - unverified.score)
        self.assertAlmostEqual(4.8, unverified.score - missing.score)
        self.assertIn("CATALYST_CONFIRMED", verified.reasons)
        self.assertNotIn("CATALYST_CONFIRMED", unverified.reasons)
        self.assertIn("CATALYST_UNKNOWN", unverified.risks)
        self.assertIn("CATALYST_UNKNOWN", missing.risks)
        # closing-v0.3.2 caps the daily-ratio fallback at 1.5x, so give the quote the
        # five-minute ratio the Kiwoom path always computes (as in live snapshots).
        decision = engine.evaluate(
            snapshot(quote(catalyst="", catalyst_score=0.0, five_min_volume_ratio=1.8)), cash=600_000
        )
        self.assertEqual(DecisionType.BUY, decision.decision)

    def test_dart_risk_disclosure_blocks_entry(self):
        engine = ClosingBetEngine()
        for flag in sorted(BLOCKING_RISK_FLAGS):
            risky = quote(warnings=(f"DART_{flag}",))
            self.assertEqual("DART_RISK_DISCLOSURE", engine.rejection_reason(snapshot(risky), risky))
            self.assertEqual(DecisionType.NO_TRADE, engine.evaluate(snapshot(risky), cash=600_000).decision)
        # Only blocking DART flags reject; other warnings keep their old meaning.
        for warnings in (("DART_OTHER",), ("AUDIT_RISK",), ("CATALYST_UNKNOWN",)):
            kept = quote(warnings=warnings)
            self.assertIsNone(engine.rejection_reason(snapshot(kept), kept))

    def test_missing_dart_check_blocks_entry(self):
        engine = ClosingBetEngine()
        unchecked = quote(warnings=("DART_NOT_CHECKED",))
        self.assertEqual("DART_NOT_CHECKED", engine.rejection_reason(snapshot(unchecked), unchecked))
        self.assertEqual(
            DecisionType.NO_TRADE, engine.evaluate(snapshot(unchecked), cash=600_000).decision
        )

    def test_closing_bet_blocks_the_same_risks_as_medium_term(self):
        self.assertEqual(set(BLOCKING_RISK_FLAGS), MediumTermEngine.BLOCKING_RISKS)

    def test_score_is_normalized_to_one_hundred(self):
        strong = quote(
            rsi14=64.0,
            vwap=19_600,
            five_min_volume_ratio=3.0,
            last_hour_return_pct=2.0,
            higher_lows=True,
            breakout_level=19_850,
            breakout_holds=True,
            recent_resistance=19_850,
        )
        candidate = ClosingBetEngine().rank_candidates(snapshot(strong))[0]
        self.assertGreaterEqual(candidate.score, 0.0)
        self.assertLessEqual(candidate.score, 100.0)

    def test_breakout_hold_receives_higher_chart_score(self):
        breakout = quote(
            code="111111",
            name="돌파",
            theme="robot",
            rsi14=64.0,
            vwap=19_600,
            five_min_volume_ratio=1.8,
            last_hour_return_pct=1.2,
            higher_lows=True,
            breakout_level=19_850,
            breakout_holds=True,
            recent_resistance=19_850,
        )
        plain = quote(
            code="222222",
            name="평범",
            theme="battery",
            rsi14=64.0,
            vwap=19_600,
            five_min_volume_ratio=1.1,
            last_hour_return_pct=0.1,
            higher_lows=False,
            breakout_level=20_300,
            breakout_holds=False,
            recent_resistance=20_200,
        )
        decision = ClosingBetEngine().evaluate(snapshot(plain, breakout), cash=600_000)
        self.assertEqual("111111", decision.candidates[0].quote.code)

    def test_market_specific_crash_rejects_only_exposed_market(self):
        kosdaq_quote = quote(market="KOSDAQ")
        kospi_quote = quote(code="222222", name="코스피", theme="battery", market="KOSPI")
        snap = MarketSnapshot(
            captured_at=datetime(2026, 10, 6, 15, 20, 30, tzinfo=KST),
            session=Session.KRX_1520,
            kospi_change_pct=0.2,
            kosdaq_change_pct=-3.2,
            quotes=(kosdaq_quote, kospi_quote),
            source="fixture",
        )
        ranked = ClosingBetEngine().rank_candidates(snap)
        self.assertEqual(["222222"], [candidate.quote.code for candidate in ranked])

    def test_weak_market_reduces_score_and_records_risk(self):
        normal = ClosingBetEngine().rank_candidates(snapshot(quote()))[0]
        weak_snapshot = MarketSnapshot(
            captured_at=datetime(2026, 10, 6, 15, 20, 30, tzinfo=KST),
            session=Session.KRX_1520,
            kospi_change_pct=-2.0,
            kosdaq_change_pct=0.5,
            quotes=(quote(),),
            source="fixture",
        )
        weak = ClosingBetEngine().rank_candidates(weak_snapshot)[0]
        self.assertLess(weak.score, normal.score)
        self.assertIn("MARKET_WEAKNESS", weak.risks)


class VolumeRatioV031Tests(unittest.TestCase):
    """closing-v0.3.1: partial-day volume against the time-scaled 20-day mean."""

    def test_without_average_keeps_previous_day_ratio(self):
        q = quote(volume=1_800_000, previous_volume=1_000_000)
        self.assertAlmostEqual(1.8, q.volume_ratio)

    def test_average_is_scaled_by_elapsed_session_time(self):
        q = quote(
            observed_at=datetime(2026, 10, 6, 14, 50, tzinfo=KST),
            volume=900_000,
            previous_volume=3_000_000,
            average_volume20=1_000_000,
        )
        # 14:50 is 350 of 390 regular-session minutes.
        self.assertAlmostEqual(900_000 / (1_000_000 * 350 / 390), q.volume_ratio)

    def test_big_previous_day_no_longer_rejects_a_normal_active_day(self):
        engine = ClosingBetEngine()
        old_way = quote(volume=1_800_000, previous_volume=3_000_000)
        new_way = quote(volume=1_800_000, previous_volume=3_000_000, average_volume20=1_200_000)
        self.assertEqual("LOW_VOLUME_RATIO", engine.rejection_reason(snapshot(old_way), old_way))
        self.assertIsNone(engine.rejection_reason(snapshot(new_way), new_way))

    def test_below_normal_volume_is_still_rejected(self):
        engine = ClosingBetEngine()
        q = quote(volume=800_000, previous_volume=500_000, average_volume20=1_000_000)
        self.assertEqual("LOW_VOLUME_RATIO", engine.rejection_reason(snapshot(q), q))

    def test_elapsed_fraction_is_clamped(self):
        from stock_automation.models import session_elapsed_fraction

        self.assertEqual(0.05, session_elapsed_fraction(datetime(2026, 10, 6, 8, 30, tzinfo=KST)))
        self.assertEqual(1.0, session_elapsed_fraction(datetime(2026, 10, 6, 19, 55, tzinfo=KST)))

    def test_elapsed_fraction_uses_kst_for_utc_timestamps(self):
        from stock_automation.models import session_elapsed_fraction

        # 05:50 UTC is 14:50 KST.
        utc = datetime(2026, 10, 6, 5, 50, tzinfo=timezone.utc)
        self.assertAlmostEqual(350 / 390, session_elapsed_fraction(utc))

    def test_rule_version_is_bumped(self):
        self.assertEqual("closing-v0.3.2", StrategyConfig().rule_version)


class CostAwareSizingAndGapLossV032Tests(unittest.TestCase):
    """closing-v0.3.2: round-trip cost deduction in sizing and gap-loss display."""

    def test_zero_cost_matches_legacy_build_position_plan(self):
        from stock_automation.risk import build_position_plan

        for price, support in ((2_000, 1_950), (5_000, 4_875), (20_000, 19_400), (50_000, 48_750)):
            with self.subTest(price=price):
                plan = build_position_plan(
                    cash=200_000,
                    entry_price=price,
                    support_price=support,
                    max_allocation_pct=0.40,
                    max_loss=3_300,
                )
                explicit_zero = build_position_plan(
                    cash=200_000,
                    entry_price=price,
                    support_price=support,
                    max_allocation_pct=0.40,
                    max_loss=3_300,
                    buy_cost_bps=0.0,
                    sell_cost_bps=0.0,
                )
                self.assertEqual(plan, explicit_zero)
                hard_risk = price - plan.emergency_stop
                self.assertEqual(min(80_000 // price, 3_300 // hard_risk), plan.quantity)
                self.assertEqual(hard_risk * plan.quantity, plan.risk_amount)

    def test_cost_rates_keep_risk_within_budget_and_never_increase_quantity(self):
        from math import ceil
        from stock_automation.risk import build_position_plan

        boundary_prices = (
            1_999, 2_000, 2_005,
            4_995, 5_000, 5_010,
            10_000,
            19_990, 20_000, 20_050,
            30_000,
            49_950, 50_000, 50_100,
        )
        for price in boundary_prices:
            support = int(price * 0.975)
            with self.subTest(price=price):
                zero_plan = build_position_plan(
                    cash=200_000,
                    entry_price=price,
                    support_price=support,
                    max_allocation_pct=0.40,
                    max_loss=3_300,
                )
                cost_plan = build_position_plan(
                    cash=200_000,
                    entry_price=price,
                    support_price=support,
                    max_allocation_pct=0.40,
                    max_loss=3_300,
                    buy_cost_bps=1.5,
                    sell_cost_bps=21.5,
                )
                self.assertIsNotNone(zero_plan)
                self.assertIsNotNone(cost_plan)
                self.assertLessEqual(cost_plan.quantity, zero_plan.quantity)
                self.assertLessEqual(cost_plan.risk_amount, 3_300)
                per_share_cost = (
                    ceil(price * 1.5 / 10_000) + ceil(cost_plan.emergency_stop * 21.5 / 10_000)
                )
                expected_risk = ((price - cost_plan.emergency_stop) + per_share_cost) * cost_plan.quantity
                self.assertEqual(expected_risk, cost_plan.risk_amount)

    def test_cost_reduces_quantity_when_zero_cost_would_exceed_budget_after_fees(self):
        # At 5,000 KRW: price risk = 225 (14 shares = 3,150 without costs, but +12 KRW/share
        # cost would be 14 * 237 = 3,318 > 3,300). Cost-aware sizing reduces to 13 shares (3,081).
        q = quote(
            price=5_000,
            open_price=4_800,
            high_price=5_050,
            low_price=4_750,
            ma5=4_850,
            ma20=4_700,
            ma120=4_500,
            five_min_ma20=4_920,
            support_price=4_875,
            best_ask=5_000,
            best_bid=4_995,
        )
        zero_cfg = StrategyConfig(buy_fee_bps=0.0, sell_fee_bps=0.0, sell_tax_bps=0.0)
        zero_dec = ClosingBetEngine(zero_cfg).evaluate(snapshot(q), cash=200_000)
        cost_dec = ClosingBetEngine().evaluate(snapshot(q), cash=200_000)
        self.assertEqual(14, zero_dec.position.quantity)
        self.assertEqual(13, cost_dec.position.quantity)

    def test_cost_pushing_single_share_over_max_loss_returns_position_size_zero(self):
        # At 72,000 KRW: emergency_stop = 68,800, price risk = 3,200 <= 3,300,
        # but per-share cost = ceil(10.8) + ceil(147.92) = 11 + 148 = 159 -> total 3,359 > 3,300.
        q = quote(
            price=72_000,
            open_price=70_000,
            high_price=72_500,
            low_price=69_500,
            ma5=70_000,
            ma20=68_000,
            ma120=65_000,
            five_min_ma20=71_000,
            support_price=70_200,
            best_ask=72_000,
            best_bid=71_900,
        )
        decision = ClosingBetEngine().evaluate(snapshot(q), cash=200_000)
        self.assertEqual(DecisionType.NO_TRADE, decision.decision)
        self.assertEqual(("POSITION_SIZE_ZERO",), decision.reason_codes)

    def test_gap_losses_match_formula_and_appear_in_decision_dict(self):
        from math import ceil

        decision = ClosingBetEngine().evaluate(snapshot(quote()), cash=200_000)
        self.assertEqual(DecisionType.BUY, decision.decision)
        p = decision.position
        invested = p.quantity * p.entry_price
        expected_5 = (
            ceil(invested * 0.05)
            + ceil(invested * 1.5 / 10_000)
            + ceil(invested * 0.95 * 21.5 / 10_000)
        )
        expected_10 = (
            ceil(invested * 0.10)
            + ceil(invested * 1.5 / 10_000)
            + ceil(invested * 0.90 * 21.5 / 10_000)
        )
        self.assertEqual(expected_5, decision.gap_loss_5pct)
        self.assertEqual(expected_10, decision.gap_loss_10pct)
        self.assertEqual(expected_5, p.gap_loss_5pct)
        self.assertEqual(expected_10, p.gap_loss_10pct)
        payload = decision.to_dict()
        self.assertEqual(expected_5, payload["gap_loss_5pct"])
        self.assertEqual(expected_10, payload["gap_loss_10pct"])

    def test_legacy_position_and_snapshot_records_load_without_new_fields(self):
        from stock_automation.io import snapshot_from_dict
        from stock_automation.models import Position, StopMode

        legacy_pos = {
            "position_id": "POS-LEGACY",
            "strategy": "CLOSING_BET",
            "session": Session.KRX_1520,
            "code": "123456",
            "name": "구형포지션",
            "entry_at": datetime(2026, 10, 6, 15, 20, tzinfo=KST),
            "entry_price": 20_000,
            "quantity": 3,
            "invested_amount": 60_000,
            "stop_mode": StopMode.FIVE_MIN_CONFIRMED,
            "stop_price": 19_400,
            "emergency_stop": 19_100,
            "target1": 20_900,
            "target2": 21_500,
            "status": "OPEN",
        }
        loaded_pos = Position(**legacy_pos)
        self.assertIsNone(loaded_pos.gap_loss_5pct)
        self.assertIsNone(loaded_pos.gap_loss_10pct)

        raw_snap = json.loads(
            Path(__file__).resolve().parents[1].joinpath("examples/krx_snapshot.json").read_text(encoding="utf-8")
        )
        loaded_snap = snapshot_from_dict(raw_snap)
        self.assertGreater(len(loaded_snap.quotes), 0)
        self.assertIsNone(loaded_snap.quotes[0].average_volume20)

    def test_ma5_distance_up_to_11pct_and_consolidating_after_breakout_still_qualify(self):
        engine = ClosingBetEngine()
        # 10.5% above MA5 is allowed under the 11.0% cap; 11.5% is rejected.
        allowed = quote(price=22_100, high_price=22_300, low_price=20_500, ma5=20_000.0, support_price=21_600)
        rejected = quote(price=22_300, high_price=22_500, low_price=20_500, ma5=20_000.0, support_price=21_600)
        self.assertIsNone(engine.rejection_reason(snapshot(allowed), allowed))
        self.assertEqual("EXTENDED_FROM_MA5", engine.rejection_reason(snapshot(rejected), rejected))

        # Quiet late-session consolidation (five_min_volume_ratio=0.35) after strong session
        # volume (volume_ratio >= 2.0) and +6% last-hour return earns partial points instead of 0.
        consolidating = quote(
            five_min_volume_ratio=0.35,
            last_hour_return_pct=6.0,
            catalyst="",
            catalyst_score=0.0,
            catalyst_verified=False,
        )
        baseline = quote(
            volume=1_000_000,
            previous_volume=900_000,
            average_volume20=900_000,
            five_min_volume_ratio=0.35,
            last_hour_return_pct=9.0,
            catalyst="",
            catalyst_score=0.0,
            catalyst_verified=False,
        )
        scored = {c.quote.code: c.score for c in engine.rank_candidates(snapshot(
            consolidating,
            replace(baseline, code="654321", name="비교종목", theme="other"),
        ))}
        self.assertGreater(scored["123456"], scored["654321"] + 4.0)


if __name__ == "__main__":
    unittest.main()
