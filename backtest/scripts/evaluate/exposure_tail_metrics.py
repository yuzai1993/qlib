"""Score CSI All-Share bottom-5% return days against the position already in force."""

from __future__ import annotations

from dataclasses import asdict
import hashlib

import numpy as np
import pandas as pd

from backtest.scripts.evaluate.exposure_decline_metrics import score_alignment
from backtest.scripts.evaluate.exposure_tail_validation import (
    REFERENCE_WINDOWS,
    TAIL_LABEL,
    TAIL_PROTOCOL,
    validate_tail_evaluation,
)
from qlib.contrib.strategy.market_exposure import ExposurePolicy, decide_exposure


def _ordered_dates(obj):
    dates = obj.index
    if (
        not isinstance(dates, pd.DatetimeIndex)
        or dates.hasnans
        or not dates.is_unique
        or not dates.is_monotonic_increasing
        or dates.normalize().has_duplicates
    ):
        raise ValueError("expected a complete ordered unique session index")


def _indicator(series):
    if series.isna().any() or not series.isin([True, False]).all():
        raise ValueError(f"expected a complete boolean indicator: {series.name}")
    return series.astype(bool)


def _dates_digest(dates):
    return hashlib.sha256("\n".join(dates.strftime("%Y-%m-%d")).encode()).hexdigest()


def score_tail_decisions(
    decisions,
    close,
    *,
    start=None,
    end=None,
    column=None,
    normal_exposure=1.0,
    window=None,
    rule=None,
):
    """Apply D's known decision to the return from close D+1 to close D+2.

    Both input series must cover all index closes in the requested date window.
    Rank once in this window; warning uses the same return days with a one-close lag.
    """
    _ordered_dates(close)
    _ordered_dates(decisions)
    if close.empty:
        raise ValueError("empty index close calendar")
    if start is not None and pd.Timestamp(start).date() < close.index[0].date():
        raise ValueError(
            "requested window starts before the first available index close"
        )
    if end is not None and pd.Timestamp(end).date() > close.index[-1].date():
        raise ValueError("requested window ends after the last available index close")
    prices = close.loc[start:end].astype(float)
    if len(prices) < 3:
        raise ValueError("need at least three index closes in the window")
    selected = decisions.loc[prices.index[0] : prices.index[-1]]
    if not prices.index.equals(selected.index):
        raise ValueError(
            "need at least three closes and identical complete decision and price sessions in the window"
        )
    if not np.isfinite(prices).all() or (prices <= 0).any():
        raise ValueError("index closes must be finite and positive")
    if column is None:
        column = "defensive" if "defensive" in selected else "target_exposure"
    if column not in selected:
        raise ValueError(f"missing decision column: {column}")
    values = selected[column]
    if column == "defensive" or pd.api.types.is_bool_dtype(values):
        defensive = _indicator(values)
    else:
        weights = pd.to_numeric(values, errors="raise")
        if not (
            0 < normal_exposure <= 1
            and weights.between(0, normal_exposure).all()
            and weights.notna().all()
        ):
            raise ValueError("invalid or missing target exposure")
        defensive = weights.lt(normal_exposure)
    returns = prices.pct_change(fill_method=None).iloc[2:]
    if not np.isfinite(returns).all():
        raise ValueError("non-finite index return")
    k = (len(returns) + 19) // 20
    # Increasing session index plus keep='first' makes ties deterministic by return date.
    positive_dates = returns.nsmallest(k, keep="first").index
    truth = pd.Series(returns.index.isin(positive_dates), index=returns.index)
    bounds = [str(prices.index[0].date()), str(prices.index[-1].date())]
    window = window or next(
        (name for name, span in REFERENCE_WINDOWS.items() if span[:2] == tuple(bounds)),
        "..".join(bounds),
    )
    result = {
        "exposure_metric_protocol": TAIL_PROTOCOL,
        "backtest_window": bounds,
    }
    calendar_sha = _dates_digest(returns.index)
    tail_dates_sha = _dates_digest(positive_dates.sort_values())
    for lag, key in [(2, "tail_detection"), (1, "warning_tail_detection")]:
        prediction = defensive.shift(lag).iloc[2:].astype(bool)
        cell = score_alignment(truth, prediction)
        cell.update(
            k=k,
            tail_days=k,
            alarm_days=cell["tp"] + cell["fp"],
            label=TAIL_LABEL,
            predicted_positive="defensive",
            stage="effective" if lag == 2 else "warning",
            window=window,
            source_window=bounds,
            first_return=cell["start"],
            last_return=cell["end"],
            minimum_tail_loss=float(-returns.loc[positive_dates[-1]]),
            return_calendar_sha256=calendar_sha,
            tail_dates_sha256=tail_dates_sha,
        )
        if rule is not None:
            cell["rule"] = rule
        result[key] = cell
    validate_tail_evaluation(result)
    return result


def score_tail_policy(
    signals,
    close,
    policy: ExposurePolicy,
    *,
    start=None,
    end=None,
    window=None,
    rule=None,
):
    """Compute the policy on available, ordered history; preserve a pre-window recovery in progress."""
    _ordered_dates(close)
    _ordered_dates(signals)
    prices = close.loc[start:end]
    if prices.empty:
        raise ValueError("empty index close window")
    history = signals.loc[: prices.index[-1], ["valid", "ew_below_ma60", "breadth20"]]
    first = history.index.searchsorted(prices.index[0])
    # Only the preceding recovery_closes - 1 raw conditions can affect the initial decision.
    frame = history.iloc[max(0, first - policy.recovery_closes + 1) :].copy()
    frame["valid"] = _indicator(frame["valid"])
    frame["ew_below_ma60"] = _indicator(frame["ew_below_ma60"])
    if frame.breadth20.isna().any() or not frame.breadth20.between(0, 1).all():
        raise ValueError("invalid breadth")
    decisions = decide_exposure(frame, policy)
    result = score_tail_decisions(
        decisions, close, start=start, end=end, window=window, rule=rule
    )
    result["policy"] = asdict(policy)
    return result


def beats_tail_benchmark(candidate, incumbent):
    """A strict gain in same-window effective F1 is required; a tie retains the incumbent."""
    new = validate_tail_evaluation(candidate)
    base = validate_tail_evaluation(incumbent)
    if any(
        new[key] != base[key] for key in ("n_days", "source_window", "start", "end")
    ):
        raise ValueError("tail F1 comparison requires the same window")
    for key in ("return_calendar_sha256", "tail_dates_sha256"):
        if key in new and key in base and new[key] != base[key]:
            raise ValueError(
                "tail F1 comparison requires identical return dates and tail labels"
            )
    # F1 = 2 TP / (2 TP + FP + FN). Exact counts retain ties without floating-point drift.
    new_denominator = 2 * new["tp"] + new["fp"] + new["fn"]
    base_denominator = 2 * base["tp"] + base["fp"] + base["fn"]
    return new["tp"] * base_denominator > base["tp"] * new_denominator
