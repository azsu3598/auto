"""Read-only intraday cumulative volume profile analyzer (closing-v0.3.1+ follow-up).

Computes cumulative volume shares at 14:50, 15:00, 15:10, and 15:20 KST as well
as the 15:20-15:30 closing-auction share across historical 5-minute bars, and
compares empirical distributions (mean, median, p25, p75) against linear session
fractions under both 390-minute (09:00-15:30) and 380-minute (09:00-15:20)
denominators.

Safety boundaries:
- Strictly read-only: no order endpoints, no real-account secrets, no AWS writes.
- Refuses to run online during the KRX closing-bet evaluation window (14:40-15:30 KST).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from statistics import mean, median
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from stock_automation.indicators import Bar  # noqa: E402
from stock_automation.io import snapshot_from_dict  # noqa: E402
from stock_automation.providers.kiwoom import KiwoomSnapshotBuilder  # noqa: E402

KST = timezone(timedelta(hours=9))
CHECKPOINTS = ("1450", "1500", "1510", "1520")
CHECKPOINT_MINUTES = {
    "1450": 350,
    "1500": 360,
    "1510": 370,
    "1520": 380,
}


@dataclass(frozen=True, slots=True)
class DayVolumeProfile:
    code: str
    trade_date: str
    total_volume: int
    cumulative_shares: dict[str, float]
    closing_auction_share: float


def in_blocked_operating_window(now: datetime) -> bool:
    """Return True during 14:40-15:30 KST on weekdays so live paper scans are undisturbed."""
    kst = now.astimezone(KST)
    if kst.weekday() >= 5:
        return False
    current_time = kst.time()
    return dt_time(14, 40) <= current_time <= dt_time(15, 30)


def linear_expectations() -> dict[str, dict[str, float]]:
    return {
        cp: {
            "minutes_from_0900": float(minutes),
            "linear_390": round(minutes / 390.0, 4),
            "linear_380": round(min(1.0, minutes / 380.0), 4),
        }
        for cp, minutes in CHECKPOINT_MINUTES.items()
    }


def extract_codes_from_snapshots(paths: Iterable[Path], *, limit: int = 30) -> list[str]:
    codes: list[str] = []
    seen: set[str] = set()
    for path in paths:
        raw = json.loads(path.read_text(encoding="utf-8"))
        snap = snapshot_from_dict(raw)
        for q in snap.quotes:
            if q.code not in seen:
                seen.add(q.code)
                codes.append(q.code)
                if len(codes) >= limit:
                    return codes
    return codes


def compute_day_profiles(
    code: str,
    bars: Iterable[Bar],
    *,
    max_days: int = 20,
) -> list[DayVolumeProfile]:
    by_day: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for bar in bars:
        ts = str(bar.timestamp).strip()
        if len(ts) < 12 or not ts[:12].isdigit() or bar.volume < 0:
            continue
        day = ts[:8]
        hhmm = ts[8:12]
        if "0900" <= hhmm <= "1530":
            by_day[day].append((hhmm, int(bar.volume)))

    profiles: list[DayVolumeProfile] = []
    for day in sorted(by_day.keys(), reverse=True)[:max_days]:
        intraday = by_day[day]
        total = sum(vol for _, vol in intraday)
        if total <= 0:
            continue
        shares: dict[str, float] = {}
        for cp in CHECKPOINTS:
            cum = sum(vol for hhmm, vol in intraday if hhmm <= cp)
            shares[cp] = cum / total
        auction_vol = sum(vol for hhmm, vol in intraday if "1520" < hhmm <= "1530")
        profiles.append(
            DayVolumeProfile(
                code=code,
                trade_date=day,
                total_volume=total,
                cumulative_shares=shares,
                closing_auction_share=auction_vol / total,
            )
        )
    return sorted(profiles, key=lambda item: item.trade_date)


def _quantile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * q
    low = int(pos)
    high = min(len(sorted_values) - 1, low + 1)
    weight = pos - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight


def summarize_profiles(
    profiles: Iterable[DayVolumeProfile],
    *,
    api_calls: int = 0,
    elapsed_seconds: float = 0.0,
) -> dict[str, Any]:
    rows = list(profiles)
    linear = linear_expectations()
    checkpoints_summary: dict[str, Any] = {}
    for cp in CHECKPOINTS:
        vals = sorted(row.cumulative_shares[cp] for row in rows if cp in row.cumulative_shares)
        avg = round(mean(vals), 4) if vals else 0.0
        med = round(median(vals), 4) if vals else 0.0
        p25 = round(_quantile(vals, 0.25), 4) if vals else 0.0
        p75 = round(_quantile(vals, 0.75), 4) if vals else 0.0
        checkpoints_summary[cp] = {
            "count": len(vals),
            "mean": avg,
            "median": med,
            "p25": p25,
            "p75": p75,
            "linear_390": linear[cp]["linear_390"],
            "linear_380": linear[cp]["linear_380"],
            "diff_mean_vs_390": round(avg - linear[cp]["linear_390"], 4) if vals else 0.0,
            "diff_mean_vs_380": round(avg - linear[cp]["linear_380"], 4) if vals else 0.0,
        }
    auction_vals = sorted(row.closing_auction_share for row in rows)
    return {
        "sample_days": len(rows),
        "stock_count": len({row.code for row in rows}),
        "api_calls": api_calls,
        "elapsed_seconds": round(elapsed_seconds, 2),
        "checkpoints": checkpoints_summary,
        "closing_auction_1520_1530": {
            "count": len(auction_vals),
            "mean": round(mean(auction_vals), 4) if auction_vals else 0.0,
            "median": round(median(auction_vals), 4) if auction_vals else 0.0,
            "p25": round(_quantile(auction_vals, 0.25), 4) if auction_vals else 0.0,
            "p75": round(_quantile(auction_vals, 0.75), 4) if auction_vals else 0.0,
        },
    }


def render_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "## 시간대별 누적 거래량 비율 요약",
        "",
        f"- 분석 종목 수: {summary['stock_count']}개",
        f"- 종목·일자 표본 수: {summary['sample_days']}건",
        f"- 키움 API 호출 수: {summary['api_calls']}회 (소요 시간 {summary['elapsed_seconds']:.2f}초)",
        "",
        "| 시각 | 선형(390분) | 선형(380분) | 실측 평균 | 실측 중앙값 | 실측 P25 | 실측 P75 | 평균 − 선형(390분) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    labels = {"1450": "14:50", "1500": "15:00", "1510": "15:10", "1520": "15:20"}
    for cp in CHECKPOINTS:
        row = summary["checkpoints"][cp]
        lines.append(
            f"| {labels[cp]} | {row['linear_390']:.4f} | {row['linear_380']:.4f} | "
            f"{row['mean']:.4f} | {row['median']:.4f} | {row['p25']:.4f} | {row['p75']:.4f} | "
            f"{row['diff_mean_vs_390']:+.4f} |"
        )
    auc = summary["closing_auction_1520_1530"]
    lines.extend([
        "",
        "### 15:20~15:30 장마감 단일가 거래량 비중",
        "",
        f"- 평균: `{auc['mean']:.4f}` ({auc['mean'] * 100:.2f}%)",
        f"- 중앙값: `{auc['median']:.4f}` ({auc['median'] * 100:.2f}%)",
        f"- 분위수(P25 ~ P75): `{auc['p25']:.4f}` ~ `{auc['p75']:.4f}`",
    ])
    return "\n".join(lines)


def collect_online_profiles(
    codes: list[str],
    *,
    base_date: str,
    max_days: int = 20,
    max_pages_per_code: int = 18,
    now: datetime | None = None,
    client: Any = None,
) -> tuple[list[DayVolumeProfile], int, float]:
    current = now or datetime.now(KST)
    if in_blocked_operating_window(current):
        raise RuntimeError("refusing to run during KRX operating window (14:40-15:30 KST)")
    if os.getenv("LIVE_ORDER_ENABLED", "0") == "1":
        raise RuntimeError("LIVE_ORDER_ENABLED must not be active for read-only analysis")
    mode = os.getenv("KIWOOM_MODE", "demo").strip().lower()
    if mode not in {"demo", "mock"}:
        raise RuntimeError("only demo/mock Kiwoom mode is permitted for volume profile collection")

    started = time.monotonic()
    api_calls = 0
    if client is None:
        from kiwoom import get_client
        from stock_automation.providers.reliable import KiwoomRetryPolicy, ReliableKiwoomClient

        client = ReliableKiwoomClient(
            get_client(mode=mode, timeout_seconds=20),
            KiwoomRetryPolicy(min_interval_seconds=0.30, per_api_min_interval_seconds=1.0, max_attempts=3),
        )

    builder = KiwoomSnapshotBuilder(client)
    all_profiles: list[DayVolumeProfile] = []
    for code in codes:
        bars = builder.historical_five_minute_bars(
            code=code,
            base_date=base_date,
            exchange="KRX",
            max_pages=max_pages_per_code,
        )
        api_calls += max_pages_per_code
        all_profiles.extend(compute_day_profiles(code, bars, max_days=max_days))
    return all_profiles, api_calls, time.monotonic() - started


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", action="append", default=[], type=Path, help="snapshot JSON to extract stock codes")
    parser.add_argument("--code", action="append", default=[], help="explicit 6-digit stock code (repeatable)")
    parser.add_argument("--bars-json", type=Path, help="offline JSON file mapping code -> list of 5m bars")
    parser.add_argument("--base-date", default=datetime.now(KST).strftime("%Y%m%d"), help="base date YYYYMMDD")
    parser.add_argument("--max-days", type=int, default=20, help="trading days per stock (default: 20)")
    parser.add_argument("--limit-codes", type=int, default=20, help="maximum stock codes to query")
    parser.add_argument("--json", action="store_true", help="output JSON instead of Markdown")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if args.bars_json:
        raw = json.loads(args.bars_json.read_text(encoding="utf-8"))
        profiles: list[DayVolumeProfile] = []
        for code, rows in raw.items():
            bars = [
                Bar(
                    timestamp=str(item["timestamp"]),
                    open=int(item.get("open", 1)),
                    high=int(item.get("high", 1)),
                    low=int(item.get("low", 1)),
                    close=int(item.get("close", 1)),
                    volume=int(item["volume"]),
                )
                for item in rows
            ]
            profiles.extend(compute_day_profiles(code, bars, max_days=args.max_days))
        summary = summarize_profiles(profiles, api_calls=0, elapsed_seconds=0.0)
    else:
        codes = list(dict.fromkeys([*args.code, *extract_codes_from_snapshots(args.snapshot, limit=args.limit_codes)]))
        codes = codes[: args.limit_codes]
        if not codes:
            parser.error("provide --code, --snapshot, or --bars-json")
        profiles, calls, elapsed = collect_online_profiles(
            codes, base_date=args.base_date, max_days=args.max_days
        )
        summary = summarize_profiles(profiles, api_calls=calls, elapsed_seconds=elapsed)

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(render_markdown(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
