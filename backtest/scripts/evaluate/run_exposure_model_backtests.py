"""Backtest an exposure policy on v2 and v5 scores without recomputing market signals."""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))

import argparse
import json
from pathlib import Path

import pandas as pd
import yaml

from backtest.scripts.evaluate.run_exposure_parity_backtest import fingerprint, run_account, write_json
from backtest.scripts.evaluate.run_pred_backtest import load_pred_source
from backtest.scripts.evaluate.strategy_stability_metrics import load_regime_labels, summarize_stability
from backtest.scripts.evaluate.universe_filter import filter_pred, parse_universe_filter
from qlib.contrib.strategy.market_exposure import ExposurePolicy, decide_exposure

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_YAML = ROOT / "backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_tb382_parity.yaml"
DEFAULT_SIGNALS = ROOT / "backtest/experiments/strategies/topk-dropout/tb382-live-rule-20261128/data/market-signals.csv.gz"
V2_PRED = ROOT / "backtest/experiments/strategies/topk-dropout/h7-market-error-risk-20261127/data/v2-filtered.pkl"
V5_PRED = ROOT / "backtest/result/20261106_label_grading/quantile10-old-ensemble.pkl"
SLOTS_REPORT = ROOT / "backtest/experiments/strategies/topk-dropout/equal-slot-exposure-20261128/data/accounts/slots/report_normal.csv"
REGIMES = ROOT / "backtest/experiments/strategies/topk-dropout/v2-top5-hold-f100/variants/bt-v5/configs/monthly_regime_labels_eval_window_v1.csv"
OVERLAP_END = "2026-07-31"
FULL_END = "2026-11-26"
START = "2020-08-03"


def _signals(path: Path = DEFAULT_SIGNALS) -> pd.DataFrame:
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    frame.index = pd.DatetimeIndex(frame.index).tz_localize(None)
    return frame.sort_index()


def _scores(path: Path, cfg: dict) -> pd.Series:
    source, scores = load_pred_source(path)
    scores, _ = filter_pred(scores, parse_universe_filter(cfg["universe_filter"], project_root=ROOT))
    if isinstance(scores, pd.DataFrame):
        scores = scores.iloc[:, 0]
    return scores


def _policy(recovery: int, threshold: float) -> ExposurePolicy:
    return ExposurePolicy(recovery_closes=recovery, breadth_threshold=threshold)


def slice_report(report_path: Path, end: str) -> dict:
    report = pd.read_csv(report_path, index_col=0, parse_dates=True)
    report.index = pd.DatetimeIndex(report.index).tz_localize(None)
    sliced = report.loc[: pd.Timestamp(end)]
    return summarize_stability(sliced, load_regime_labels(REGIMES))


def run_model_account(*, cfg: dict, pred: Path, signals: pd.DataFrame, policy: ExposurePolicy,
                      start: str, end: str, output: Path, exchange=None) -> dict:
    window = signals.loc[pd.Timestamp(start): pd.Timestamp(end)].copy()
    if window.empty:
        raise ValueError("no market signals in window")
    caps = decide_exposure(window, policy).target_exposure
    scores = _scores(pred, cfg)
    return run_account(
        config=cfg, scores=scores, caps=caps, benchmark=window.ew_return,
        start=start, end=end, output=output, exchange=exchange,
        initial_cap=policy.normal_exposure,
    )


def main(argv=None) -> None:
    import qlib
    from qlib.data import D
    from qlib.backtest import get_exchange

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_YAML)
    parser.add_argument("--pred", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", default=START)
    parser.add_argument("--end", required=True)
    parser.add_argument("--recovery", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=0.4)
    parser.add_argument("--signals", type=Path, default=DEFAULT_SIGNALS)
    parser.add_argument("--kernels", type=int, default=4)
    parser.add_argument("--reuse-slots-report", action="store_true")
    args = parser.parse_args(argv)
    cfg = yaml.safe_load(args.config.read_text())
    policy = _policy(args.recovery, args.threshold)
    if args.reuse_slots_report:
        if args.end != FULL_END or args.recovery != 3 or abs(args.threshold - 0.4) > 1e-12:
            raise ValueError("slots report reuse is only valid for live TB382 through 2026-11-26")
        summary = json.loads(
            (ROOT / "backtest/experiments/strategies/topk-dropout/equal-slot-exposure-20261128/data/accounts/slots/metrics.json").read_text()
        )
        args.output.mkdir(parents=True, exist_ok=True)
        write_json(args.output / "metrics.json", summary)
        write_json(args.output / "inputs.json", {"reused": fingerprint(SLOTS_REPORT), "policy": {
            "recovery_closes": args.recovery, "breadth_threshold": args.threshold,
        }})
        print(json.dumps(summary["full_period"], ensure_ascii=False))
        return
    qlib.init(provider_uri=cfg["data"]["provider_uri"], region=cfg["data"].get("region", "cn"), kernels=args.kernels)
    calendar = pd.DatetimeIndex(D.calendar(end_time=args.start))
    exchange = get_exchange(
        start_time=calendar[-2], end_time=args.end, codes="all", **cfg["backtest"]["exchange_kwargs"],
    )
    summary = run_model_account(
        cfg=cfg, pred=args.pred, signals=_signals(args.signals), policy=policy,
        start=args.start, end=args.end, output=args.output, exchange=exchange,
    )
    write_json(args.output / "inputs.json", {
        "config": fingerprint(args.config), "predictions": fingerprint(args.pred),
        "signals": fingerprint(args.signals),
        "policy": {"recovery_closes": args.recovery, "breadth_threshold": args.threshold},
        "full_period": summary["full_period"],
    })
    print(json.dumps(summary["full_period"], ensure_ascii=False))


if __name__ == "__main__":
    main()
