"""Promote live TB382 equal-slot to execution s6 and seed the 仓位控制 benchmark."""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))

import copy
import hashlib
import json
import shutil
from pathlib import Path

import pandas as pd

from backtest.scripts.evaluate.exposure_decline_metrics import (
    load_index_close,
    score_decisions,
    score_policy,
)
from backtest.scripts.maintenance.experiment_archive import ensure_archive_directory_alias
from backtest.scripts.register.experiment_registry import (
    _atomic_write,
    append_registry,
    load_registry,
)

ROOT = Path(__file__).resolve().parents[3]
CANDIDATE = "topk-dropout/equal-slot-exposure-20261128"
BASELINE = "baseline/phase-m-v1-bt-v6"
EXPOSURE_BASELINE = "baseline/market-exposure-tb382"
PREV = "baseline/phase-m-v1-bt-v5"
S6_DIR = ROOT / "backtest/experiments/strategies/topk-dropout/tb382-equal-slot-s6"
E1_DIR = ROOT / "backtest/experiments/strategies/topk-dropout/market-exposure-tb382-e1"
SEEDS = [42, 1000, 2000, 3000, 4000]
GOLD = ROOT / "tests/live_trading/fixtures/market_exposure"
EXPOSURE_ARCHIVES = {
    "topk-dropout/market-exposure-20261125": "breadth3",
    "topk-dropout/breadth-tiers-20261126": "original",
    "topk-dropout/absolute-horizon-risk-20261126": "vote",
    "topk-dropout/trend-reentry-20261127": "parent",
    "topk-dropout/breadth-recovery3-exposure-20261127": None,
}
LIMITATION = (
    "历史选型窗口：2020-08-03~2026-11-26。s6 使用当前生产费率（买 9.54e-05、卖 0.0005954、最低 5 元）、"
    "risk_degree=1.0 由仓位规则给出 100%/38.2%，等槽新买+老仓等比。与 s5 的 0.00021/0.00071、risk=0.90、"
    "截止 2026-07-31 窗口不是同一口径。"
)


def _sha(path: Path) -> dict:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "path": path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path),
        "sha256": digest,
        "bytes": path.stat().st_size,
    }


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _signals() -> pd.DataFrame:
    frame = pd.read_csv(GOLD / "breadth_trend_20261126.csv", index_col=0, parse_dates=True)
    frame["valid"] = True
    return frame


def _decline_document(summary: dict, extra: dict | None = None) -> dict:
    return {
        "schema_version": 1,
        "label": "next_session_csi985_negative",
        "predicted_positive": "defensive",
        "evaluation_mode": "historical_selection_window",
        "seeds": SEEDS,
        "model_ref": "regime-adapt/m0-h20-t5h5-es-v1",
        "data_version": "2026-11-26",
        "backtest_window": ["2020-08-03", "2026-11-26"],
        "decline_detection": summary,
        **(extra or {}),
    }


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _seed_metadata(directory: Path, exp_id: str, *, title: str, experiment_type: str,
                   strategy_summary: dict, analysis: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "metadata.json"
    existing = json.loads(path.read_text()) if path.is_file() else {}
    metadata = {
        **existing,
        "schema_version": 2,
        "entity_type": "experiment",
        "exp_id": exp_id,
        "kind": "strategy",
        "track": "all_a",
        "role": "baseline",
        "title": title,
        "experiment_type": experiment_type,
        "archive_path": _rel(directory),
        "inventory_kind": "asset_snapshot",
        "registry_authority": "backtest/experiments/registry.jsonl",
        "strategy_summary": strategy_summary,
        "analysis": analysis,
        "phase": "S",
        "direction": "phase-m-v1-bt" if experiment_type == "strategy_backtest" else "market-exposure",
    }
    _write(path, metadata)


def _clear_logical_baseline() -> None:
    logical = ROOT / "backtest/experiments/strategies/baseline"
    if logical.exists():
        shutil.rmtree(logical)


def build_s6_portable() -> tuple[dict, Path, str, dict]:
    source = ROOT / f"backtest/experiments/strategies/{CANDIDATE}/metrics/evaluation.json"
    slots = ROOT / f"backtest/experiments/strategies/{CANDIDATE}/data/accounts/slots/metrics.json"
    report = ROOT / f"backtest/experiments/strategies/{CANDIDATE}/data/accounts/slots/report_normal.csv"
    yaml_src = ROOT / "backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_tb382_parity.yaml"
    html_src = ROOT / f"backtest/experiments/strategies/{CANDIDATE}/reports/detail.html"
    doc = json.loads(source.read_text())
    slots_metrics = json.loads(slots.read_text())
    ensemble = copy.deepcopy(doc["ensemble"])
    expected = slots_metrics["full_period"]["annualized_return"]
    if abs(ensemble["full_period"]["annualized_return"] - expected) > 1e-12:
        raise ValueError("s6 official ensemble is not the equal-slot account")
    dest = S6_DIR / "metrics/s6_tb382.json"
    html = _rel(S6_DIR / "reports/phase_m_v1_bt_v6.html")
    ensemble["method"] = "daily_zscore_mean"
    ensemble["portable_report"] = html
    portable = {
        "schema_version": 1,
        "model_ref": "regime-adapt/m0-h20-t5h5-es-v1",
        "model_baseline_version": "v2",
        "seeds": SEEDS,
        "data_version": "2026-11-27",
        "evaluation_mode": "historical_selection_window",
        "backtest_window": ["2020-08-03", "2026-11-26"],
        "account": 1000000,
        "fees": {
            "open_cost": 9.54e-05,
            "close_cost": 0.0005954,
            "min_cost": 5.0,
            "trade_unit": 100,
        },
        "universe_filter": {
            "st_filter": "daily",
            "st_daily": "scripts/data_collector/tushare/st_daily.csv",
            "min_amount": 10000000,
            "min_listing_days": 60,
            "min_recent_trading_days": 60,
        },
        "selection_limitation": LIMITATION,
        "ensemble": ensemble,
        "provenance": {
            "eval_json": _sha(source),
            "slots_metrics": _sha(slots),
            "report_csv": _sha(report),
            "parity_yaml": _sha(yaml_src),
            "promoted_from": CANDIDATE,
        },
    }
    dest.parent.mkdir(parents=True, exist_ok=True)
    config_dir = S6_DIR / "configs"
    config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(yaml_src, config_dir / "s6_tb382.yaml")
    reports = S6_DIR / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    if html_src.is_file():
        shutil.copy2(html_src, reports / "phase_m_v1_bt_v6.html")
    _write(dest, portable)
    _seed_metadata(
        S6_DIR, BASELINE,
        title="v2 Top5 × TB382 等槽 100%/38.2%（实盘费率）",
        experiment_type="strategy_backtest",
        strategy_summary={
            "name": "Top5换1·持1·F100 · TB382等槽",
            "description": "趋势＋广度 100%/38.2%、三日恢复、等槽新买+老仓等比。实盘费率；仓位规则给出 100%/38.2%。",
        },
        analysis={
            "conclusion": "用户于2026-11-29将实盘 TB382 等槽晋升为执行层 s6。全期扣费年化 29.71%，夏普 1.288，最大回撤 19.89%。",
            "evidence": ["metrics/s6_tb382.json", "configs/s6_tb382.yaml"],
            "limitations": LIMITATION,
            "review_status": "draft",
            "updated_at": "2026-11-29",
        },
    )
    return portable, dest, html, ensemble["full_period"]


def build_exposure_benchmark() -> tuple[dict, Path, dict]:
    close = load_index_close(GOLD / "sh000985_20261126.csv")
    from qlib.contrib.strategy.market_exposure import ExposurePolicy
    summary = score_policy(_signals(), close, ExposurePolicy())
    dest = E1_DIR / "metrics/decline-detection.json"
    document = _decline_document(summary, extra={
        "selection_limitation": "标签为次日中证全指收益<0；预测正类为防守。金标准信号 2020-08-03~2026-11-26。",
        "provenance": {
            "index": _sha(GOLD / "sh000985_20261126.csv"),
            "signals": _sha(GOLD / "breadth_trend_20261126.csv"),
            "decisions": _sha(GOLD / "decisions_defense382.csv"),
        },
        "policy": summary["policy"],
    })
    yaml_src = ROOT / "backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_tb382_parity.yaml"
    config_dir = E1_DIR / "configs"
    config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(yaml_src, config_dir / "tb382.yaml")
    _write(dest, document)
    _seed_metadata(
        E1_DIR, EXPOSURE_BASELINE,
        title="实盘 TB382：次日中证全指下跌判断",
        experiment_type="market_exposure",
        strategy_summary={
            "name": "TB382 下跌判断",
            "description": "次日中证全指收益<0 为下跌；预测正类为防守。恢复 3 日、广度阈值 0.40。",
        },
        analysis={
            "conclusion": "仓位控制实验以实盘趋势＋广度 100%/38.2%、三日恢复、阈值 0.40 为下跌判断对照。",
            "evidence": ["metrics/decline-detection.json"],
            "limitations": "召回=防守日覆盖的次日下跌比例；精确率=防守日后确实下跌的比例。晋升需 F1 提高且召回不低于对照 0.5 个百分点。",
            "review_status": "draft",
            "updated_at": "2026-11-29",
        },
    )
    return document, dest, summary


def _load_decisions(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, parse_dates=True)
    if "datetime" in frame.columns:
        frame = frame.set_index("datetime")
    elif frame.columns[0] not in {"raw_weak", "defensive", "target_exposure"}:
        frame = frame.set_index(frame.columns[0])
    frame.index = pd.DatetimeIndex(frame.index).tz_localize(None)
    return frame


def tag_exposure_archives(close: pd.Series) -> None:
    for exp_id, column in EXPOSURE_ARCHIVES.items():
        directory = ROOT / "backtest/experiments/strategies" / exp_id
        metadata_path = directory / "metadata.json"
        if not metadata_path.is_file():
            continue
        metadata = json.loads(metadata_path.read_text())
        metadata["experiment_type"] = "market_exposure"
        decisions = directory / "data/decisions.csv.gz"
        if not decisions.is_file():
            decisions = directory / "data/decisions.csv"
        if decisions.is_file():
            summary = score_decisions(_load_decisions(decisions), close, column=column)
            sidecar = directory / "metrics/decline-detection.json"
            extra = {"source_decisions": _sha(decisions)}
            if column:
                extra["source_column"] = column
            _write(sidecar, _decline_document(summary, extra=extra))
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _demote_s5(registry: Path) -> None:
    rows = load_registry(registry)
    latest = next((row for row in reversed(rows) if row.get("exp_id") == PREV), None)
    if latest is None or latest.get("current_bt") is not True:
        return
    demoted = copy.deepcopy(latest)
    demoted["current_bt"] = False
    demoted["date"] = "2026-11-29"
    demoted["note"] = "2026-11-29 由 s6（TB382 等槽）接替 current_bt；本行保留 s5 历史指标。"
    append_registry(registry, demoted)


def check_november_exposure_replay(registry: Path) -> None:
    """Protect later benchmark decisions before either November replay writes any assets."""
    if registry.exists() and any(
        row.get("report_kind") == "market_exposure_baseline" and row.get("date", "") > "2026-11-29"
        for row in load_registry(registry)
    ):
        raise ValueError("A later exposure benchmark is registered; replay the 2026-11-29 promotion in its historical checkout.")


def promote(repo_root: Path = ROOT) -> dict:
    repo_root = Path(repo_root).resolve()
    registry = repo_root / "backtest/experiments/registry.jsonl"
    check_november_exposure_replay(registry)
    if repo_root != ROOT:
        # The historical builders materialize their assets in the script's own checkout.
        check_november_exposure_replay(ROOT / "backtest/experiments/registry.jsonl")
    portable, portable_path, html, metrics = build_s6_portable()
    exposure_doc, exposure_path, decline = build_exposure_benchmark()
    close = load_index_close(GOLD / "sh000985_20261126.csv")
    tag_exposure_archives(close)
    _clear_logical_baseline()
    ensure_archive_directory_alias(repo_root, BASELINE, "strategy", atomic_writer=_atomic_write)
    ensure_archive_directory_alias(repo_root, EXPOSURE_BASELINE, "strategy", atomic_writer=_atomic_write)
    _demote_s5(registry)
    s6 = {
        "exp_id": BASELINE, "direction": "phase-m-v1-bt", "phase": "S", "date": "2026-11-29",
        "state": "completed", "report_kind": "phase_m_v1_bt_baseline", "bt_version": "v6",
        "current_bt": True, "display_name": "v2 Top5 × TB382 等槽 100%/38.2%（实盘费率）",
        "seeds": SEEDS, "model_ref": "regime-adapt/m0-h20-t5h5-es-v1", "model_baseline_version": "v2",
        "baseline_ref": "self", "promoted_from": CANDIDATE, "experiment_type": "strategy_backtest",
        "hypothesis": "用户于2026-11-29要求将实盘趋势＋广度 100%/38.2%、三日恢复、等槽新买+老仓等比晋升为执行层对照，并供后续回测沿用。",
        "eval_protocol": (
            "ensemble daily_zscore_mean | ExposureControlledTopk topk=5 n_drop=1 hold_thresh=1 "
            "force_sell_rank=100 TB382 equal-slot 100%/38.2% recovery=3 | market_cn | 日频ST+成交额+上市60+近60日成交 | "
            "等权全A | 2020-08-03~2026-11-26 | live fees 9.54e-05/0.0005954"
        ),
        "eval_output": _rel(portable_path),
        "portable_eval_output": _rel(portable_path),
        "source_eval_output": f"backtest/experiments/strategies/{CANDIDATE}/metrics/evaluation.json",
        "metrics_source": "ensemble", "metrics": copy.deepcopy(metrics),
        "evaluation_mode": "historical_selection_window", "note": LIMITATION,
        "detail_report": html, "comparison_baseline_ref": PREV,
        "configs": [_rel(S6_DIR / "configs/s6_tb382.yaml")],
    }
    exposure = {
        "exp_id": EXPOSURE_BASELINE, "direction": "market-exposure", "phase": "S", "date": "2026-11-29",
        "state": "completed", "report_kind": "market_exposure_baseline", "exposure_version": "e1",
        "current_exposure": True, "display_name": "实盘 TB382：次日中证全指下跌判断",
        "seeds": SEEDS, "model_ref": "regime-adapt/m0-h20-t5h5-es-v1", "baseline_ref": "self",
        "experiment_type": "market_exposure",
        "hypothesis": "仓位控制实验以实盘趋势＋广度 100%/38.2%、三日恢复、阈值 0.40 为下跌判断对照。",
        "eval_protocol": "label=next_session_csi985_negative | predicted=defensive | gold 2020-08-03~2026-11-26",
        "eval_output": _rel(exposure_path),
        "portable_eval_output": _rel(exposure_path),
        "metrics": {key: decline[key] for key in ("recall", "precision", "f1", "accuracy", "defensive_rate", "n")},
        "evaluation_mode": "historical_selection_window",
        "note": "召回=防守日覆盖的次日下跌比例；精确率=防守日后确实下跌的比例。晋升需 F1 提高且召回不低于对照 0.5 个百分点。",
        "detail_report": "backtest/experiments/reports/market_exposure_report.html",
        "configs": [_rel(E1_DIR / "configs/tb382.yaml")],
    }
    append_registry(registry, s6)
    append_registry(registry, exposure)
    return {
        "baseline": BASELINE,
        "exposure_baseline": EXPOSURE_BASELINE,
        "s6": metrics,
        "decline": {key: decline[key] for key in ("recall", "precision", "f1", "accuracy", "n")},
    }


def main() -> None:
    print(json.dumps(promote(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
