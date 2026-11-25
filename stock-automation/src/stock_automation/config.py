from __future__ import annotations

from dataclasses import dataclass

from .models import Session


@dataclass(frozen=True, slots=True)
class StrategyConfig:
    session: Session = Session.KRX_1520
    rule_version: str = "closing-v0.3.2"
    max_quote_age_seconds: int = 180
    minimum_trading_value: int = 10_000_000_000
    minimum_volume_ratio: float = 1.10
    minimum_close_strength: float = 0.62
    minimum_score: float = 60.0
    min_price: int = 1_000
    preferred_max_price: int = 50_000
    hard_max_price: int = 150_000
    maximum_day_gain_pct: float = 15.0
    maximum_ma5_distance_pct: float = 11.0
    market_weakness_start_pct: float = -1.0
    market_weakness_penalty_per_pct: float = 5.0
    maximum_market_decline_pct: float = -3.0
    max_final_candidates: int = 3
    max_positions: int = 1
    max_allocation_pct: float = 0.40
    max_daily_loss: int = 3_300  # 200,000 KRW paper/live principal (2026-10-29)
    default_stop_mode: str = "5M_CONFIRMED"
    # closing-v0.3.1: NXT-eligible stocks are evaluated on their KRX quote (user, 2026-11-09).
    exclude_nxt_eligible_in_krx: bool = False
    # closing-v0.3.2: round-trip fee and tax rates included in position sizing (user, 2026-11-12).
    buy_fee_bps: float = 1.5
    sell_fee_bps: float = 1.5
    sell_tax_bps: float = 20.0

    @property
    def sell_cost_bps(self) -> float:
        return self.sell_fee_bps + self.sell_tax_bps

    @property
    def excludes_nxt(self) -> bool:
        return self.session == Session.KRX_1520 and self.exclude_nxt_eligible_in_krx
