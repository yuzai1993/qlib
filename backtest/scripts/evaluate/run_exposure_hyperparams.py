"""Grid search recovery_closes × breadth_threshold on gold decline-detection metrics."""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))

import json
from pathlib import Path

from backtest.scripts.evaluate.exposure_decline_metrics import (
    beats_benchmark,
    load_index_close,
    rank_key,
    score_policy,
)
from qlib.contrib.strategy.market_exposure import ExposurePolicy

ROOT = Path(__file__).resolve().parents[3]
GOLD = ROOT / "tests/live_trading/fixtures/market_exposure"
RECOVERY = (1, 2, 3)
THRESHOLDS = (0.30, 0.35, 0.38, 0.40, 0.45, 0.50)


def _signals():
    import pandas as pd
    frame = pd.read_csv(GOLD / "breadth_trend_20261126.csv", index_col=0, parse_dates=True)
    frame["valid"] = True
    return frame


def run_grid(output: Path | None = None) -> dict:
    close = load_index_close(GOLD / "sh000985_20261126.csv")
    signals = _signals()
    rows = []
    for recovery in RECOVERY:
        for threshold in THRESHOLDS:
            policy = ExposurePolicy(recovery_closes=recovery, breadth_threshold=threshold)
            summary = score_policy(signals, close, policy)
            rows.append({
                "recovery_closes": recovery,
                "breadth_threshold": threshold,
                "id": f"r{recovery}_t{threshold:.2f}".replace(".", ""),
                **{key: summary[key] for key in (
                    "n", "tp", "fp", "tn", "fn", "recall", "precision", "f1",
                    "accuracy", "defensive_rate", "positive_rate", "defensive_days",
                )},
            })
    live = next(row for row in rows if row["recovery_closes"] == 3 and abs(row["breadth_threshold"] - 0.4) < 1e-12)
    ranked = sorted(rows, key=rank_key, reverse=True)
    winner = ranked[0]
    promoted = beats_benchmark(winner, live) and (
        winner["recovery_closes"] != live["recovery_closes"]
        or abs(winner["breadth_threshold"] - live["breadth_threshold"]) > 1e-12
    )
    result = {
        "benchmark_id": "r3_t040",
        "benchmark": live,
        "winner": winner,
        "promoted": promoted,
        "selection_rule": "最高 F1；召回不得低于对照 0.5 个百分点；并列看召回、精确率、更低防守日占比",
        "rows": ranked,
    }
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    dest = ROOT / "backtest/experiments/strategies/topk-dropout/exposure-hyperparams-20261129/metrics/grid.json"
    print(json.dumps(run_grid(dest), ensure_ascii=False, indent=2))
