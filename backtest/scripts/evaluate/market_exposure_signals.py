"""Shared Qlib I/O for the frozen trend/breadth exposure policy.

Returns use every name-rule stock; eligibility affects only market breadth.
Callers initialize Qlib and select a trading-session lookback before calling.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from qlib.data import D
from qlib.contrib.strategy.market_exposure import ExposurePolicy, MarketSignalError, compute_market_signals
from backtest.scripts.evaluate.universe_filter import build_keep_mask, parse_universe_filter


def _spans(name_rule_re: str) -> dict:
    pattern = re.compile(name_rule_re)
    return {
        code: periods
        for code, periods in sorted(D.list_instruments(D.instruments("all"), as_list=False).items())
        if pattern.match(code)
    }


def load_market_frames(
    start: str, end: str, *, name_rule_re: str, universe_spec: dict, project_root: Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    spans = _spans(name_rule_re)
    sessions = pd.DatetimeIndex(D.calendar(start_time=start, end_time=end, freq="day"))
    if not spans or sessions.empty:
        raise MarketSignalError("empty name-rule universe or trading calendar")
    raw = D.features(spans, ["$close"], start_time=start, end_time=end)
    if raw is None or raw.empty:
        raise MarketSignalError("no adjusted closes for exposure signal")
    close = raw["$close"].unstack("instrument").reindex(index=sessions, columns=sorted(spans))
    # Include every listed session, even if a suspended stock has no feature row.
    # Construct arrays per instrument instead of millions of Python row tuples.
    date_parts, code_parts = [], []
    for code, periods in spans.items():
        listed = np.zeros(len(sessions), dtype=bool)
        for first, last in periods:
            listed |= (sessions >= pd.Timestamp(first)) & (sessions <= pd.Timestamp(last))
        dates = sessions[listed].to_numpy()
        if len(dates):
            date_parts.append(dates)
            code_parts.append(np.repeat(code, len(dates)))
    if not date_parts:
        raise MarketSignalError("no listed instruments in exposure window")
    index = pd.MultiIndex.from_arrays(
        [np.concatenate(date_parts), np.concatenate(code_parts)], names=["datetime", "instrument"]
    ).sort_values()
    spec = parse_universe_filter(universe_spec, project_root=project_root)
    eligible = (
        build_keep_mask(index, spec).unstack("instrument")
        .reindex(index=sessions, columns=close.columns).fillna(False).astype(bool)
    )
    return close, eligible


def build_market_signals(
    start: str, end: str, *, policy: ExposurePolicy, name_rule_re: str,
    universe_spec: dict, project_root: Path,
) -> pd.DataFrame:
    close, eligible = load_market_frames(
        start, end, name_rule_re=name_rule_re, universe_spec=universe_spec, project_root=project_root,
    )
    signals = compute_market_signals(close, eligible, policy)
    signals["close_count"] = close.notna().sum(axis=1).astype(int)
    return signals
