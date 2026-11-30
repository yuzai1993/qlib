"""Next-session CSI All-Share decline detection for exposure policies.

A signal dated D is scored against the 中证全指 return of session D+1, because
the live rule applies the close-D decision to the next session. Predicted
positive means the policy is defensive that day.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from qlib.contrib.strategy.market_exposure import ExposurePolicy, decide_exposure

LABEL_ID = "next_session_csi985_negative"
PREDICTED_POSITIVE = "defensive"
PROMOTION_RECALL_TOLERANCE = 0.005


def load_index_close(path) -> pd.Series:
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    close = frame.iloc[:, 0].astype(float)
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    close = close.sort_index()
    if close.index.has_duplicates or not close.index.is_monotonic_increasing:
        raise ValueError("index close must be a unique increasing session series")
    if not close.map(lambda value: pd.notna(value) and float(value) > 0).all():
        raise ValueError("index close must be finite and positive")
    close.name = "close"
    return close


def next_session_decline(close: pd.Series) -> pd.Series:
    """True on signal date D when the next session's index return is negative."""
    future = close.shift(-1)
    label = (future / close - 1.0) < 0
    return label.iloc[:-1].astype(bool)


_SKIP_COLUMNS = {
    "raw_weak",
    "ew_above_or_equal_ma60",
    "confirm2_eligible",
    "confirm2_blocked",
    "confirm1_eligible",
    "confirm1_blocked",
}


def predicted_defensive(decisions: pd.DataFrame, column: str | None = None) -> pd.Series:
    frame = decisions
    if column:
        if column not in frame.columns:
            raise ValueError(f"decisions missing column {column}")
        series = frame[column]
        predicted = series.astype(bool) if series.dtype == bool else series.astype(float).lt(series.astype(float).max())
    elif "defensive" in frame.columns:
        predicted = frame["defensive"].astype(bool)
    elif "target_exposure" in frame.columns:
        predicted = frame["target_exposure"].astype(float).lt(frame["target_exposure"].astype(float).max())
    else:
        numeric = [
            name for name in frame.columns
            if name not in _SKIP_COLUMNS and pd.api.types.is_numeric_dtype(frame[name])
        ]
        if not numeric:
            raise ValueError("decisions must include defensive, target_exposure, or a numeric exposure column")
        series = frame[numeric[0]].astype(float)
        predicted = series.lt(series.max())
    predicted.index = pd.DatetimeIndex(predicted.index).tz_localize(None)
    return predicted


def confusion(y_true: pd.Series, y_hat: pd.Series) -> dict[str, int]:
    aligned = pd.concat({"y": y_true.astype(bool), "p": y_hat.astype(bool)}, axis=1).dropna()
    if aligned.empty:
        raise ValueError("no overlapping labelled sessions")
    y, p = aligned["y"], aligned["p"]
    tp = int((y & p).sum())
    fp = int((p & y.eq(False)).sum())
    tn = int((y.eq(False) & p.eq(False)).sum())
    fn = int((y & p.eq(False)).sum())
    return {"n": int(len(aligned)), "tp": tp, "fp": fp, "tn": tn, "fn": fn}


def rates(counts: dict[str, int]) -> dict[str, float]:
    n, tp, fp, tn, fn = (counts[k] for k in ("n", "tp", "fp", "tn", "fn"))
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    accuracy = (tp + tn) / n if n else 0.0
    f1 = 0.0 if recall + precision == 0 else 2 * precision * recall / (precision + recall)
    return {
        "recall": float(recall),
        "precision": float(precision),
        "accuracy": float(accuracy),
        "f1": float(f1),
        "defensive_rate": float((tp + fp) / n) if n else 0.0,
        "positive_rate": float((tp + fn) / n) if n else 0.0,
    }


def score_alignment(y_true: pd.Series, y_hat: pd.Series) -> dict[str, Any]:
    counts = confusion(y_true, y_hat)
    summary = {**counts, **rates(counts), "n_days": counts["n"]}
    aligned = pd.concat({"y": y_true.astype(bool), "p": y_hat.astype(bool)}, axis=1).dropna()
    years: dict[str, dict[str, Any]] = {}
    for year, group in aligned.groupby(aligned.index.year):
        year_counts = confusion(group["y"], group["p"])
        years[str(int(year))] = {
            **year_counts,
            **rates(year_counts),
            "start": str(group.index.min().date()),
            "end": str(group.index.max().date()),
        }
    summary["years"] = years
    summary["start"] = str(aligned.index.min().date())
    summary["end"] = str(aligned.index.max().date())
    return summary


def score_decisions(decisions: pd.DataFrame, close: pd.Series, column: str | None = None) -> dict[str, Any]:
    labels = next_session_decline(close)
    predicted = predicted_defensive(decisions, column=column)
    return {
        "label": LABEL_ID,
        "predicted_positive": PREDICTED_POSITIVE,
        **score_alignment(labels, predicted),
        **({"source_column": column} if column else {}),
    }


def score_policy(signals: pd.DataFrame, close: pd.Series, policy: ExposurePolicy) -> dict[str, Any]:
    required = {"valid", "ew_below_ma60", "breadth20"}
    missing = required - set(signals.columns)
    if missing:
        raise ValueError(f"signals missing {sorted(missing)}")
    frame = signals.copy()
    frame["valid"] = frame["valid"].astype(bool)
    decisions = decide_exposure(frame, policy)
    result = score_decisions(decisions, close)
    result["policy"] = {
        "trend_window": policy.trend_window,
        "breadth_window": policy.breadth_window,
        "breadth_threshold": policy.breadth_threshold,
        "recovery_closes": policy.recovery_closes,
        "normal_exposure": policy.normal_exposure,
        "defensive_exposure": policy.defensive_exposure,
    }
    result["defensive_days"] = int(decisions["defensive"].sum())
    result["n_signals"] = int(len(decisions))
    return result


def beats_benchmark(candidate: dict[str, Any], benchmark: dict[str, Any]) -> bool:
    """Promote when F1 improves and recall does not drop more than the tolerance."""
    cand, base = candidate, benchmark
    if cand["f1"] > base["f1"] and cand["recall"] >= base["recall"] - PROMOTION_RECALL_TOLERANCE:
        return True
    return False


def rank_key(row: dict[str, Any]) -> tuple:
    return (
        row["f1"],
        row["recall"],
        row["precision"],
        -row["defensive_rate"],
        -row.get("recovery_closes", 0),
        -row.get("breadth_threshold", 0),
    )
