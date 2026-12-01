"""Evaluate exposure rules by effective worst-5% F1, with explicit historical replay."""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))

import argparse
from dataclasses import fields, replace
import hashlib
import json
from pathlib import Path

import yaml

from backtest.scripts.evaluate.exposure_decline_metrics import (
    LABEL_ID,
    beats_benchmark,
    load_index_close,
    rank_key,
    score_policy,
)
from backtest.scripts.evaluate.exposure_tail_metrics import TAIL_PROTOCOL, beats_tail_benchmark, score_tail_policy
from backtest.scripts.evaluate.exposure_tail_validation import current_exposure_baseline
from backtest.scripts.register.experiment_registry import load_registry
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


def _historical_grid(signals, close):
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
    return result


def _current_policy():
    rows = load_registry(ROOT / "backtest/experiments/registry.jsonl")
    selection = current_exposure_baseline(rows, protocol=TAIL_PROTOCOL)
    evaluation = json.loads(
        (
            ROOT / (selection.get("portable_eval_output") or selection["eval_output"])
        ).read_text()
    )
    config = evaluation.get("strategy_config")
    if config:
        path = ROOT / config["path"]
        if (
            config["path"] not in selection["configs"]
            or hashlib.sha256(path.read_bytes()).hexdigest() != config["sha256"]
        ):
            raise ValueError(
                "selected exposure policy configuration differs from its registered fingerprint"
            )
    else:
        candidates = [
            ROOT / p
            for p in selection["configs"]
            if Path(p).suffix.lower() in (".yaml", ".yml")
        ]
        if len(candidates) != 1:
            raise ValueError(
                "selected exposure baseline needs an unambiguous policy configuration"
            )
        path = candidates[0]
    settings = yaml.safe_load(path.read_text())["exposure_control"]
    return ExposurePolicy(
        **{field.name: settings[field.name] for field in fields(ExposurePolicy)}
    )


def _effective_grid(signals, close, incumbent, start, end):
    def evaluate(policy):
        threshold = policy.breadth_threshold
        rule_id = f"r{policy.recovery_closes}_t{threshold:.2f}".replace(".", "")
        result = score_tail_policy(
            signals, close, policy, start=start, end=end, rule=rule_id
        )
        return {
            **result,
            "id": rule_id,
            "recovery_closes": policy.recovery_closes,
            "breadth_threshold": threshold,
        }

    baseline = evaluate(incumbent)
    winner = baseline
    rows = []
    for recovery in RECOVERY:
        for threshold in THRESHOLDS:
            policy = replace(
                incumbent, recovery_closes=recovery, breadth_threshold=threshold
            )
            row = baseline if policy == incumbent else evaluate(policy)
            rows.append(row)
            if beats_tail_benchmark(row, winner):
                winner = row
    rows.sort(key=lambda row: row["tail_detection"]["f1"], reverse=True)
    return {
        "exposure_metric_protocol": TAIL_PROTOCOL,
        "benchmark_id": baseline["id"],
        "benchmark": baseline,
        "winner": winner,
        "tail_detection": winner["tail_detection"],
        "backtest_window": winner["backtest_window"],
        "warning_tail_detection": winner["warning_tail_detection"],
        "seeds": [42, 1000, 2000, 3000, 4000],
        "seed_scope": "仓位轨道登记标记，确定性指数评分，零训练",
        "evaluation_mode": "historical_selection_window",
        "data_version": "2026-11-26",
        "beats_incumbent": winner is not baseline,
        "rows": rows,
        "selection_rule": "按同窗实际持有的大跌日 F1 比较；相同保留对照。",
    }


def run_grid(
    output: Path | None = None,
    *,
    protocol=TAIL_PROTOCOL,
    start=None,
    end=None,
    incumbent=None,
) -> dict:
    signals = _signals()
    close = load_index_close(GOLD / "sh000985_20261126.csv")
    if protocol == TAIL_PROTOCOL:
        result = _effective_grid(
            signals, close, incumbent or _current_policy(), start, end
        )
    elif protocol == LABEL_ID:
        if any(x is not None for x in (start, end, incumbent)):
            raise ValueError(
                "historical grid replay uses its original fixed window and comparator"
            )
        result = _historical_grid(signals, close)
    else:
        raise ValueError(f"unsupported exposure metric protocol: {protocol}")
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--protocol", choices=[TAIL_PROTOCOL, LABEL_ID], default=TAIL_PROTOCOL
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--start")
    parser.add_argument("--end")
    args = parser.parse_args()
    print(
        json.dumps(
            run_grid(
                args.output, protocol=args.protocol, start=args.start, end=args.end
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
