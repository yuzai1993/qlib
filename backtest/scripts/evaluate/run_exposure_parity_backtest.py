"""Run the live exposure allocator on Qlib execution prices, without training.

The caller owns research registration. This entry point writes an immutable
account bundle and input fingerprints; it never changes live trading state.
"""
from __future__ import annotations

if __package__ in (None, ""):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from qlib.backtest import backtest, get_exchange
from qlib.data import D
from qlib.contrib.strategy.market_exposure import ExposurePolicy, decide_exposure
from qlib.contrib.strategy.signal_strategy import ExposureControlledTopkStrategy
from backtest.scripts.evaluate.market_exposure_signals import build_market_signals
from backtest.scripts.evaluate.run_pred_backtest import load_pred_source
from backtest.scripts.evaluate.strategy_stability_metrics import load_regime_labels, summarize_stability
from backtest.scripts.evaluate.universe_filter import filter_pred, parse_universe_filter

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_REGIMES = ROOT / "backtest/experiments/strategies/topk-dropout/v2-top5-hold-f100/variants/bt-v5/configs/monthly_regime_labels_eval_window_v1.csv"


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def fingerprint(path: Path) -> dict:
    path = path.expanduser().resolve()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return {"path": str(path), "sha256": digest.hexdigest(), "size": path.stat().st_size}


def run_account(*, config: dict, scores: pd.Series, caps: pd.Series, benchmark: pd.Series,
                start: str, end: str, output: Path, exchange=None, initial_cap: float = 1.0,
                regimes_path: Path = DEFAULT_REGIMES) -> dict:
    """Run one account; shared exchange/cached signals enable paired controls."""
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"refusing to overwrite exposure account: {output}")
    settings = config["exposure_control"]
    strategy_cfg = config["strategy"]
    kwargs = dict(strategy_cfg.get("kwargs", {}))
    for key in ("topk", "n_drop"):
        kwargs[key] = strategy_cfg[key]
    strategy = ExposureControlledTopkStrategy(
        exposure_caps=caps, max_positions=config.get("parity", {}).get("max_positions", kwargs["topk"]),
        rebalance_band=settings["rebalance_band"], min_trade_value=settings["min_trade_value"],
        normal_exposure=initial_cap, signal=scores, **kwargs,
    )
    sessions = pd.DatetimeIndex(D.calendar(start_time=start, end_time=end))
    if sessions.empty or sessions[-1] != pd.Timestamp(end):
        raise ValueError("backtest end must be a completed trading session")
    bench = benchmark.reindex(sessions)
    if not np.isfinite(bench.to_numpy(dtype=float)).all():
        raise ValueError("incomplete benchmark")
    if exchange is None:
        calendar = pd.DatetimeIndex(D.calendar(end_time=start))
        if len(calendar) < 2:
            raise ValueError("missing prior execution session")
        exchange = get_exchange(
            start_time=calendar[-2], end_time=end, codes="all", **config["backtest"]["exchange_kwargs"],
        )
    metrics, _ = backtest(
        start_time=start, end_time=end, strategy=strategy,
        executor={"class": "SimulatorExecutor", "module_path": "qlib.backtest.executor",
                  "kwargs": {"time_per_step": "day", "generate_portfolio_metrics": True}},
        benchmark=bench, account=config["backtest"]["account"], exchange_kwargs={"exchange": exchange},
    )
    report, positions = metrics["1day"]
    if not report.index.equals(sessions):
        raise ValueError("backtest did not produce every expected session")
    output.mkdir(parents=True, exist_ok=True)
    report.index.name = "datetime"
    report.to_csv(output / "report_normal.csv")
    rows, concentration = [], []
    for day, position in positions.items():
        nav = position.calculate_value()
        weights = []
        for code in sorted(position.get_stock_list()):
            amount, price = position.get_stock_amount(code), position.get_stock_price(code)
            weight = amount * price / nav
            weights.append(weight)
            rows.append({"datetime": day, "instrument": code, "amount": amount, "price": price, "weight": weight})
        concentration.append({"datetime": day, "stock_weight": sum(weights),
                              "max_stock_weight": max(weights, default=0.0),
                              "holdings": len(weights), "cash": position.get_cash(), "nav": nav})
    pd.DataFrame(rows).to_csv(output / "positions.csv.gz", index=False)
    holdings = pd.DataFrame(concentration).set_index("datetime")
    holdings.to_csv(output / "concentration.csv")
    audit = pd.DataFrame(strategy.exposure_audit)
    audit.to_csv(output / "exposure-audit.csv", index=False)
    fills = pd.DataFrame(strategy.exposure_fills)
    fills.to_csv(output / "orders.csv.gz", index=False)
    summary = summarize_stability(report, load_regime_labels(regimes_path))
    previous_nav = report.account.shift(1).fillna(float(config["backtest"]["account"]))
    summary["exposure"] = {
        "average": float(holdings.stock_weight.mean()), "max": float(holdings.stock_weight.max()),
        "max_single": float(holdings.max_stock_weight.max()),
        "share_days_single_above_40pct": float((holdings.max_stock_weight > 0.4).mean()),
        "average_daily_orders": float((audit.buy_count + audit.sell_count).mean()),
        "fees_yuan": float((report.cost * previous_nav).sum()),
        "fee_return_sum": float(report.cost.sum()),
        "fees_over_traded_value": float((report.cost * previous_nav).sum() / (report.turnover * previous_nav).sum()),
    }
    summary["fees"] = config["backtest"]["exchange_kwargs"]
    summary["account"] = config["backtest"]["account"]
    summary["allocation_id"] = settings["allocation_id"]
    summary["timing"] = "Prior-close real-share trims; execution-close sell proceeds and quotes for target-weight buys. Closing-auction quote/limit microstructure is not simulated."
    write_json(output / "metrics.json", summary)
    return summary


def main(argv=None) -> None:
    import qlib
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--pred", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", default="2020-08-03")
    parser.add_argument("--end", required=True)
    parser.add_argument("--fixed-cap", type=float)
    parser.add_argument("--kernels", type=int, default=4)
    args = parser.parse_args(argv)
    cfg = yaml.safe_load(args.config.read_text())
    qlib.init(provider_uri=cfg["data"]["provider_uri"], region=cfg["data"].get("region", "cn"), kernels=args.kernels)
    calendar = pd.DatetimeIndex(D.calendar(end_time=args.start))
    settings = cfg["exposure_control"]
    if len(calendar) < settings["lookback_sessions"]:
        raise ValueError("insufficient market-signal warmup history")
    policy = ExposurePolicy(**{k: settings[k] for k in ExposurePolicy.__dataclass_fields__})
    signals = build_market_signals(
        str(calendar[-settings["lookback_sessions"]].date()), args.end, policy=policy,
        name_rule_re=settings["name_rule_re"], universe_spec=cfg["universe_filter"], project_root=ROOT,
    )
    signals = signals.loc[signals.index >= args.start]
    caps = decide_exposure(signals, policy).target_exposure
    if args.fixed_cap is not None:
        caps[:] = args.fixed_cap
    source, scores = load_pred_source(args.pred)
    scores, _ = filter_pred(scores, parse_universe_filter(cfg["universe_filter"], project_root=ROOT))
    if isinstance(scores, pd.DataFrame):
        scores = scores.iloc[:, 0]
    summary = run_account(
        config=cfg, scores=scores, caps=caps, benchmark=signals.ew_return,
        start=args.start, end=args.end, output=args.output,
        initial_cap=args.fixed_cap if args.fixed_cap is not None else policy.normal_exposure,
    )
    signals.to_csv(args.output / "market-signals.csv.gz")
    caps.to_csv(args.output / "exposure-caps.csv")
    write_json(args.output / "inputs.json", {
        "config": fingerprint(args.config), "predictions": fingerprint(source),
        "data_calendar_last": str(pd.Timestamp(D.calendar()[-1]).date()),
        "source": fingerprint(Path(__file__)), "full_period": summary["full_period"],
    })
    print(json.dumps(summary["full_period"], ensure_ascii=False))


if __name__ == "__main__":
    main()
