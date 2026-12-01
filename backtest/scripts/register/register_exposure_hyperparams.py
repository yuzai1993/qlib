"""Register the 2026-11-29 exposure hyperparameter grid and optionally promote e2."""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))

import copy
import json
import shutil
from pathlib import Path

from backtest.scripts.evaluate.exposure_decline_metrics import LABEL_ID
from backtest.scripts.evaluate.run_exposure_hyperparams import run_grid
from backtest.scripts.register.experiment_registry import append_registry, load_registry
from backtest.scripts.register.promote_bt_v6_tb382 import check_november_exposure_replay

ROOT = Path(__file__).resolve().parents[3]
EXP_ID = "topk-dropout/exposure-hyperparams-20261129"
ARCHIVE = ROOT / "backtest/experiments/strategies" / EXP_ID
SEEDS = [42, 1000, 2000, 3000, 4000]
E1 = "baseline/market-exposure-tb382"
E2 = "baseline/market-exposure-e2"
E2_DIR = ROOT / "backtest/experiments/strategies/topk-dropout/market-exposure-e2"


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def register(grid: dict | None = None) -> dict:
    registry = ROOT / "backtest/experiments/registry.jsonl"
    check_november_exposure_replay(registry)
    grid_path = ARCHIVE / "metrics/grid.json"
    result = grid or run_grid(grid_path, protocol=LABEL_ID)
    winner = result["winner"]
    live = result["benchmark"]
    promoted = bool(result["promoted"])
    document = {
        "schema_version": 1,
        "evaluation_mode": "historical_selection_window",
        "seeds": SEEDS,
        "model_ref": "regime-adapt/m0-h20-t5h5-es-v1",
        "data_version": "2026-11-26",
        "backtest_window": ["2020-08-03", "2026-11-26"],
        "label": "next_session_csi985_negative",
        "predicted_positive": "defensive",
        "decline_detection": {**{k: winner[k] for k in (
            "n", "tp", "fp", "tn", "fn", "recall", "precision", "f1",
            "accuracy", "defensive_rate", "positive_rate",
        )}, "n_days": int(winner["n"]), "policy": {
            "recovery_closes": winner["recovery_closes"],
            "breadth_threshold": winner["breadth_threshold"],
        }},
        "grid": result,
        "promoted": promoted,
    }
    eval_path = ARCHIVE / "metrics/evaluation.json"
    _write(eval_path, document)
    _write(ARCHIVE / "metrics/decline-detection.json", document)
    yaml_src = ROOT / "backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_tb382_parity.yaml"
    config_dir = ARCHIVE / "configs"
    config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(yaml_src, config_dir / "tb382.yaml")
    text = yaml_src.read_text()
    text = text.replace("recovery_closes: 3", f"recovery_closes: {winner['recovery_closes']}")
    text = text.replace("breadth_threshold: 0.4", f"breadth_threshold: {winner['breadth_threshold']}")
    (config_dir / "winner.yaml").write_text(text)
    conclusion = (
        f"网格 recovery∈{{1,2,3}} × 广度阈值∈{{0.30,0.35,0.38,0.40,0.45,0.50}}。"
        f"对照 r3/t0.40：F1={live['f1']:.3f} 召回={live['recall']:.3f}。"
        f"最优 {winner['id']}：F1={winner['f1']:.3f} 召回={winner['recall']:.3f}。"
        + ("已超越对照并晋升仓位控制 benchmark。" if promoted else "未同时满足 F1 提高且召回不低于对照 0.5 个百分点，不晋升。")
    )
    _write(ARCHIVE / "metadata.json", {
        "schema_version": 2,
        "entity_type": "experiment",
        "exp_id": EXP_ID,
        "kind": "strategy",
        "track": "all_a",
        "role": "experiment",
        "title": "仓位控制超参：恢复天数 × 广度阈值",
        "experiment_type": "market_exposure",
        "archive_path": _rel(ARCHIVE),
        "inventory_kind": "asset_snapshot",
        "registry_authority": "backtest/experiments/registry.jsonl",
        "phase": "S",
        "direction": "market-exposure",
        "analysis": {
            "conclusion": conclusion,
            "evidence": ["metrics/grid.json", "metrics/evaluation.json"],
            "limitations": "标签为次日中证全指收益<0；防守仓位档位不进入下跌 F1。未改动实盘 YAML。",
            "review_status": "draft",
            "updated_at": "2026-11-29",
        },
    })
    event = {
        "exp_id": EXP_ID, "direction": "market-exposure", "phase": "S", "date": "2026-11-29",
        "state": "completed", "report_kind": "market_exposure", "display_name": "仓位控制超参：恢复天数 × 广度阈值",
        "seeds": SEEDS, "model_ref": "regime-adapt/m0-h20-t5h5-es-v1", "baseline_ref": E1,
        "experiment_type": "market_exposure",
        "hypothesis": "更短恢复窗口或不同广度阈值，能否在不损失召回的前提下提高次日下跌 F1。",
        "eval_protocol": "label=next_session_csi985_negative | predicted=defensive | gold 2020-08-03~2026-11-26 | grid recovery×threshold",
        "eval_output": _rel(eval_path),
        "portable_eval_output": _rel(eval_path),
        "metrics": {key: winner[key] for key in ("recall", "precision", "f1", "accuracy", "defensive_rate", "n")},
        "evaluation_mode": "historical_selection_window",
        "conclusion": conclusion,
        "note": result["selection_rule"],
        "detail_report": "backtest/experiments/reports/market_exposure_report.html",
        "configs": [_rel(config_dir / "winner.yaml")],
        "promoted": promoted,
        "winner_id": winner["id"],
    }
    append_registry(registry, event)
    if promoted:
        _promote_e2(registry, result, document)
    return {"exp_id": EXP_ID, "promoted": promoted, "winner": winner, "benchmark": live}


def _promote_e2(registry: Path, result: dict, document: dict) -> None:
    rows = load_registry(registry)
    latest = next((row for row in reversed(rows) if row.get("exp_id") == E1), None)
    if latest and latest.get("current_exposure") is True:
        demoted = copy.deepcopy(latest)
        demoted["current_exposure"] = False
        demoted["date"] = "2026-11-29"
        demoted["note"] = "2026-11-29 由超参最优接替 current_exposure。"
        append_registry(registry, demoted)
    winner = result["winner"]
    E2_DIR.mkdir(parents=True, exist_ok=True)
    dest = E2_DIR / "metrics/decline-detection.json"
    _write(dest, document)
    (E2_DIR / "configs").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ARCHIVE / "configs/winner.yaml", E2_DIR / "configs/winner.yaml")
    _write(E2_DIR / "metadata.json", {
        "schema_version": 2,
        "entity_type": "experiment",
        "exp_id": E2,
        "kind": "strategy",
        "track": "all_a",
        "role": "baseline",
        "title": f"仓位控制 e2 · {winner['id']}",
        "experiment_type": "market_exposure",
        "archive_path": _rel(E2_DIR),
        "inventory_kind": "asset_snapshot",
        "registry_authority": "backtest/experiments/registry.jsonl",
        "phase": "S",
        "direction": "market-exposure",
        "strategy_summary": {
            "name": f"{winner['id']} 下跌判断",
            "description": f"恢复 {winner['recovery_closes']} 日、广度阈值 {winner['breadth_threshold']}。",
        },
        "analysis": {
            "conclusion": f"超参最优 {winner['id']} 的下跌 F1 超过实盘 TB382，晋升为仓位控制对照。",
            "evidence": ["metrics/decline-detection.json"],
            "limitations": "未切换实盘 YAML。执行层 s6 是否替换另看出 v2 回测。",
            "review_status": "draft",
            "updated_at": "2026-11-29",
        },
    })
    from backtest.scripts.maintenance.experiment_archive import ensure_archive_directory_alias
    from backtest.scripts.register.experiment_registry import _atomic_write
    ensure_archive_directory_alias(ROOT, E2, "strategy", atomic_writer=_atomic_write)
    append_registry(registry, {
        "exp_id": E2, "direction": "market-exposure", "phase": "S", "date": "2026-11-29",
        "state": "completed", "report_kind": "market_exposure_baseline", "exposure_version": "e2",
        "current_exposure": True, "display_name": f"超参最优 {winner['id']}：次日中证全指下跌判断",
        "seeds": SEEDS, "model_ref": "regime-adapt/m0-h20-t5h5-es-v1", "baseline_ref": "self",
        "promoted_from": EXP_ID, "experiment_type": "market_exposure",
        "hypothesis": "更短恢复或不同阈值可提高下跌 F1 且召回不差于实盘 TB382。",
        "eval_protocol": "label=next_session_csi985_negative | predicted=defensive | gold 2020-08-03~2026-11-26",
        "eval_output": _rel(dest),
        "portable_eval_output": _rel(dest),
        "metrics": {key: winner[key] for key in ("recall", "precision", "f1", "accuracy", "defensive_rate", "n")},
        "evaluation_mode": "historical_selection_window",
        "detail_report": "backtest/experiments/reports/market_exposure_report.html",
        "configs": [_rel(E2_DIR / "configs/winner.yaml")],
    })


def main() -> None:
    print(json.dumps(register(), ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
