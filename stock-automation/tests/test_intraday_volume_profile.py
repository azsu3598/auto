from __future__ import annotations

import importlib.util
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from stock_automation.indicators import Bar

KST = timezone(timedelta(hours=9))


def _load_tool():
    path = Path(__file__).resolve().parents[1] / "tools" / "intraday_volume_profile.py"
    spec = importlib.util.spec_from_file_location("intraday_volume_profile", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class IntradayVolumeProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = _load_tool()

    def test_computes_checkpoint_shares_and_closing_auction_weight(self):
        bars = [
            Bar("20261110090500", 100, 100, 100, 100, 300),
            Bar("20261110145000", 100, 100, 100, 100, 500),
            Bar("20261110150000", 100, 100, 100, 100, 50),
            Bar("20261110151000", 100, 100, 100, 100, 50),
            Bar("20261110152000", 100, 100, 100, 100, 40),
            Bar("20261110153000", 100, 100, 100, 100, 60),
        ]
        profiles = self.tool.compute_day_profiles("123456", bars, max_days=20)
        self.assertEqual(1, len(profiles))
        p = profiles[0]
        self.assertEqual(1_000, p.total_volume)
        self.assertAlmostEqual(0.80, p.cumulative_shares["1450"])
        self.assertAlmostEqual(0.85, p.cumulative_shares["1500"])
        self.assertAlmostEqual(0.90, p.cumulative_shares["1510"])
        self.assertAlmostEqual(0.94, p.cumulative_shares["1520"])
        self.assertAlmostEqual(0.06, p.closing_auction_share)

        summary = self.tool.summarize_profiles(profiles, api_calls=1, elapsed_seconds=0.5)
        self.assertAlmostEqual(350 / 390, summary["checkpoints"]["1450"]["linear_390"], places=4)
        self.assertAlmostEqual(350 / 380, summary["checkpoints"]["1450"]["linear_380"], places=4)
        self.assertAlmostEqual(1.0, summary["checkpoints"]["1520"]["linear_380"], places=4)
        self.assertAlmostEqual(0.06, summary["closing_auction_1520_1530"]["mean"], places=4)
        rendered = self.tool.render_markdown(summary)
        self.assertIn("14:50", rendered)
        self.assertIn("15:20~15:30 장마감 단일가 거래량 비중", rendered)

    def test_blocks_execution_during_krx_operating_window(self):
        inside = datetime(2026, 11, 12, 14, 55, tzinfo=KST)
        outside = datetime(2026, 11, 12, 20, 30, tzinfo=KST)
        weekend = datetime(2026, 11, 14, 15, 0, tzinfo=KST)
        self.assertTrue(self.tool.in_blocked_operating_window(inside))
        self.assertFalse(self.tool.in_blocked_operating_window(outside))
        self.assertFalse(self.tool.in_blocked_operating_window(weekend))
        with self.assertRaisesRegex(RuntimeError, "operating window"):
            self.tool.collect_online_profiles(["123456"], base_date="20261112", now=inside)


if __name__ == "__main__":
    unittest.main()
