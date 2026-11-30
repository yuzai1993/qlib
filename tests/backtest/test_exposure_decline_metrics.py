from __future__ import annotations

from pathlib import Path

import pandas as pd

from backtest.scripts.evaluate.exposure_decline_metrics import (
    PROMOTION_RECALL_TOLERANCE,
    beats_benchmark,
    load_index_close,
    next_session_decline,
    score_decisions,
    score_policy,
)
from qlib.contrib.strategy.market_exposure import ExposurePolicy, decide_exposure

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/live_trading/fixtures/market_exposure"


def _signals():
    frame = pd.read_csv(FIXTURES / "breadth_trend_20261126.csv", index_col=0, parse_dates=True)
    frame["valid"] = True
    return frame


def test_next_session_label_uses_following_index_return():
    close = pd.Series(
        [100.0, 101.0, 99.0, 99.0],
        index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"]),
    )
    labels = next_session_decline(close)
    assert list(labels.index.date) == list(pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"]).date)
    assert labels.tolist() == [False, True, False]


def test_live_tb382_scores_against_gold_index():
    close = load_index_close(FIXTURES / "sh000985_20261126.csv")
    decisions = decide_exposure(_signals(), ExposurePolicy())
    summary = score_decisions(decisions, close)
    assert summary["n"] == 1531
    assert summary["tp"] + summary["fn"] == int(next_session_decline(close).sum())
    assert 0 <= summary["recall"] <= 1
    assert 0 <= summary["precision"] <= 1
    assert abs(summary["accuracy"] - (summary["tp"] + summary["tn"]) / summary["n"]) < 1e-12
    assert summary["start"] == "2020-08-03" and summary["end"] == "2026-11-25"


def test_promotion_requires_f1_gain_without_large_recall_loss():
    base = {"f1": 0.40, "recall": 0.50, "precision": 0.33, "defensive_rate": 0.2}
    better = {**base, "f1": 0.42, "recall": 0.50}
    recall_ok = {**base, "f1": 0.45, "recall": 0.50 - PROMOTION_RECALL_TOLERANCE}
    recall_drop = {**base, "f1": 0.50, "recall": 0.50 - PROMOTION_RECALL_TOLERANCE - 1e-6}
    no_f1 = {**base, "f1": 0.40, "recall": 0.60}
    assert beats_benchmark(better, base)
    assert beats_benchmark(recall_ok, base)
    assert not beats_benchmark(recall_drop, base)
    assert not beats_benchmark(no_f1, base)


def test_numeric_exposure_column_is_defensive_below_max():
    close = pd.Series(
        [100.0, 101.0, 99.0, 100.0],
        index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"]),
    )
    decisions = pd.DataFrame(
        {"vote": [0.9, 0.382, 0.9]},
        index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"]),
    )
    summary = score_decisions(decisions, close, column="vote")
    assert summary["n"] == 3
    assert summary["source_column"] == "vote"
    assert summary["defensive_rate"] == 1 / 3


def test_score_policy_keeps_live_rule_identity():
    close = load_index_close(FIXTURES / "sh000985_20261126.csv")
    live = score_policy(_signals(), close, ExposurePolicy())
    same = score_policy(_signals(), close, ExposurePolicy(recovery_closes=3, breadth_threshold=0.4))
    assert live["recall"] == same["recall"]
    assert live["f1"] == same["f1"]
    assert live["policy"]["recovery_closes"] == 3
