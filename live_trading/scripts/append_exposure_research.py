#!/usr/bin/env python3
"""Append gold-standard market-exposure research rows after the frozen 2026-11-26 end."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from live_trading.modules.exposure_research_extension import (
    ExtensionConflictError,
    ExtensionComputeError,
    append_research_extension,
)
from live_trading.modules.live_config import load_live_config
from qlib.contrib.strategy.market_exposure import ExposurePolicy


def parse_args():
    parser = argparse.ArgumentParser(description="Append research exposure series after gold end")
    parser.add_argument("--config", required=True)
    parser.add_argument("--date", default=None, help="business date YYYY-MM-DD")
    parser.add_argument(
        "--gold-root",
        default=str(PROJECT_ROOT / "tests/live_trading/fixtures/market_exposure"),
    )
    parser.add_argument(
        "--extension-path",
        default=str(PROJECT_ROOT / "live_trading/data/market_exposure_research_extension.csv"),
    )
    return parser.parse_args()


def _policy(control: dict) -> ExposurePolicy:
    fields = ExposurePolicy.__dataclass_fields__
    return ExposurePolicy(**{key: control[key] for key in fields if key in control})


def _index_close(date: str):
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if not token:
        print(f"TUSHARE_TOKEN unset; leaving close empty for {date}", file=sys.stderr)
        return None
    try:
        import tushare as ts
        pro = ts.pro_api(token)
        stamp = date.replace("-", "")
        frame = pro.index_daily(ts_code="000985.CSI", start_date=stamp, end_date=stamp)
    except Exception as exc:
        print(f"tushare 000985.CSI failed on {date}: {exc}", file=sys.stderr)
        return None
    if frame is None or frame.empty or "close" not in frame.columns:
        return None
    value = frame.iloc[0]["close"]
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def main():
    args = parse_args()
    business_date = args.date or os.environ.get("QLIB_LIVE_BUSINESS_DATE") or pd_today()
    config = load_live_config(
        PROJECT_ROOT / "live_trading" / "configs" / f"{args.config}.yaml",
        PROJECT_ROOT,
    )
    control = config["exposure_control"]
    policy = _policy(control)
    lookback = int(control["lookback_sessions"])

    import qlib
    qlib.init(
        provider_uri=str(Path(config["data"]["qlib_dir"]).expanduser()),
        region=config["data"]["region"],
        kernels=1,
    )
    from qlib.data import D
    from backtest.scripts.evaluate.market_exposure_signals import build_market_signals

    calendar = [str(day)[:10] for day in D.calendar(end_time=business_date)]

    def load_window_signals(start: str, end: str):
        return build_market_signals(
            start, end, policy=policy,
            name_rule_re=control["name_rule_re"],
            universe_spec=config.get("universe_filter", {}),
            project_root=PROJECT_ROOT,
        )

    try:
        result = append_research_extension(
            gold_root=Path(args.gold_root),
            extension_path=Path(args.extension_path),
            business_date=business_date,
            calendar_dates=calendar,
            load_window_signals=load_window_signals,
            load_index_close=_index_close,
            lookback_sessions=lookback,
            policy=policy,
        )
    except (ExtensionConflictError, ExtensionComputeError) as exc:
        print(f"research extension failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(
        "research extension "
        f"written={','.join(result['written']) or '-'} "
        f"skipped={','.join(result['skipped']) or '-'}"
    )


def pd_today() -> str:
    from datetime import date
    return date.today().isoformat()


if __name__ == "__main__":
    main()
