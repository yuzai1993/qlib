from __future__ import annotations

import math
from pathlib import Path

import pandas as pd

from qlib.contrib.strategy.market_exposure import ExposurePolicy, decide_exposure

GOLD_END = "2026-11-26"
GOLD_SIGNALS = "breadth_trend_20261126.csv"
GOLD_DECISIONS = "decisions_defense382.csv"
GOLD_BENCH = "sh000985_20261126.csv"
EXTENSION_COLUMNS = (
    "breadth20",
    "ew_below_ma60",
    "ew_nav",
    "ew_ma60",
    "target_exposure",
    "close",
)


class ExtensionConflictError(ValueError):
    pass


class ExtensionComputeError(ValueError):
    pass


def _finite(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def _date(value) -> str:
    return str(pd.Timestamp(value).date())


def load_gold_series(gold_root: Path) -> pd.DataFrame:
    root = Path(gold_root)
    signals = pd.read_csv(root / GOLD_SIGNALS, index_col=0, parse_dates=True)
    decisions = pd.read_csv(root / GOLD_DECISIONS, index_col=0, parse_dates=True)
    bench = pd.read_csv(root / GOLD_BENCH, index_col=0, parse_dates=True)
    if not signals.index.equals(decisions.index) or not signals.index.equals(bench.index):
        raise ExtensionComputeError("gold series dates misaligned")
    frame = signals.loc[:, ["breadth20", "ew_below_ma60", "ew_nav", "ew_ma60"]].copy()
    frame["target_exposure"] = decisions["defense382"]
    frame["close"] = bench["close"]
    frame["ew_below_ma60"] = frame["ew_below_ma60"].map(_as_bool)
    return frame.sort_index()


def load_extension_frame(path: Path) -> pd.DataFrame:
    path = Path(path)
    if not path.is_file():
        return pd.DataFrame(columns=list(EXTENSION_COLUMNS))
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    if frame.empty:
        return pd.DataFrame(columns=list(EXTENSION_COLUMNS))
    missing = [name for name in EXTENSION_COLUMNS if name not in frame.columns]
    if missing:
        raise ExtensionComputeError("extension columns missing")
    frame = frame.loc[:, list(EXTENSION_COLUMNS)].copy()
    frame["ew_below_ma60"] = frame["ew_below_ma60"].map(_as_bool)
    dates = [_date(day) for day in frame.index]
    if dates != sorted(set(dates)) or any(day <= GOLD_END for day in dates):
        raise ExtensionComputeError("extension dates invalid")
    return frame.sort_index()


def _rows_equal(left: pd.Series, right: pd.Series) -> bool:
    if _as_bool(left["ew_below_ma60"]) != _as_bool(right["ew_below_ma60"]):
        return False
    if not _close_equal(left["close"], right["close"]):
        return False
    for name in ("breadth20", "ew_nav", "ew_ma60", "target_exposure"):
        if not _close_equal(left[name], right[name]):
            return False
    return True


def _close_equal(left, right) -> bool:
    left_n = _finite(left)
    right_n = _finite(right)
    if left_n is None and right_n is None:
        return True
    if left_n is None or right_n is None:
        return False
    return math.isclose(left_n, right_n, rel_tol=1e-9, abs_tol=1e-9)


def _write_extension(path: Path, frame: pd.DataFrame) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = frame.loc[:, list(EXTENSION_COLUMNS)].sort_index().copy()
    out.index = pd.DatetimeIndex(out.index)
    out.index.name = "datetime"
    tmp = path.with_name(path.name + ".tmp")
    out.to_csv(tmp, date_format="%Y-%m-%d", na_rep="")
    tmp.replace(path)


def _compute_row(
    stored: pd.DataFrame,
    date: str,
    *,
    calendar_dates: list[str],
    load_window_signals,
    load_index_close,
    lookback_sessions: int,
    policy: ExposurePolicy,
) -> pd.Series:
    if date not in calendar_dates:
        raise ExtensionComputeError(f"calendar missing {date}")
    index = calendar_dates.index(date)
    start_index = index - lookback_sessions + 1
    if start_index < 0:
        raise ExtensionComputeError("insufficient calendar lookback")
    start = calendar_dates[start_index]
    stamp = pd.Timestamp(date)
    prior = stored[stored.index < stamp]
    if prior.empty:
        raise ExtensionComputeError(f"no stored series before {date}")
    overlap = prior.index[-1]
    window = load_window_signals(start, date)
    if overlap not in window.index or stamp not in window.index:
        raise ExtensionComputeError(f"window missing overlap or {date}")
    stored_nav = _finite(stored.loc[overlap, "ew_nav"])
    window_nav = _finite(window.loc[overlap, "ew_nav"])
    window_new = _finite(window.loc[stamp, "ew_nav"])
    breadth = _finite(window.loc[stamp, "breadth20"])
    if stored_nav is None or window_nav is None or window_nav == 0 or window_new is None or breadth is None:
        raise ExtensionComputeError(f"non-finite scale inputs on {date}")
    ew_nav = window_new * (stored_nav / window_nav)
    history = [_finite(value) for value in prior["ew_nav"].tolist()[-59:]]
    if len(history) < 59 or any(value is None for value in history):
        raise ExtensionComputeError("insufficient ew_nav history for 60-day MA")
    ew_ma60 = (sum(history) + ew_nav) / 60
    ew_below = ew_nav < ew_ma60
    tail = prior.iloc[-(policy.recovery_closes - 1):][["ew_below_ma60", "breadth20"]].copy()
    added = pd.DataFrame(
        {"ew_below_ma60": [ew_below], "breadth20": [breadth]},
        index=pd.DatetimeIndex([stamp]),
    )
    signals = pd.concat([tail, added])
    signals["valid"] = True
    target = float(decide_exposure(signals, policy)["target_exposure"].iloc[-1])
    close = load_index_close(date)
    close_value = _finite(close)
    return pd.Series(
        {
            "breadth20": breadth,
            "ew_below_ma60": ew_below,
            "ew_nav": ew_nav,
            "ew_ma60": ew_ma60,
            "target_exposure": target,
            "close": close_value if close_value is not None else float("nan"),
        },
        name=stamp,
    )


def append_research_extension(
    *,
    gold_root: Path,
    extension_path: Path,
    business_date: str,
    calendar_dates: list[str],
    load_window_signals,
    load_index_close,
    lookback_sessions: int = 130,
    policy: ExposurePolicy | None = None,
) -> dict:
    policy = policy or ExposurePolicy()
    gold = load_gold_series(gold_root)
    if gold.empty:
        raise ExtensionComputeError("empty gold series")
    existing = load_extension_frame(extension_path)
    gold_cols = gold.loc[:, list(EXTENSION_COLUMNS)]
    stored = pd.concat([gold_cols, existing], axis=0).sort_index() if len(existing) else gold_cols
    calendar = [day for day in calendar_dates if day <= business_date]
    if not calendar or calendar[-1] != business_date:
        raise ExtensionComputeError("calendar last != business_date")
    pending = [day for day in calendar if day > GOLD_END]
    written: list[str] = []
    skipped: list[str] = []
    working = stored.copy()
    additions: list[pd.Series] = []
    for date in pending:
        computed = _compute_row(
            working, date,
            calendar_dates=calendar,
            load_window_signals=load_window_signals,
            load_index_close=load_index_close,
            lookback_sessions=lookback_sessions,
            policy=policy,
        )
        stamp = pd.Timestamp(date)
        if stamp in existing.index:
            if not _rows_equal(existing.loc[stamp], computed):
                raise ExtensionConflictError(f"extension conflict on {date}")
            skipped.append(date)
            continue
        written.append(date)
        additions.append(computed)
        working = pd.concat([working, computed.to_frame().T])
        working["ew_below_ma60"] = working["ew_below_ma60"].map(_as_bool)
    if additions:
        updated = pd.concat([existing, pd.DataFrame(additions)], axis=0) if len(existing) else pd.DataFrame(additions)
        _write_extension(extension_path, updated)
    return {"written": written, "skipped": skipped}
