from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qlib.contrib.strategy.market_exposure import (
    ExposurePolicy,
    Holding,
    MarketSignalError,
    compute_market_signals,
    decide_exposure,
    decision_for_signal_date,
    plan_exposure_rebalance,
)

FIXTURES = Path(__file__).parent / "fixtures" / "market_exposure"
POLICY = ExposurePolicy()


def _golden_signals():
    s = pd.read_csv(FIXTURES / "breadth_trend_20261126.csv", index_col=0, parse_dates=True)
    s["eligible_count"] = -1  # 研究金标准没有保存分母，用占位值；实盘输出必须是真实计数
    s["valid"] = s["ew_ma60"].notna() & s["breadth20"].notna()
    return s


def test_fixture_sha256_matches_sources_manifest():
    manifest = json.loads((FIXTURES / "SOURCES.json").read_text())
    for name, meta in manifest["files"].items():
        digest = hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest()
        assert digest == meta["sha256"], name


def test_decisions_match_research_defense382_exactly():
    expected = pd.read_csv(FIXTURES / "decisions_defense382.csv", index_col=0, parse_dates=True)
    got = decide_exposure(_golden_signals(), POLICY)
    assert len(got) == 1532
    assert got.index.equals(expected.index)
    assert got["raw_weak"].tolist() == expected["raw_weak"].tolist()
    assert got["defensive"].tolist() == expected["defensive"].tolist()
    np.testing.assert_allclose(got["target_exposure"], expected["defense382"], atol=0, rtol=0)


def test_live_window_equals_full_history_for_every_day():
    signals = _golden_signals()
    full = decide_exposure(signals, POLICY)
    for i in range(2, len(signals)):
        day = signals.index[i]
        decision = decision_for_signal_date(signals.iloc[: i + 1], str(day.date()), POLICY)
        assert decision.target_exposure == full["target_exposure"].iloc[i], day


def test_short_trading_lookback_preserves_full_history_signal_and_decision():
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2020-01-01", periods=500)
    close = pd.DataFrame(10 * np.exp(rng.normal(0, .02, (500, 20)).cumsum(axis=0)), index=dates)
    eligible = pd.DataFrame(True, index=dates, columns=close.columns)
    close.iloc[420:424, 0] = np.nan
    full = compute_market_signals(close, eligible, POLICY)
    short = compute_market_signals(close.iloc[-130:], eligible.iloc[-130:], POLICY)
    assert short.breadth20.iloc[-3:].tolist() == full.breadth20.iloc[-3:].tolist()
    assert short.ew_below_ma60.iloc[-3:].tolist() == full.ew_below_ma60.iloc[-3:].tolist()
    np.testing.assert_allclose((short.ew_nav / short.ew_ma60).iloc[-3:],
                               (full.ew_nav / full.ew_ma60).iloc[-3:], rtol=1e-12)
    day = str(dates[-1].date())
    assert decision_for_signal_date(short, day, POLICY).target_exposure == decision_for_signal_date(full, day, POLICY).target_exposure


def test_last_known_day_is_defensive():
    decision = decision_for_signal_date(_golden_signals(), "2026-11-26", POLICY)
    assert decision.regime == "DEFENSIVE" and decision.target_exposure == 0.382


def test_nan_breadth_fails_closed_instead_of_defaulting_to_normal():
    signals = _golden_signals().copy()
    signals.loc[signals.index[-1], "breadth20"] = np.nan
    signals["valid"] = signals["ew_ma60"].notna() & signals["breadth20"].notna()
    with pytest.raises(MarketSignalError):
        decision_for_signal_date(signals, str(signals.index[-1].date()), POLICY)


def test_short_history_fails_closed():
    signals = _golden_signals().iloc[:2]
    with pytest.raises(MarketSignalError):
        decision_for_signal_date(signals, str(signals.index[-1].date()), POLICY)


def test_stale_signal_date_fails_closed():
    with pytest.raises(MarketSignalError):
        decision_for_signal_date(_golden_signals(), "2026-11-27", POLICY)


def test_compute_signals_uses_strict_comparisons_and_no_ffill():
    dates = pd.bdate_range("2026-01-01", periods=65)
    close = pd.DataFrame({"SH600000": 10.0, "SZ000001": 10.0}, index=dates)
    close.iloc[30, 1] = np.nan  # suspension: return on resume must be NaN, not vs pre-suspension close
    close.iloc[31:, 1] = 20.0
    eligible = pd.DataFrame(True, index=dates, columns=close.columns)
    out = compute_market_signals(close, eligible, POLICY)
    assert out["ew_return"].iloc[31] == 0.0  # only SH600000 contributes (0%), SZ000001 NaN
    assert out["breadth20"].iloc[-1] == 0.0  # close == ma20 is NOT above (strict)
    assert bool(out["ew_below_ma60"].iloc[-1]) is False


def test_trim_floors_to_lot_and_clears_small_remainder():
    kept = [Holding("SH600000", 1000, 10.0), Holding("SH688001", 250, 10.0)]
    plan = plan_exposure_rebalance(
        kept=kept, new_buys=[], nav=12500.0, cap=0.382,
        max_positions=5, band=0.05, min_trade_value=0.0,
    )
    assert plan.action == "TRIM"
    assert plan.trims["SH600000"] == 600          # 1000*(1-0.382) = 618 -> 600
    assert plan.trims["SH688001"] == 250          # 154 -> 100, remainder 150 < 200 -> full exit


def test_star_trim_below_min_lot_is_skipped():
    kept = [Holding("SH688001", 300, 10.0)]
    plan = plan_exposure_rebalance(
        kept=kept, new_buys=[], nav=3000.0, cap=0.382,
        max_positions=5, band=0.05, min_trade_value=0.0,
    )
    assert plan.trims == {}                       # 185 -> 100 < 200 and remainder 200 is legal


def test_within_band_holds():
    kept = [Holding(f"SH60000{i}", 1000, 20.0) for i in range(4)]
    plan = plan_exposure_rebalance(
        kept=kept, new_buys=["SZ000001"], nav=100000.0, cap=1.0,
        max_positions=5, band=0.05, min_trade_value=3000.0,
    )
    assert plan.action == "HOLD" and plan.new_buy_weight == pytest.approx(0.2)


def test_restore_tops_up_proportionally():
    kept = [Holding("SH600000", 1000, 10.0), Holding("SH600001", 500, 10.0)]
    plan = plan_exposure_rebalance(
        kept=kept, new_buys=[], nav=100000.0, cap=1.0,
        max_positions=5, band=0.05, min_trade_value=0.0,
    )
    assert plan.action == "TOPUP"
    assert plan.topup_weights["SH600000"] == pytest.approx(2 * plan.topup_weights["SH600001"])
    assert sum(plan.topup_weights.values()) == pytest.approx(1.0)


def test_unsellable_holding_consumes_budget():
    kept = [
        Holding("SH600000", 5000, 10.0, sellable=False),
        Holding("SH600001", 5000, 10.0),
    ]
    plan = plan_exposure_rebalance(
        kept=kept, new_buys=[], nav=100000.0, cap=0.382,
        max_positions=5, band=0.05, min_trade_value=0.0,
    )
    assert "SH600000" not in plan.trims
    assert plan.trims["SH600001"] == 5000  # locked 50% already exceeds 38.2% target


def test_sh000985_fixture_aligns_to_gold_dates():
    gold = pd.read_csv(FIXTURES / "breadth_trend_20261126.csv", index_col=0, parse_dates=True)
    bench = pd.read_csv(FIXTURES / "sh000985_20261126.csv", index_col=0, parse_dates=True)
    assert list(bench.columns) == ["close"]
    assert bench.index.equals(gold.index)
    assert len(bench) == 1532
    first = bench.loc[pd.Timestamp("2020-08-03"), "close"]
    assert pd.notna(first) and float(first) > 0
