from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pandas as pd

EXPECTED_ROWS = 1532
BASE_DATE = "2020-08-03"
GOLD_END = "2026-11-26"
POLICY_ID = "trend_breadth_r3_100_382_v1"
SOURCE_ID = "research_gold_defense382"
FILES = (
    "breadth_trend_20261126.csv",
    "decisions_defense382.csv",
    "sh000985_20261126.csv",
)
EXTENSION_COLUMNS = (
    "breadth20",
    "ew_below_ma60",
    "ew_nav",
    "ew_ma60",
    "target_exposure",
    "close",
)
SIGNAL_COLUMNS = ("breadth20", "ew_below_ma60", "ew_nav", "ew_ma60")


class ResearchSeriesError(ValueError):
    pass


def _finite(value):
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    number = float(value)
    return number if math.isfinite(number) else None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dates(index) -> list[str]:
    return [str(day.date()) for day in index]


def _load_extension(path: Path | None) -> pd.DataFrame | None:
    if path is None:
        return None
    path = Path(path)
    if not path.is_file():
        return None
    try:
        frame = pd.read_csv(path, index_col=0, parse_dates=True)
    except (OSError, ValueError, pd.errors.ParserError) as exc:
        raise ResearchSeriesError("extension unreadable") from exc
    if frame.empty:
        return None
    missing = [name for name in EXTENSION_COLUMNS if name not in frame.columns]
    if missing:
        raise ResearchSeriesError("extension columns missing")
    dates = _dates(frame.index)
    if dates != sorted(set(dates)) or any(day <= GOLD_END for day in dates):
        raise ResearchSeriesError("extension dates invalid")
    return frame.loc[:, list(EXTENSION_COLUMNS)]


def load_research_series(root: Path, extension_path: Path | None = None) -> dict:
    root = Path(root)
    try:
        manifest = json.loads((root / "SOURCES.json").read_text())["files"]
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        raise ResearchSeriesError("research series manifest unreadable") from exc
    for name in FILES:
        path = root / name
        if not path.is_file():
            raise ResearchSeriesError(f"missing {name}")
        expected = (manifest.get(name) or {}).get("sha256")
        actual = _sha256(path)
        if expected != actual:
            raise ResearchSeriesError(f"sha256 mismatch: {name}")
    signals = pd.read_csv(root / FILES[0], index_col=0, parse_dates=True)
    decisions = pd.read_csv(root / FILES[1], index_col=0, parse_dates=True)
    bench = pd.read_csv(root / FILES[2], index_col=0, parse_dates=True)
    if not signals.index.equals(decisions.index) or not signals.index.equals(bench.index):
        raise ResearchSeriesError("research series dates misaligned")
    dates = _dates(signals.index)
    if dates[0] != BASE_DATE:
        raise ResearchSeriesError("unexpected research start")
    gold_sha = (manifest.get("decisions_defense382.csv") or {}).get("sha256")
    if gold_sha == "3ff11169ffe4da506713c2eb5324dab709a04f987e0eacf81cfb50f18a6be792" and len(dates) != EXPECTED_ROWS:
        raise ResearchSeriesError("unexpected research row count")
    extension = _load_extension(Path(extension_path) if extension_path is not None else None)
    if extension is not None:
        gold_dates = set(dates)
        extra_dates = _dates(extension.index)
        if any(day in gold_dates for day in extra_dates):
            raise ResearchSeriesError("extension dates invalid")
        signals = pd.concat([signals.loc[:, list(SIGNAL_COLUMNS)], extension.loc[:, list(SIGNAL_COLUMNS)]])
        decisions = pd.concat([
            decisions[["defense382"]],
            extension[["target_exposure"]].rename(columns={"target_exposure": "defense382"}),
        ])
        bench = pd.concat([bench[["close"]], extension[["close"]]])
        dates = _dates(signals.index)
        if dates != sorted(set(dates)):
            raise ResearchSeriesError("extension dates invalid")
    closes = bench["close"].reindex(signals.index)
    base_close = _finite(closes.iloc[0]) if dates[0] == BASE_DATE else None
    if base_close is None or base_close <= 0:
        benchmark_nav = [None] * len(dates)
        base_close = None
    else:
        benchmark_nav = [
            None if _finite(value) is None else _finite(value) / base_close for value in closes.tolist()
        ]
    if len(dates) < 1:
        raise ResearchSeriesError("empty research series")
    return {
        "source": SOURCE_ID,
        "policy_id": POLICY_ID,
        "start": dates[0],
        "end": dates[-1],
        "base_date": BASE_DATE,
        "base_close": base_close,
        "benchmark": "SH000985",
        "benchmark_name": "中证全指",
        "dates": dates,
        "target_exposure": [_finite(v) for v in decisions["defense382"].tolist()],
        "breadth20": [_finite(v) for v in signals["breadth20"].tolist()],
        "breadth_threshold": 0.4,
        "ew_nav": [_finite(v) for v in signals["ew_nav"].tolist()],
        "ew_ma60": [_finite(v) for v in signals["ew_ma60"].tolist()],
        "benchmark_nav": benchmark_nav,
    }
