from pathlib import Path

import pandas as pd
import pytest

from live_trading.modules.exposure_research_extension import (
    ExtensionConflictError,
    ExtensionComputeError,
    append_research_extension,
)


def _write_gold(root: Path, n=60, last="2026-11-26", ew_nav=2.0, breadth=0.5, below=False):
    idx = pd.bdate_range(end=last, periods=n)
    signals = pd.DataFrame({
        "breadth20": breadth,
        "ew_below_ma60": below,
        "ew_nav": ew_nav,
        "ew_ma60": ew_nav,
    }, index=idx)
    decisions = pd.DataFrame({
        "raw_weak": False,
        "defensive": False,
        "defense382": 1.0,
    }, index=idx)
    bench = pd.DataFrame({"close": 4000.0}, index=idx)
    signals.to_csv(root / "breadth_trend_20261126.csv", index_label="datetime")
    decisions.to_csv(root / "decisions_defense382.csv", index_label="datetime")
    bench.to_csv(root / "sh000985_20261126.csv", index_label="datetime")
    return idx


def _window(ew_at_p, ew_at_d, breadth_d, p="2026-11-26", d="2026-11-27"):
    def load(start, end):
        assert end == d
        return pd.DataFrame({
            "ew_nav": [ew_at_p, ew_at_d],
            "breadth20": [0.5, breadth_d],
        }, index=pd.to_datetime([p, d]))
    return load


def _kwargs(gold, sidecar, calendar, load_window_signals, load_index_close):
    return dict(
        gold_root=gold,
        extension_path=sidecar,
        business_date="2026-11-27",
        calendar_dates=calendar,
        load_window_signals=load_window_signals,
        load_index_close=load_index_close,
        lookback_sessions=2,
    )


def test_append_scales_nav_and_rolls_ma60(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    _write_gold(gold)
    sidecar = tmp_path / "ext.csv"
    calendar = [str(d.date()) for d in pd.bdate_range(end="2026-11-27", periods=80)]
    result = append_research_extension(**_kwargs(
        gold, sidecar, calendar, _window(1.0, 1.1, 0.2), lambda d: 4700.0,
    ))
    frame = pd.read_csv(sidecar, index_col=0, parse_dates=True)
    row = frame.loc[pd.Timestamp("2026-11-27")]
    assert result["written"] == ["2026-11-27"]
    assert row["ew_nav"] == pytest.approx(2.2)
    assert row["ew_ma60"] == pytest.approx((59 * 2.0 + 2.2) / 60)
    assert bool(row["ew_below_ma60"]) is False
    assert row["breadth20"] == pytest.approx(0.2)
    assert row["target_exposure"] == pytest.approx(1.0)
    assert row["close"] == pytest.approx(4700.0)


def test_append_is_idempotent_and_refuses_conflict(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    _write_gold(gold)
    sidecar = tmp_path / "ext.csv"
    calendar = [str(d.date()) for d in pd.bdate_range(end="2026-11-27", periods=80)]
    kwargs = _kwargs(gold, sidecar, calendar, _window(1.0, 1.1, 0.2), lambda d: 4700.0)
    append_research_extension(**kwargs)
    before = sidecar.read_bytes()
    again = append_research_extension(**kwargs)
    assert again["skipped"] == ["2026-11-27"]
    assert sidecar.read_bytes() == before
    with pytest.raises(ExtensionConflictError):
        append_research_extension(
            **{**kwargs, "load_window_signals": _window(1.0, 1.2, 0.2)},
        )
    assert sidecar.read_bytes() == before


def test_append_allows_empty_index_close(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    _write_gold(gold)
    sidecar = tmp_path / "ext.csv"
    calendar = [str(d.date()) for d in pd.bdate_range(end="2026-11-27", periods=80)]
    append_research_extension(**_kwargs(
        gold, sidecar, calendar, _window(1.0, 1.1, 0.2), lambda d: None,
    ))
    text = sidecar.read_text()
    assert "2026-11-27" in text
    frame = pd.read_csv(sidecar, index_col=0, parse_dates=True)
    assert pd.isna(frame.loc[pd.Timestamp("2026-11-27"), "close"])
    assert frame.loc[pd.Timestamp("2026-11-27"), "ew_nav"] == pytest.approx(2.2)


def test_append_refuses_stale_calendar(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    _write_gold(gold)
    sidecar = tmp_path / "ext.csv"
    calendar = [str(d.date()) for d in pd.bdate_range(end="2026-11-26", periods=80)]
    with pytest.raises(ExtensionComputeError, match="calendar"):
        append_research_extension(**_kwargs(
            gold, sidecar, calendar, _window(1.0, 1.1, 0.2), lambda d: 4700.0,
        ))
    assert not sidecar.exists()
