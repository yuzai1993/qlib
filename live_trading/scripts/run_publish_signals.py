#!/usr/bin/env python3
"""生成并发布 QMT 交易信号批次。

用法：
    python live_trading/scripts/run_publish_signals.py \
        --config csi1000_b6m_b2s_postclose --trade-date 2026-08-03 \
        [--dry-run]

流程（设计文档 §7.1）：
    qlib init → 预测 signal_date 分数 → 读取 live 持仓 → TopkDropout 意图
    → OrderPlanner → SignalPublisher 原子发布到 {bridge_root}/inbox/

账户模式由 QMT 端决定；本脚本只生成并发布可审计信号批次。
"""

import argparse
import dataclasses
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from live_trading.modules.code_map import qmt_to_qlib
from live_trading.modules.backtest_parity import validate_configured_backtest
from live_trading.modules.execution_profile import get_execution_profile
from live_trading.modules.execution_state import (
    validate_identifier,
)
from live_trading.modules.fill_importer import LiveRecorder
from live_trading.modules.live_config import load_live_config
from live_trading.modules.market_exposure_live import (
    resolve_live_exposure, exposure_audit_payload, write_exposure_audit, annotate_filter_audit,
)
from live_trading.modules.order_planner import OrderPlanner
from live_trading.modules.signal_publisher import SignalPublisher
from live_trading.modules.strategy_lock import strategy_lock, StrategyLockError
from live_trading.modules.signal_schema import (
    BatchHeader,
    compute_checksum,
    validate_batch,
)
from qlib.contrib.strategy.topk_dropout import stable_rank_scores

_TUSHARE_DIR = PROJECT_ROOT / "scripts" / "data_collector" / "tushare"
if str(_TUSHARE_DIR) not in sys.path:
    sys.path.insert(0, str(_TUSHARE_DIR))
from st_calendar import load_daily, st_symbols_on  # noqa: E402

logger = logging.getLogger("live_trading.publish")

CONFIGS_DIR = PROJECT_ROOT / "live_trading" / "configs"


def calculate_account_value(
    cash: float,
    positions: dict,
    prices: dict,
    value_adjustment: float = 0.0,
) -> float:
    """Economic NAV used for target sizing; cash remains spendable cash."""
    return (
        float(cash)
        + float(value_adjustment)
        + sum(
            p["shares"] * prices.get(instrument, 0.0)
            for instrument, p in positions.items()
        )
    )


def get_price_instruments(scores, current_positions: dict, topk: int) -> list:
    """Return the deterministic candidate/holding universe needing prices."""
    candidates = stable_rank_scores(scores).head(topk * 2).index
    return sorted(set(candidates) | set(current_positions))


def publish_recorded_plan(recorder, publisher, header, orders, *, before_exposure=None):
    """Validate, durably record, then make a batch visible to QMT."""
    order_lines = [order.to_json_line() for order in orders]
    validated_header = dataclasses.replace(
        header,
        order_count=len(orders),
        checksum=compute_checksum(order_lines),
    )
    validate_batch(validated_header, orders)
    publisher.ensure_publishable(validated_header, orders)
    recorder.record_publish_plan(validated_header, orders)
    if before_exposure is None:
        return publisher.publish(validated_header, orders)
    return publisher.publish(validated_header, orders, before_exposure=before_exposure)


# The Windows relay task starts at 14:54:54 and binds the first batch it sees
# for the day into a journal; a later swap is rejected as "batch changed".
REPLACE_DEADLINE = "14:50:00"
SHANGHAI = ZoneInfo("Asia/Shanghai")


def write_replacement_audit(destination, payload) -> None:
    """First write wins so a retry cannot rewrite who replaced what and why."""
    destination = Path(destination)
    if destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def ensure_replaceable_batch(
    recorder, bridge_root, *, source_batch_id: str, batch_id: str,
    strategy_id: str, trade_date: str, now: datetime, reason,
) -> bool:
    """Fail closed unless the source batch is a wholly unclaimed same-session plan.

    Returns True when the swap already happened (an exact retry after the
    source was archived and superseded by this replacement).
    """
    if not isinstance(reason, str) or not reason.strip():
        raise SystemExit("--replace-unclaimed requires --replace-reason")
    validate_identifier(source_batch_id, "replace-unclaimed batch_id")
    if source_batch_id == batch_id:
        raise SystemExit("--replace-unclaimed must name a different batch; use another --seq")
    deadline = datetime.fromisoformat(f"{trade_date}T{REPLACE_DEADLINE}+08:00")
    if now >= deadline:
        raise SystemExit(
            f"refusing replacement at {now.isoformat()}: the relay may already have "
            f"bound {source_batch_id}; deadline {deadline.isoformat()}"
        )
    source = recorder.get_batch(source_batch_id)
    if source is None:
        raise SystemExit(f"unknown source batch {source_batch_id}")
    if source["trade_date"] != trade_date:
        raise SystemExit(f"source batch trade_date {source['trade_date']} != {trade_date}")
    if (source.get("strategy_id") or strategy_id) != strategy_id:
        raise SystemExit("source batch belongs to another strategy")
    if (source.get("mode") or "LIVE") != "LIVE":
        raise SystemExit("only LIVE batches can be replaced by the publisher")
    if recorder.get_fills(source_batch_id):
        raise SystemExit(f"source batch {source_batch_id} already has fill receipts")
    superseded_by = source.get("superseded_by")
    if superseded_by and superseded_by != batch_id:
        raise SystemExit(f"source batch already superseded by {superseded_by}")

    root = Path(bridge_root)
    names = [f"signal_{source_batch_id}.jsonl", f"signal_{source_batch_id}.done"]
    for directory in ("processing", "archive"):
        claimed = [name for name in names if (root / directory / name).exists()]
        if claimed:
            raise SystemExit(f"source batch already claimed: {directory}/{claimed}")
    for receipt in (f"fills_{source_batch_id}.jsonl", f"fills_{source_batch_id}.done"):
        for directory in ("archive", "outbox", "outbound"):
            if (root / directory / receipt).exists():
                raise SystemExit(f"source batch already produced receipts: {directory}/{receipt}")

    visible = all((root / "inbox" / name).is_file() for name in names)
    archived = all((root / "archive" / "superseded" / name).is_file() for name in names)
    if visible == archived:
        raise SystemExit(
            "source batch must be exactly one complete pair in inbox/ or archive/superseded/"
        )
    if archived and superseded_by != batch_id:
        raise SystemExit("archived source batch is not linked to this replacement")
    if visible and superseded_by:
        raise SystemExit("visible source batch is already superseded in the ledger")

    prefix = f"signal_{trade_date.replace('-', '')}_{strategy_id}_"
    allowed = set(names) | {f"signal_{batch_id}.jsonl", f"signal_{batch_id}.done"}
    inbox = root / "inbox"
    if inbox.is_dir():
        unexpected = sorted(
            path.name for path in inbox.iterdir()
            if path.name.startswith(prefix) and path.name not in allowed
        )
        if unexpected:
            raise SystemExit(f"unexpected same-session artifacts in inbox: {unexpected}")
    return archived


def archive_and_supersede(recorder, bridge_root, source_batch_id: str, batch_id: str):
    """Hide the source pair (done marker first), then link it in the ledger."""
    root = Path(bridge_root)
    inbox = root / "inbox"
    archive = root / "archive" / "superseded"
    archive.mkdir(parents=True, exist_ok=True)
    for suffix in (".done", ".jsonl"):
        source = inbox / f"signal_{source_batch_id}{suffix}"
        if source.exists():
            os.replace(source, archive / source.name)
    recorder.supersede_batch(source_batch_id, batch_id)


def ensure_prior_live_batches_terminal(
    recorder, trade_date: str, strategy_id: str | None = None,
) -> None:
    """Refuse a new LIVE plan while an earlier live batch is unreconciled."""
    blockers = recorder.get_unreconciled_active_live_batches_before(
        trade_date, strategy_id=strategy_id,
    )
    if not blockers:
        return
    details = ", ".join(
        f"{batch['batch_id']} "
        f"({batch['planned_orders'] - batch['terminal_orders']} missing)"
        for batch in blockers
    )
    raise SystemExit(
        "refusing LIVE publish: import/reconcile prior fills first: " + details
    )


def ensure_no_failed_prior_sells(recorder, trade_date: str) -> None:
    blockers = recorder.get_failed_live_sells_before(trade_date)
    if not blockers:
        return
    details = ", ".join(
        f"{row['client_order_id']}={row['status']}" for row in blockers
    )
    raise SystemExit(
        "refusing LIVE publish: failed prior SELL requires reconciliation: "
        + details
    )


def ensure_execution_is_active(recorder, strategy_id: str, mode: str) -> None:
    """Reject a durable pause before a LIVE plan can reach the journal/inbox."""
    # Kept as a compatibility no-op.  Publication is intentionally not
    # gated by the operator state; the QMT instance is the execution switch.
    return


def write_audit_preview(
    destination: Path,
    *,
    strategy_id: str,
    signal_date: str,
    trade_date: str,
    current_positions: dict,
    orders: list,
    generated_at: str | None = None,
    netting_estimate: list | None = None,
    exposure: dict | None = None,
) -> None:
    """Atomically write an evidence-only plan without creating a batch or inbox file."""
    rendered_orders = [json.loads(order.to_json_line()) for order in orders]
    payload = {
        "strategy_id": strategy_id,
        "signal_date": signal_date,
        "trade_date": trade_date,
        "generated_at": generated_at or datetime.now().astimezone().isoformat(
            timespec="seconds",
        ),
        "current_positions": current_positions,
        "order_count": len(rendered_orders),
        "buy_count": sum(order["side"] == "BUY" for order in rendered_orders),
        "sell_count": sum(order["side"] == "SELL" for order in rendered_orders),
        "orders": rendered_orders,
    }
    if netting_estimate:
        payload["netting_estimate"] = netting_estimate
    if exposure is not None:
        payload["exposure"] = exposure
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()


def parse_args():
    p = argparse.ArgumentParser(description="Publish QMT signal batch")
    p.add_argument("--config", required=True, help="live config id (configs/*.yaml)")
    p.add_argument("--trade-date", required=True, help="planned execution date YYYY-MM-DD")
    p.add_argument("--seq", type=int, default=1, help="batch seq of the day")
    p.add_argument("--dry-run", action="store_true", help="print orders, do not write files")
    p.add_argument("--exposure-override", type=float, default=None,
                   help="use a frozen exposure level only when market signal computation fails")
    p.add_argument("--override-reason", default=None, help="required reason for exposure override")
    p.add_argument(
        "--reuse-predictions",
        action="store_true",
        help="reuse saved signal_date scores; do not run models again",
    )
    p.add_argument(
        "--audit-preview", type=Path, default=None,
        help="atomically write an evidence-only proposed plan (implies --dry-run)",
    )
    p.add_argument(
        "--replace-unclaimed", default=None, metavar="BATCH_ID",
        help="archive this unclaimed same-session batch and supersede it with the new one",
    )
    p.add_argument("--replace-reason", default=None, help="required reason for --replace-unclaimed")
    return p.parse_args()


def to_strategy_positions(qmt_positions: dict) -> dict:
    """Map durable QMT positions to strategy metadata without dropping age."""
    return {
        qmt_to_qlib(code): {
            "shares": position["shares"],
            "cost_price": position["avg_cost"],
            "opened_trade_date": position.get("opened_trade_date"),
        }
        for code, position in qmt_positions.items()
    }


def resolve_signal_calendar(
    calendar,
    trade_date: str,
    next_open_resolver=None,
) -> tuple[str, list[str]]:
    """Return the latest local signal session before a validated target."""
    import pandas as pd

    sessions = sorted({pd.Timestamp(value) for value in calendar})
    target = pd.Timestamp(trade_date)
    prior = [value for value in sessions if value < target]
    if not prior:
        raise SystemExit(f"no trading day before {trade_date} in calendar")
    signal_date = prior[-1].strftime("%Y-%m-%d")
    if next_open_resolver is not None:
        expected = next_open_resolver(signal_date)
        if expected != trade_date:
            raise SystemExit(
                f"trade_date {trade_date} is not the next open trading day "
                f"after signal_date {signal_date} (expected {expected})"
            )
    return signal_date, [
        value.strftime("%Y-%m-%d") for value in sessions if value < target
    ]


def resolve_publish_calendar(config, trade_date: str):
    """初始化 qlib，只解析 signal_date，不跑模型。"""
    import qlib
    from qlib.data import D

    qlib.init(
        provider_uri=str(Path(config["data"]["qlib_dir"]).expanduser()),
        region=config["data"]["region"],
    )
    from live_trading.scripts.next_trade_date import next_open_date

    return resolve_signal_calendar(
        D.calendar(end_time=trade_date),
        trade_date,
        next_open_resolver=next_open_date,
    )


def load_saved_prediction_scores(recorder, signal_date: str):
    """把已落库的 signal_date 分数还原成 Series。缺失则 fail-closed。"""
    raw = recorder.get_predictions_by_date(signal_date)
    if not raw:
        raise SystemExit(f"no saved predictions for signal_date {signal_date}")
    return pd.Series(
        {instrument: float(row["score"]) for instrument, row in raw.items()},
        dtype=float,
    )


def get_signal_date_and_scores(config, trade_date: str):
    """初始化 qlib，取 trade_date 前最后一个交易日的预测分数。"""
    signal_date, trade_dates = resolve_publish_calendar(config, trade_date)
    from live_trading.modules.signal_generator import SignalGenerator
    gen = SignalGenerator(config, PROJECT_ROOT)
    scores = gen.predict(signal_date, allow_stale=False)
    return signal_date, scores, trade_dates


def get_prev_close(config, instruments: list, signal_date: str) -> dict:
    """取 signal_date 的未复权收盘价（下单限价基准）。"""
    from qlib.data import D
    if not instruments:
        return {}
    # $close 为复权价，$close/$factor 才是真实价格
    df = D.features(
        instruments, ["$close/$factor"],
        start_time=signal_date, end_time=signal_date,
    )
    result = {}
    for (inst, _dt), row in df.iterrows():
        result[inst] = float(row.iloc[0])
    return result


def build_order_planner(config: dict, execution_profile=None, *, exposure_cap=None) -> OrderPlanner:
    """Bind generic strategy orders to the selected broker profile."""
    live_cfg = config["live"]
    profile = execution_profile or get_execution_profile(
        live_cfg["execution_session"],
    )
    return OrderPlanner({
        "max_orders_per_day": live_cfg["max_orders_per_day"],
        "trade_unit": config["exchange"]["trade_unit"],
        "execution_session": profile.name,
        "signal_price_type": profile.signal_price_type,
        "execution_policy": config.get("strategy", {}).get("execution_policy"),
        "max_positions": config.get("strategy", {}).get("max_positions", 0),
        "cash_risk_degree": config.get("strategy", {}).get("risk_degree", 0.0),
        "exposure_cap": exposure_cap or 0.0,
    })


def resolve_st_daily_path() -> Path:
    override = os.environ.get("QLIB_ST_DAILY")
    if override:
        return Path(override).expanduser()
    return PROJECT_ROOT / "scripts" / "data_collector" / "tushare" / "st_daily.csv"


def load_st_daily_or_exit(path: Path | None = None) -> pd.DataFrame:
    daily_path = path or resolve_st_daily_path()
    if not daily_path.is_file():
        raise SystemExit("ST daily index missing; run st_calendar.py update")
    return load_daily(daily_path)


def apply_st_daily(scores, daily, as_of):
    as_of = pd.Timestamp(as_of).strftime("%Y-%m-%d")
    if daily is None or daily.empty or str(daily["date"].max()) < as_of:
        raise SystemExit(
            f"st_daily covers up to {'<empty>' if daily is None or daily.empty else daily['date'].max()}, "
            f"signal_date={as_of}; run st_calendar.py update"
        )
    if not isinstance(scores, pd.Series):
        scores = pd.Series(scores, dtype=float)
    banned = st_symbols_on(daily, as_of)
    out = scores.astype(float).copy()
    out.loc[out.index.astype(str).str.upper().isin(banned)] = np.nan
    return out


def reconcile_cohort_state(recorder, broker_positions: dict, horizon: int):
    """发布前把分层账本对齐券商持仓，并**立即写回**。

    写回是必需的：次日回执导入时 settle 必须作用在同一个已对齐的账本上，
    否则弹出的到期层与发布时看到的不是同一层。
    """
    from live_trading.modules.cohort_store import reconciled_state

    state, absorbed = reconciled_state(
        recorder.load_cohort_state(), broker_positions, horizon=horizon,
    )
    recorder.save_cohort_state(state)
    if absorbed:
        logger.warning(
            "absorbed broker share excess into ledger: %s", absorbed,
        )
    return state


def netting_preview(orders: list, close_prices: dict, trade_unit: int) -> list:
    """审计预览：估算 bridge 侧抵销结果。

    B_est 用 T 日收盘价估算，**只是估计值**——权威记录是 bridge 提交前写的
    LADDER_NET 事件，它用当日实际收盘价。本函数仅供发布前 sanity check。
    """
    sells = {
        order["instrument"]: int(order["target_shares"])
        for order in orders if order["direction"] == "SELL"
    }
    rows = []
    for order in orders:
        if order["direction"] != "BUY":
            continue
        code = order["instrument"]
        if code not in sells:
            continue
        price = close_prices.get(code)
        if price is None or float(price) <= 0:
            continue
        value = float(order["target_value"])
        b_est = int(value / float(price) // trade_unit) * trade_unit
        rows.append({
            "stock_code": code,
            "S": sells[code],
            "V": value,
            "B_est": b_est,
            "net_est": b_est - sells[code],
            "estimate": True,
        })
    return rows


def main():
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    config_id = validate_identifier(args.config, "config")
    config_path = CONFIGS_DIR / f"{config_id}.yaml"
    config = load_live_config(config_path, PROJECT_ROOT)
    live_cfg = config["live"]
    if live_cfg.get("kind", "STRATEGY") != "STRATEGY":
        raise SystemExit("generic signal publisher only supports STRATEGY configs")
    strategy_id = validate_identifier(live_cfg["strategy_id"], "strategy_id")
    try:
        with strategy_lock(strategy_id, PROJECT_ROOT / "live_trading" / ".locks"):
            return _publish(args, config, strategy_id)
    except StrategyLockError as exc:
        logger.error("%s", exc)
        raise SystemExit(75) from exc


def _publish(args, config, strategy_id):
    live_cfg = config["live"]
    parity_path = validate_configured_backtest(config, PROJECT_ROOT)
    logger.info("Live/Backtest parity gate passed: %s", parity_path)
    execution_profile = get_execution_profile(live_cfg["execution_session"])

    trade_date = args.trade_date
    batch_id = f"{trade_date.replace('-', '')}_{strategy_id}_{args.seq:03d}"
    preview_only = args.dry_run or args.audit_preview is not None

    recorder = LiveRecorder(
        str(PROJECT_ROOT / config["storage"]["db_path"]),
        fees=config.get("fees"),
        opening_cash=config.get("account", {}).get("opening_cash"),
        opening_value_adjustment=config.get("account", {}).get(
            "opening_value_adjustment"
        ),
        read_only=preview_only,
        strategy_id=strategy_id,
    )

    replace_source = getattr(args, "replace_unclaimed", None)
    if replace_source is not None:
        ensure_replaceable_batch(
            recorder, live_cfg["bridge_root"], source_batch_id=replace_source,
            batch_id=batch_id, strategy_id=strategy_id, trade_date=trade_date,
            now=datetime.now(SHANGHAI), reason=getattr(args, "replace_reason", None),
        )
        logger.info("replacement preflight passed: %s -> %s", replace_source, batch_id)

    # Reconciliation helpers remain available to operators and monitors, but
    # do not block publication; QMT controls whether to consume the batch.

    # 1. 预测分数
    filter_stats = None
    reuse_predictions = bool(getattr(args, "reuse_predictions", False))
    if reuse_predictions:
        signal_date, trade_dates = resolve_publish_calendar(config, trade_date)
        scores = load_saved_prediction_scores(recorder, signal_date)
        banned = ()
        logger.info(
            "reusing %d saved prediction scores for %s",
            len(scores), signal_date,
        )
    else:
        signal_date, scores, trade_dates = get_signal_date_and_scores(
            config, trade_date
        )
        st_daily = load_st_daily_or_exit()
        universe_spec = config.get("universe_filter")
        if universe_spec:
            # build_keep_mask 已含同一份 st_daily.csv 的日频 ST 判定，
            # 再叠 apply_st_daily 就是两处各判一次。
            from live_trading.modules.universe_gate import filter_scores

            scores, filter_stats = filter_scores(
                scores,
                signal_date=signal_date,
                raw_spec=universe_spec,
                project_root=PROJECT_ROOT,
            )
            banned = ()
            logger.info("universe filter stats: %s", filter_stats)
        else:
            scores = apply_st_daily(scores, st_daily, signal_date)
            banned = st_symbols_on(st_daily, signal_date)
            logger.info(
                "signal_date=%s, scored %d instruments, ST daily banned %d",
                signal_date, len(scores), len(banned),
            )
        # 持久化全市场分数供监控查询（dry-run 不落库）
        if not preview_only:
            saved = recorder.save_predictions(signal_date, scores)
            logger.info("saved %d prediction scores for %s", saved, signal_date)

    exposure = resolve_live_exposure(
        config, signal_date, PROJECT_ROOT,
        override=getattr(args, "exposure_override", None),
        reason=getattr(args, "override_reason", None),
    )
    exposure_payload = None
    exposure_cap = None
    if exposure is not None:
        previous = recorder.get_exposure_decision(signal_date) if reuse_predictions else None
        exposure = annotate_filter_audit(exposure, filter_stats, previous=previous)
        if exposure.audit.get("universe_warning"):
            logger.warning(exposure.audit["universe_warning"])
        exposure_payload = exposure_audit_payload(exposure, config=config, trade_date=trade_date)
        logger.info("market exposure: %s", json.dumps(exposure_payload, ensure_ascii=False, allow_nan=False))
        if config["exposure_control"]["mode"] == "enforce":
            exposure_cap = exposure.target_exposure

    # 2. 当前 live 持仓（QMT code → qlib instrument）
    qmt_positions = recorder.get_positions()
    current_positions = to_strategy_positions(qmt_positions)
    cash = recorder.get_cash()
    logger.info("live positions: %d, cash: %.2f", len(current_positions), cash)
    held_st = sorted(
        str(code).upper()
        for code in current_positions
        if str(code).upper() in {s.upper() for s in banned}
    )
    if held_st:
        logger.info("ST daily hits currently held (will NaN for dropout): %s", held_st)

    # 3. 昨收价（含持仓与候选 topk）
    strategy_cfg = config["strategy"]
    need_price = get_price_instruments(
        scores, current_positions, strategy_cfg["topk"],
    )
    prev_close = get_prev_close(config, need_price, signal_date)

    # 4. 下单意图
    total_value = calculate_account_value(
        cash,
        current_positions,
        prev_close,
        recorder.get_value_adjustment(),
    )
    if strategy_cfg.get("class") == "CohortLadderStrategy":
        from live_trading.modules.cohort_order_manager import CohortOrderManager
        from live_trading.modules.cohort_store import reconciled_state

        horizon = int(strategy_cfg["horizon"])
        broker_positions = {
            code: value["shares"] for code, value in current_positions.items()
        }
        # 预览态不写回：dry-run 不该留下任何账本痕迹
        cohort_state = (
            reconciled_state(
                recorder.load_cohort_state(), broker_positions, horizon=horizon,
            )[0]
            if preview_only
            else reconcile_cohort_state(recorder, broker_positions, horizon)
        )
        intents = CohortOrderManager(config).generate_orders(
            scores=scores,
            cohort_state=cohort_state,
            broker_positions=broker_positions,
            cash=cash,
            close_prices=prev_close,
            total_value=total_value,
        )
    else:
        from live_trading.modules.order_manager import OrderManager

        exposure_kwargs = {} if exposure_cap is None else {"exposure_cap": exposure_cap}
        intents = OrderManager(config).generate_orders(
            scores,
            current_positions,
            cash,
            prev_close,
            total_value,
            signal_date=signal_date,
            trade_dates=trade_dates,
            **exposure_kwargs,
        )
    if not intents:
        logger.info("no orders planned for %s; publishing terminal empty batch", trade_date)

    # 5. 订单行
    planner = (build_order_planner(config, execution_profile) if exposure_cap is None
               else build_order_planner(config, execution_profile, exposure_cap=exposure_cap))
    orders = planner.plan(
        intents, prev_close, batch_id, trade_date, batch_seq=args.seq,
    )

    if args.audit_preview is not None:
        write_audit_preview(
            args.audit_preview,
            strategy_id=strategy_id,
            signal_date=signal_date,
            trade_date=trade_date,
            current_positions=current_positions,
            orders=orders,
            exposure=exposure_payload,
            # 抵销是阶梯独有的：TopkDropout 的买卖不会落在同一只票上
            netting_estimate=(
                netting_preview(
                    intents, prev_close, int(config["exchange"]["trade_unit"]),
                )
                if strategy_cfg.get("class") == "CohortLadderStrategy"
                else None
            ),
        )
        logger.info("wrote audit preview to %s", args.audit_preview)

    if preview_only:
        if exposure_payload is not None:
            print("[dry-run] exposure " + json.dumps(exposure_payload, ensure_ascii=False, allow_nan=False))
        print(f"[dry-run] batch {batch_id} ({len(orders)} orders):")
        for o in orders:
            target = (
                (f"target_weight={o.target_weight:.2%}" if getattr(o, "target_weight", 0)
                 else f"target_value={o.target_value:.2f}")
                if o.side == "BUY"
                else f"quantity={o.quantity}"
            )
            print(
                f"  {o.side:4s} {o.stock_code} {target} "
                f"({o.client_order_id})"
            )
        return

    # 6. 发布
    header = BatchHeader(
        batch_id=batch_id,
        strategy_id=strategy_id,
        trade_date=trade_date,
        signal_date=signal_date,
        account_type=live_cfg.get("account_type", "STOCK"),
        created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        order_count=0,   # publisher 填充
        checksum="",     # publisher 填充
    )
    publisher = SignalPublisher(live_cfg["bridge_root"])
    if exposure is not None:
        # Persist evidence before any batch becomes visible. Revisions fail closed.
        validate_batch(dataclasses.replace(header, order_count=len(orders), checksum=compute_checksum(
            [order.to_json_line() for order in orders])), orders)
        recorder.save_exposure_decision(
            exposure, trade_date=trade_date, mode=exposure_payload["mode"],
            policy_id=exposure_payload["policy_id"],
            data_calendar_last=exposure_payload.get("data_calendar_last"),
        )
        write_exposure_audit(
            PROJECT_ROOT / "live_trading" / "logs" / strategy_id / "exposure" / f"{signal_date}.json",
            exposure_payload,
        )
    before_exposure = None
    if replace_source is not None:
        # Re-check immediately before the swap; the model run can take minutes.
        ensure_replaceable_batch(
            recorder, live_cfg["bridge_root"], source_batch_id=replace_source,
            batch_id=batch_id, strategy_id=strategy_id, trade_date=trade_date,
            now=datetime.now(SHANGHAI), reason=args.replace_reason,
        )
        write_replacement_audit(
            PROJECT_ROOT / "live_trading" / "logs" / strategy_id / "replacements"
            / f"{batch_id}.json",
            dict(source_batch_id=replace_source, replacement_batch_id=batch_id,
                 trade_date=trade_date, signal_date=signal_date,
                 reason=args.replace_reason.strip(), order_count=len(orders),
                 recorded_at=datetime.now(SHANGHAI).isoformat(timespec="seconds")),
        )

        def before_exposure():
            archive_and_supersede(recorder, live_cfg["bridge_root"], replace_source, batch_id)

    path = publish_recorded_plan(
        recorder, publisher, header, orders, before_exposure=before_exposure,
    )
    if replace_source is not None:
        # Exact-byte retries skip before_exposure; make the swap converge anyway.
        archive_and_supersede(recorder, live_cfg["bridge_root"], replace_source, batch_id)
        logger.info("superseded %s with %s", replace_source, batch_id)
    logger.info("published %d orders to %s", len(orders), path)


if __name__ == "__main__":
    main()
