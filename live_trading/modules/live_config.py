"""Live Trading standalone configuration loading and validation."""

from datetime import date
import math
from pathlib import Path
import re

import yaml

from live_trading.modules.execution_profile import get_execution_profile
from qlib.contrib.strategy.market_exposure import ALLOCATION_ID


_POST_SELL_POLICIES = {"post_sell_cash_v1", "post_sell_exposure_v1"}
_EXPOSURE_MODES = {"shadow", "enforce"}
_EXPOSURE_REQUIRED_KEYS = (
    "mode",
    "policy_id",
    "allocation_id",
    "name_rule_re",
    "trend_window",
    "breadth_window",
    "breadth_threshold",
    "recovery_closes",
    "normal_exposure",
    "defensive_exposure",
    "rebalance_band",
    "min_trade_value",
    "lookback_sessions",
    "on_signal_failure",
)


_BASELINE_KEYS = {
    "first_snapshot_date", "opening_total_value", "benchmark_close",
}
# Historical operator-probe pairing. Leave pointing at CSI1000 so a
# leftover probe yaml cannot pause the ladder.
_OPERATOR_PROBE_MAIN_STRATEGY_ID = "csi1000_b6m_b2s_postclose_real"


def _validate_performance_baseline(config: dict) -> None:
    baseline = config.get("monitor", {}).get("performance_baseline")
    if baseline is None:
        return
    if not isinstance(baseline, dict) or set(baseline) != _BASELINE_KEYS:
        raise ValueError(
            "monitor.performance_baseline must contain exactly "
            "first_snapshot_date, opening_total_value, benchmark_close"
        )
    raw_date = baseline["first_snapshot_date"]
    if not isinstance(raw_date, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", raw_date,
    ):
        raise ValueError(
            "monitor.performance_baseline.first_snapshot_date must be YYYY-MM-DD"
        )
    try:
        date.fromisoformat(raw_date)
    except ValueError as exc:
        raise ValueError(
            "monitor.performance_baseline.first_snapshot_date is invalid"
        ) from exc
    for key in ("opening_total_value", "benchmark_close"):
        value = baseline[key]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise ValueError(
                f"monitor.performance_baseline.{key} must be a positive number"
            )


def _validate_optional_environment_triad(live: dict) -> None:
    """Leftover YAML switches still pair-check; STRATEGY no longer requires them."""
    if "broker_environment" not in live:
        return
    environment = live.get("broker_environment")
    allow_real_money = live.get("allow_real_money")
    if environment not in {"SIMULATION", "REAL"}:
        raise ValueError(
            "live.broker_environment must be SIMULATION or REAL"
        )
    if environment == "SIMULATION" and allow_real_money is not False:
        raise ValueError(
            "SIMULATION broker_environment requires allow_real_money=false"
        )
    if environment == "REAL" and allow_real_money is not True:
        raise ValueError(
            "REAL broker_environment requires allow_real_money=true"
        )
    if environment == "REAL" and live.get("default_mode") != "LIVE":
        raise ValueError("REAL broker_environment requires default_mode=LIVE")


def _positive_int(value, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"exposure_control.{name} must be a positive integer")
    return value


def _finite_number(value, name: str):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"exposure_control.{name} must be a finite number")
    return float(value)


def _validate_exposure_control(config: dict, *, policy: str, risk_degree) -> None:
    control = config.get("exposure_control")
    if control is None:
        if policy == "post_sell_exposure_v1":
            raise ValueError("post_sell_exposure_v1 requires exposure_control")
        return
    if not isinstance(control, dict):
        raise ValueError("exposure_control must be a mapping")
    missing = [key for key in _EXPOSURE_REQUIRED_KEYS if key not in control]
    extra = [key for key in control if key not in _EXPOSURE_REQUIRED_KEYS]
    if missing:
        raise ValueError(f"exposure_control missing keys: {', '.join(missing)}")
    if extra:
        raise ValueError(f"exposure_control unknown keys: {', '.join(extra)}")

    mode = control["mode"]
    if mode not in _EXPOSURE_MODES:
        raise ValueError("exposure_control.mode must be shadow or enforce")
    if policy == "post_sell_exposure_v1" and mode != "enforce":
        raise ValueError("post_sell_exposure_v1 requires exposure_control.mode=enforce")
    if mode == "shadow" and policy != "post_sell_cash_v1":
        raise ValueError("exposure_control.mode=shadow requires post_sell_cash_v1")
    if mode == "enforce" and policy != "post_sell_exposure_v1":
        raise ValueError("exposure_control.mode=enforce requires post_sell_exposure_v1")

    if not isinstance(control["policy_id"], str) or not control["policy_id"].strip():
        raise ValueError("exposure_control.policy_id must be a non-empty string")
    if control["allocation_id"] != ALLOCATION_ID:
        raise ValueError(
            f"exposure_control.allocation_id must be {ALLOCATION_ID}"
        )
    name_rule_re = control["name_rule_re"]
    if not isinstance(name_rule_re, str) or not name_rule_re:
        raise ValueError("exposure_control.name_rule_re must be a non-empty string")
    try:
        re.compile(name_rule_re)
    except re.error as exc:
        raise ValueError("exposure_control.name_rule_re is not a valid regex") from exc

    _positive_int(control["trend_window"], "trend_window")
    _positive_int(control["breadth_window"], "breadth_window")
    _positive_int(control["recovery_closes"], "recovery_closes")
    lookback = _positive_int(control["lookback_sessions"], "lookback_sessions")
    if lookback < control["trend_window"] + control["recovery_closes"]:
        raise ValueError(
            "exposure_control.lookback_sessions must cover trend_window + recovery_closes"
        )

    threshold = _finite_number(control["breadth_threshold"], "breadth_threshold")
    if not 0 < threshold < 1:
        raise ValueError("exposure_control.breadth_threshold must be in (0, 1)")
    normal = _finite_number(control["normal_exposure"], "normal_exposure")
    defensive = _finite_number(control["defensive_exposure"], "defensive_exposure")
    if not 0 <= defensive < normal <= 1:
        raise ValueError("exposure_control requires 0 <= defensive_exposure < normal_exposure <= 1")
    if float(risk_degree) != normal:
        raise ValueError("strategy.risk_degree must equal exposure_control.normal_exposure")
    band = _finite_number(control["rebalance_band"], "rebalance_band")
    if not 0 <= band < 1:
        raise ValueError("exposure_control.rebalance_band must be in [0, 1)")
    min_trade = _finite_number(control["min_trade_value"], "min_trade_value")
    if min_trade < 0:
        raise ValueError("exposure_control.min_trade_value must be >= 0")
    if control["on_signal_failure"] != "block":
        raise ValueError("exposure_control.on_signal_failure must be block")


def _validate_trading_config(config: dict) -> None:
    live = config.get("live", {})
    _validate_optional_environment_triad(live)
    kind = live.get("kind", "STRATEGY")
    if kind not in {"STRATEGY", "OPERATOR_PROBE"}:
        raise ValueError("live.kind must be STRATEGY or OPERATOR_PROBE")

    if "execution_session" not in live:
        return

    profile = get_execution_profile(live.get("execution_session"))
    # BT v4 真阶梯把主策略搬到盘后固定价，所以 STRATEGY 两个通道都合法；价类型与
    # 四个时点仍逐项对齐 profile，半切换的配置照旧 fail-closed。
    if kind == "STRATEGY" and profile.name not in {
        "CLOSE_AUCTION", "AFTER_HOURS_FIXED_PRICE",
    }:
        raise ValueError(
            "live.kind STRATEGY requires CLOSE_AUCTION or AFTER_HOURS_FIXED_PRICE"
        )
    if kind == "OPERATOR_PROBE" and profile.name != "AFTER_HOURS_FIXED_PRICE":
        raise ValueError(
            "live.kind OPERATOR_PROBE requires AFTER_HOURS_FIXED_PRICE"
        )
    if live.get("close_auction_price_type") != profile.qmt_price_type:
        raise ValueError(
            "live.close_auction_price_type must match execution profile "
            f"price_type {profile.qmt_price_type}"
        )
    for field in ("submit_after", "cancel_at", "finalize_at", "snapshot_after"):
        if field not in live:
            raise ValueError(f"live.{field} is required")
        configured = live[field]
        expected = getattr(profile, field)
        if configured != expected:
            raise ValueError(
                f"live.{field} must match execution profile: {expected}"
            )
    # Older configs inherit the profile's sell start; explicit values must
    # agree with the standalone QMT runtime, just like the buy start above.
    if live.get("sell_after", profile.sell_after) != profile.sell_after:
        raise ValueError(
            f"live.sell_after must match execution profile: {profile.sell_after}"
        )

    if kind == "OPERATOR_PROBE":
        if (
            live.get("broker_environment") != "REAL"
            or live.get("allow_real_money") is not True
            or live.get("default_mode") != "LIVE"
        ):
            raise ValueError("OPERATOR_PROBE requires REAL/LIVE")
        if live.get("strategy_id") != "csi1000_pr49_one_lot_probe":
            raise ValueError(
                "OPERATOR_PROBE requires strategy_id "
                "csi1000_pr49_one_lot_probe"
            )
        main_strategy_id = live.get("main_strategy_id")
        if main_strategy_id != _OPERATOR_PROBE_MAIN_STRATEGY_ID:
            raise ValueError(
                "OPERATOR_PROBE requires live.main_strategy_id "
                f"{_OPERATOR_PROBE_MAIN_STRATEGY_ID}"
            )
        bridge_root = live.get("bridge_root")
        if (
            not isinstance(bridge_root, str)
            or not bridge_root.rstrip("/").endswith("/pr49_probe")
        ):
            raise ValueError(
                "OPERATOR_PROBE bridge_root must end with /pr49_probe"
            )
        if live.get("max_orders_per_day") != 100:
            raise ValueError("OPERATOR_PROBE max_orders_per_day must be 100")

    opening_cash = config.get("account", {}).get("opening_cash")
    if (
        isinstance(opening_cash, bool)
        or not isinstance(opening_cash, (int, float))
        or not math.isfinite(opening_cash)
        or opening_cash <= 0
    ):
        raise ValueError("account.opening_cash must be a positive number")

    opening_value_adjustment = config.get("account", {}).get(
        "opening_value_adjustment", 0.0,
    )
    if (
        isinstance(opening_value_adjustment, bool)
        or not isinstance(opening_value_adjustment, (int, float))
        or not math.isfinite(opening_value_adjustment)
    ):
        raise ValueError(
            "account.opening_value_adjustment must be a finite number"
        )
    if opening_cash + opening_value_adjustment <= 0:
        raise ValueError(
            "account economic opening value must be positive"
        )

    if kind == "STRATEGY":
        strategy = config.get("strategy", {})
        topk = strategy.get("topk")
        policy = strategy.get("execution_policy")
        if policy is not None:
            if policy not in _POST_SELL_POLICIES:
                raise ValueError("unsupported strategy.execution_policy")
            if strategy.get("class") != "TopkDropoutStrategy" or profile.name != "CLOSE_AUCTION":
                raise ValueError(f"{policy} requires TopkDropoutStrategy and CLOSE_AUCTION")
            if isinstance(topk, bool) or not isinstance(topk, int) or topk <= 0:
                raise ValueError(f"{policy} requires positive integer topk")
            maximum = strategy.get("max_positions")
            if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum != topk:
                raise ValueError("strategy.max_positions must equal topk")
            risk = strategy.get("risk_degree")
            if isinstance(risk, bool) or not isinstance(risk, (int, float)) or not 0 < risk <= 1:
                raise ValueError(f"{policy} risk_degree must be in (0, 1]")
            if strategy.get("initial_buy_count") is not None:
                raise ValueError(f"{policy} requires initial_buy_count=None")
            if strategy.get("only_tradable") is not False or strategy.get("forbid_all_trade_at_limit") is not False:
                raise ValueError(f"{policy} requires the supported top/bottom tradability policy")
            _validate_exposure_control(config, policy=policy, risk_degree=risk)
        elif strategy.get("max_positions") is not None:
            raise ValueError("strategy.max_positions requires execution_policy")
        elif config.get("exposure_control") is not None:
            raise ValueError("exposure_control requires strategy.execution_policy")
        force_rank = strategy.get("force_sell_rank")
        if force_rank is not None and (isinstance(force_rank, bool) or not isinstance(force_rank, int) or force_rank <= 0):
            raise ValueError("strategy.force_sell_rank must be a positive integer or None")
        if strategy.get("class") == "CohortLadderStrategy":
            # 阶梯每天恒定加一层、h 天后满仓，建仓爬坡是结构性的，
            # 没有 TopkDropout 那种首日限量的 initial_buy_count。
            horizon = strategy.get("horizon")
            if (
                isinstance(horizon, bool)
                or not isinstance(horizon, int)
                or not isinstance(topk, int)
                or horizon <= 0
                or topk <= 0
            ):
                raise ValueError(
                    "CohortLadderStrategy requires positive integer "
                    "strategy.topk and strategy.horizon"
                )
            return
        initial_buy_count = strategy.get("initial_buy_count")
        if initial_buy_count is None:
            return
        if (
            isinstance(initial_buy_count, bool)
            or not isinstance(initial_buy_count, int)
            or not isinstance(topk, int)
            or initial_buy_count <= 0
            or initial_buy_count > topk
        ):
            raise ValueError(
                "strategy.initial_buy_count must be a positive integer no greater than topk"
            )


def load_live_config(config_path, project_root=None) -> dict:
    """Load one self-contained Live Trading YAML file.

    Args:
        config_path: live yaml 路径
        project_root: retained for caller compatibility; no path inheritance occurs
    """
    config_path = Path(config_path)

    with open(config_path, encoding="utf-8") as f:
        merged = yaml.safe_load(f)
    if not isinstance(merged, dict):
        raise ValueError(f"live config must be a mapping: {config_path}")
    if "base_config" in merged:
        raise ValueError("live config must be standalone; base_config is forbidden")

    _validate_performance_baseline(merged)
    _validate_trading_config(merged)
    merged["_config_path"] = str(config_path)
    merged["_config_id"] = config_path.stem
    return merged
