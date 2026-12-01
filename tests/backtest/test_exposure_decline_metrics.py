from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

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


@pytest.mark.parametrize(
    "end,n,k,counts",
    [
        (
            "2026-07-31",
            1452,
            73,
            [
                (31, 474, 905, 42),
                (35, 471, 908, 38),
                (35, 547, 832, 38),
                (37, 546, 833, 36),
            ],
        ),
        (
            "2026-11-26",
            1530,
            77,
            [
                (37, 503, 950, 40),
                (41, 500, 953, 36),
                (41, 582, 871, 36),
                (43, 581, 872, 34),
            ],
        ),
    ],
)
def test_frozen_tail_scores_reproduce_both_stages_and_rules(end, n, k, counts):
    from backtest.scripts.evaluate.exposure_tail_metrics import score_tail_policy

    close = load_index_close(FIXTURES / "sh000985_20261126.csv")
    expected = iter(counts)
    for threshold in [0.4, 0.5]:
        result = score_tail_policy(
            _signals(), close, ExposurePolicy(breadth_threshold=threshold), end=end
        )
        assert result["exposure_metric_protocol"] == "effective_tail5_csi985_v1"
        for field in ("tail_detection", "warning_tail_detection"):
            cell = result[field]
            assert (cell["n_days"], cell["tail_days"]) == (n, k)
            assert tuple(cell[key] for key in ("tp", "fp", "tn", "fn")) == next(
                expected
            )
            assert cell["f1"] == pytest.approx(
                2 * cell["tp"] / (2 * cell["tp"] + cell["fp"] + cell["fn"])
            )


def test_tail_cutoff_ties_first_date_and_uses_real_held_exposure():
    from backtest.scripts.evaluate.exposure_tail_metrics import score_tail_decisions

    dates = pd.bdate_range("2020-01-01", periods=8)
    close = pd.Series([100, 100, 50, 50, 25, 25, 25, 1], index=dates, dtype=float)
    state = pd.DataFrame({"target_exposure": [0.382, 1, 1, 1, 1, 1, 1, 1]}, index=dates)
    result = score_tail_decisions(state, close, end=dates[-2])
    assert result["tail_detection"]["tp"] == 1
    assert result["warning_tail_detection"]["tp"] == 0
    assert result["tail_detection"]["tail_days"] == 1
    assert result["tail_detection"]["n_days"] == 5
    assert (
        score_tail_decisions(state * 0 + 0.382, close)["tail_detection"][
            "defensive_rate"
        ]
        == 1
    )
    for invalid in (
        state.drop(dates[2]),
        state.iloc[::-1],
        state.assign(target_exposure=float("nan")),
    ):
        with pytest.raises(ValueError):
            score_tail_decisions(invalid, close)
    for invalid in (
        close.iloc[::-1],
        close.mask(close.index == dates[2], float("inf")),
    ):
        with pytest.raises(ValueError):
            score_tail_decisions(state, invalid)


def test_tail_ranking_keeps_incumbent_on_ties_and_does_not_apply_recall_veto(
    monkeypatch,
):
    from backtest.scripts.evaluate import run_exposure_hyperparams as grid
    from backtest.scripts.evaluate.exposure_tail_metrics import (
        beats_tail_benchmark,
        score_tail_policy,
    )

    signals = _signals()
    close = load_index_close(FIXTURES / "sh000985_20261126.csv")
    e1 = score_tail_policy(signals, close, ExposurePolicy(), end="2026-07-31")
    e2 = score_tail_policy(
        signals, close, ExposurePolicy(breadth_threshold=0.5), end="2026-07-31"
    )
    assert (
        e1["tail_detection"]["recall"]
        < e2["tail_detection"]["recall"] - PROMOTION_RECALL_TOLERANCE
    )
    assert beats_tail_benchmark(e1, e2)
    assert not beats_tail_benchmark(e1, e1)
    monkeypatch.setattr(grid, "RECOVERY", (3,))
    monkeypatch.setattr(grid, "THRESHOLDS", (0.40, 0.50))
    # On an all-normal schedule every candidate ties; preserve an incumbent outside the grid.
    result = grid._effective_grid(
        signals.assign(ew_below_ma60=False),
        close,
        ExposurePolicy(breadth_threshold=0.55),
        None,
        "2026-07-31",
    )
    assert result["winner"]["id"] == result["benchmark_id"] == "r3_t055"
    assert not result["beats_incumbent"]


def test_tail_policy_carries_prior_weak_close_and_rejects_same_size_other_window():
    from backtest.scripts.evaluate.exposure_tail_metrics import (
        score_tail_policy,
        beats_tail_benchmark,
    )

    days = pd.bdate_range("2020-01-01", periods=14)
    signals = pd.DataFrame(
        {"valid": True, "ew_below_ma60": False, "breadth20": 0.1}, index=days
    )
    signals.loc[days[0], ["valid", "breadth20"]] = [False, float("nan")]
    signals.loc[days[2], "ew_below_ma60"] = True
    close = pd.Series(100.0, index=days)
    close.loc[days[5] :] = 90.0
    expected = score_tail_policy(
        signals,
        close,
        ExposurePolicy(),
        start=days[3],
        end=days[-2],
        rule="candidate-x",
    )
    assert expected["tail_detection"]["tp"] == 1
    assert expected["tail_detection"]["rule"] == "candidate-x"
    other = score_tail_policy(
        signals, close, ExposurePolicy(), start=days[4], end=days[-1]
    )
    assert other["tail_detection"]["n_days"] == expected["tail_detection"]["n_days"]
    with pytest.raises(ValueError, match="same window"):
        beats_tail_benchmark(other, expected)
    with pytest.raises(ValueError, match="wrong dates"):
        score_tail_policy(
            signals, close, ExposurePolicy(), start=days[3], window="official_full"
        )
    with pytest.raises(ValueError, match="after the last"):
        score_tail_policy(
            signals, close.iloc[:-1], ExposurePolicy(), start=days[3], end=days[-1]
        )
    other_prices = close.copy()
    other_prices.loc[days[8] :] *= 0.5
    other_tail = score_tail_policy(
        signals, other_prices, ExposurePolicy(), start=days[3], end=days[-2]
    )
    with pytest.raises(ValueError, match="identical return dates and tail labels"):
        beats_tail_benchmark(expected, other_tail)


def test_exposure_comparator_uses_latest_version_events_and_requires_new_protocol():
    from backtest.scripts.evaluate.exposure_tail_validation import (
        TAIL_PROTOCOL,
        current_exposure_baseline,
    )

    e2 = {
        "exp_id": "baseline/e2",
        "report_kind": "market_exposure_baseline",
        "current_exposure": True,
        "exposure_metric_protocol": TAIL_PROTOCOL,
    }
    e1 = {**e2, "exp_id": "baseline/e1"}
    assert (
        current_exposure_baseline(
            [e2, {**e2, "current_exposure": False}, e1], protocol=TAIL_PROTOCOL
        )
        == e1
    )
    for rows in (
        [e2, {**e2, "current_exposure": False}],
        [e2, e1],
        [{**e2, "exposure_metric_protocol": "legacy"}],
    ):
        with pytest.raises(ValueError):
            current_exposure_baseline(rows, protocol=TAIL_PROTOCOL)
