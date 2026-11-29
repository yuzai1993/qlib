# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
"""Trend + breadth total-exposure policy. Pure functions only; no qlib.data I/O."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

ALLOCATION_ID = "equal_slot_new_proportional_kept_v1"


class MarketSignalError(ValueError):
    """Market exposure inputs are incomplete; callers must fail closed."""


@dataclass(frozen=True)
class ExposurePolicy:
    trend_window: int = 60
    breadth_window: int = 20
    breadth_threshold: float = 0.40
    recovery_closes: int = 3
    normal_exposure: float = 1.0
    defensive_exposure: float = 0.382

    def __post_init__(self):
        for name in ("trend_window", "breadth_window", "recovery_closes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if not 0 < self.breadth_threshold < 1:
            raise ValueError("breadth_threshold must be in (0, 1)")
        if not 0 <= self.defensive_exposure < self.normal_exposure <= 1:
            raise ValueError("require 0 <= defensive < normal <= 1")


def compute_market_signals(
    close: pd.DataFrame, eligible: pd.DataFrame, policy: ExposurePolicy,
) -> pd.DataFrame:
    """close: adjusted $close, rows=sessions, columns=ALL name-rule instruments.
    eligible: bool, same sessions; columns outside close are ignored."""
    if not close.index.is_monotonic_increasing or not close.index.is_unique:
        raise MarketSignalError("close index must be sorted unique sessions")
    eligible = (
        eligible.reindex(index=close.index, columns=close.columns)
        .fillna(False).astype(bool)
    )
    ew_return = close.pct_change(fill_method=None).mean(axis=1)
    ew_nav = (1.0 + ew_return.fillna(0.0)).cumprod()
    ew_ma = ew_nav.rolling(policy.trend_window, min_periods=policy.trend_window).mean()
    ma = close.rolling(policy.breadth_window, min_periods=policy.breadth_window).mean()
    above = (close.gt(ma) & eligible).sum(axis=1)
    denominator = eligible.sum(axis=1)
    breadth = above / denominator.replace(0, np.nan)
    out = pd.DataFrame({
        "ew_return": ew_return,
        "ew_nav": ew_nav,
        "ew_ma60": ew_ma,
        "ew_below_ma60": ew_nav.lt(ew_ma),
        "breadth20": breadth,
        "above_count": above.astype(int),
        "eligible_count": denominator.astype(int),
    })
    out["valid"] = out["ew_ma60"].notna() & out["breadth20"].notna()
    return out


def decide_exposure(signals: pd.DataFrame, policy: ExposurePolicy) -> pd.DataFrame:
    """Full-history decisions, indexed by signal date (applies to the NEXT session)."""
    if not signals["valid"].all():
        bad = list(signals.index[~signals["valid"]][:5])
        raise MarketSignalError(f"invalid market signals on {bad}")
    raw_weak = signals["ew_below_ma60"].astype(bool) & signals["breadth20"].lt(
        policy.breadth_threshold
    )
    defensive = (
        raw_weak.astype(int)
        .rolling(policy.recovery_closes, min_periods=1).max().eq(1)
    )
    target = np.where(defensive, policy.defensive_exposure, policy.normal_exposure)
    return pd.DataFrame(
        {"raw_weak": raw_weak, "defensive": defensive, "target_exposure": target},
        index=signals.index,
    )


@dataclass(frozen=True)
class ExposureDecision:
    signal_date: str
    regime: str                      # "NORMAL" | "DEFENSIVE"
    target_exposure: float
    raw_weak_window: tuple[bool, ...]  # oldest -> signal_date
    breadth20: float
    ew_nav_to_ma60: float
    eligible_count: int
    breadth_margin: float            # breadth20 - threshold
    trend_margin: float              # ew_nav / ew_ma60 - 1
    audit: dict = field(default_factory=dict)


def decision_for_signal_date(
    signals: pd.DataFrame, signal_date: str, policy: ExposurePolicy,
) -> ExposureDecision:
    """Live entry: require exactly `recovery_closes` valid sessions ending at signal_date."""
    stamp = pd.Timestamp(signal_date)
    if signals.empty:
        raise MarketSignalError("no market signals")
    if signals.index[-1] != stamp:
        raise MarketSignalError(
            f"latest market signal {signals.index[-1].date()} != signal_date {signal_date}"
        )
    window = signals.iloc[-policy.recovery_closes:]
    if len(window) != policy.recovery_closes or not window["valid"].all():
        raise MarketSignalError("insufficient valid sessions for recovery window")
    for column in ("ew_nav", "ew_ma60", "breadth20"):
        if not np.isfinite(window[column].to_numpy(dtype=float)).all():
            raise MarketSignalError(f"non-finite {column} in decision window")
    decisions = decide_exposure(window, policy)
    last = signals.loc[stamp]
    defensive = bool(decisions["defensive"].iloc[-1])
    return ExposureDecision(
        signal_date=signal_date,
        regime="DEFENSIVE" if defensive else "NORMAL",
        target_exposure=float(decisions["target_exposure"].iloc[-1]),
        raw_weak_window=tuple(bool(x) for x in decisions["raw_weak"]),
        breadth20=float(last["breadth20"]),
        ew_nav_to_ma60=float(last["ew_nav"] / last["ew_ma60"]),
        eligible_count=int(last["eligible_count"]),
        breadth_margin=float(last["breadth20"] - policy.breadth_threshold),
        trend_margin=float(last["ew_nav"] / last["ew_ma60"] - 1.0),
    )


@dataclass(frozen=True)
class Holding:
    instrument: str          # qlib code, e.g. "SH600000"
    shares: int
    price: float             # Mac: signal_date unadjusted close; backtest: prior-close
    sellable: bool = True


@dataclass(frozen=True)
class ExposurePlan:
    cap: float
    nav: float
    kept_weight: float
    kept_target_weight: float
    action: str                                   # "HOLD" | "TRIM" | "TOPUP"
    trims: dict = field(default_factory=dict)     # instrument -> shares to sell
    topup_weights: dict = field(default_factory=dict)  # instrument -> target total weight
    new_buy_weight: float = 0.0


def min_lot(instrument: str) -> int:
    return 200 if instrument.upper().startswith("SH688") else 100


def plan_exposure_rebalance(
    *, kept, new_buys, nav, cap, max_positions, band, min_trade_value,
) -> ExposurePlan:
    if not (math.isfinite(nav) and nav > 0):
        raise ValueError("nav must be positive")
    if not 0 < cap <= 1 or max_positions <= 0 or len(new_buys) > max_positions:
        raise ValueError("invalid cap/max_positions/new_buys")
    kept = sorted(kept, key=lambda h: h.instrument)
    slot = cap / max_positions
    values = {h.instrument: h.shares * h.price for h in kept}
    kept_weight = sum(values.values()) / nav
    locked_weight = sum(values[h.instrument] for h in kept if not h.sellable) / nav
    target = max(0.0, cap - slot * len(new_buys))
    base = dict(cap=cap, nav=nav, kept_weight=kept_weight,
                kept_target_weight=target, new_buy_weight=slot if new_buys else 0.0)
    adjustable = kept_weight - locked_weight
    if abs(kept_weight - target) <= band or adjustable <= 0:
        return ExposurePlan(action="HOLD", **base)
    ratio = max(0.0, target - locked_weight) / adjustable
    if ratio < 1:
        trims = {}
        for h in kept:
            if not h.sellable:
                continue
            sell = int(h.shares * (1 - ratio)) // 100 * 100
            if h.shares - sell < min_lot(h.instrument):
                sell = h.shares
            if sell <= 0 or (sell != h.shares and sell < min_lot(h.instrument)):
                continue
            if sell != h.shares and sell * h.price < min_trade_value:
                continue
            trims[h.instrument] = sell
        return ExposurePlan(action="TRIM", trims=trims, **base)
    topups = {
        h.instrument: values[h.instrument] / nav * ratio
        for h in kept
        if h.sellable and values[h.instrument] * (ratio - 1) >= min_trade_value
    }
    return ExposurePlan(action="TOPUP", topup_weights=topups, **base)
