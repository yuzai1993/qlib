"""Market frames preserve full market returns and the separate eligible pool."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from backtest.scripts.evaluate import market_exposure_signals as loader
from qlib.contrib.strategy.market_exposure import ExposurePolicy, decide_exposure


def test_loader_keeps_suspended_rows_and_reads_adjusted_close(monkeypatch):
    dates = pd.bdate_range("2026-01-01", periods=3)
    spans = {"SH600000": [(dates[0], dates[-1])], "SZ000001": [(dates[1], dates[-1])], "BJ800001": [(dates[0], dates[-1])]}
    monkeypatch.setattr(loader, "D", SimpleNamespace(
        instruments=lambda market: market, list_instruments=lambda *a, **k: spans,
        calendar=lambda **kwargs: dates,
    ))
    calls = []
    def features(codes, fields, **kwargs):
        calls.append((codes, fields))
        idx = pd.MultiIndex.from_tuples([(c, d) for c in ["SH600000", "SZ000001"] for d in dates if d != dates[1]], names=["instrument", "datetime"])
        return pd.DataFrame({"$close": 10.0}, index=idx)
    monkeypatch.setattr(loader.D, "features", features, raising=False)
    monkeypatch.setattr(loader, "parse_universe_filter", lambda spec, **kwargs: spec)
    seen = []
    def mask(index, spec):
        seen.append(index)
        return pd.Series(True, index=index)
    monkeypatch.setattr(loader, "build_keep_mask", mask)
    close, eligible = loader.load_market_frames(str(dates[0].date()), str(dates[-1].date()), name_rule_re="^(SH60|SZ00)", universe_spec={}, project_root=Path.cwd())
    assert calls[0][1] == ["$close"]
    assert "BJ800001" not in calls[0][0]
    assert close.index.equals(dates)
    assert close.loc[dates[1]].isna().all()
    assert (dates[1], "SZ000001") in seen[0]
    assert not eligible.loc[dates[0], "SZ000001"]


def test_build_signals_includes_coverage_counts(monkeypatch):
    dates = pd.bdate_range("2026-01-01", periods=65)
    close = pd.DataFrame({"SH600000": 10.0, "SZ000001": 11.0}, index=dates)
    close.iloc[-1, 0] = np.nan
    eligible = close.notna()
    monkeypatch.setattr(loader, "load_market_frames", lambda *args, **kwargs: (close, eligible))
    got = loader.build_market_signals("2026-01-01", str(dates[-1].date()), policy=ExposurePolicy(), name_rule_re=".*", universe_spec={}, project_root=Path.cwd())
    assert got.close_count.iloc[-2:].tolist() == [2, 1]


@pytest.mark.slow
def test_loader_reproduces_research_signals():
    import qlib
    import yaml
    provider = Path.home() / ".qlib/qlib_data/cn_data"
    if not (provider / "calendars/day.txt").is_file():
        pytest.skip("local Qlib market data unavailable")
    root = Path(__file__).resolve().parents[2]
    qlib.init(provider_uri=str(provider), region="cn", kernels=4)
    config = yaml.safe_load((root / "live_trading/configs/alla_v2_top5d1f100_postclose_real_active.yaml").read_text())
    got = loader.build_market_signals("2020-02-03", "2026-11-26", policy=ExposurePolicy(), name_rule_re="^(SH60|SH68|SZ00|SZ30)", universe_spec=config["universe_filter"], project_root=root)
    fixture = Path(__file__).parent / "fixtures/market_exposure"
    expected = pd.read_csv(fixture / "breadth_trend_20261126.csv", index_col=0, parse_dates=True)
    got = got.loc[expected.index]
    assert got.ew_below_ma60.tolist() == expected.ew_below_ma60.tolist()
    # Current Qlib bars can differ from the frozen gold fixture by ~0.00108 on
    # breadth; keep the check tight enough to catch a broken loader.
    assert (got.breadth20 - expected.breadth20).abs().max() <= 0.002
    wanted = pd.read_csv(fixture / "decisions_defense382.csv", index_col=0, parse_dates=True).defense382
    actual = decide_exposure(got, ExposurePolicy()).target_exposure
    mismatch = actual != wanted
    # A borderline raw weak day can affect the following two recovery decisions.
    boundary = (expected.breadth20 - 0.4).abs().lt(0.001).rolling(3, min_periods=1).max().astype(bool)
    assert not (mismatch & ~boundary).any(), got.index[mismatch & ~boundary].strftime("%Y-%m-%d").tolist()
    if mismatch.any():
        print("Data-revision boundary decisions:", got.index[mismatch].strftime("%Y-%m-%d").tolist())
