"""把 TopkDropout 买卖意图转换为可执行的 SignalOrder 列表。

输入沿用 Live OrderManager 的输出格式：SELL 使用 ``target_shares``，
BUY 使用 ``target_value``。

规则：
- 买卖均使用收盘集合竞价协议；价格由 QMT 在执行时按竞价前最后成交价加减 1% 计算
- BUY 的股数由 QMT 按成交前实际可用资金和目标金额计算
- SELL 非整手向下取整到 trade_unit，取整后为 0 则丢弃
- 同 code 同向合并；卖单 priority=10 先于买单 priority=20
- 超过 max_orders_per_day 抛错（不静默截断）
"""

import logging
import math

from live_trading.modules.code_map import qlib_to_qmt
from live_trading.modules.execution_profile import get_execution_profile
from live_trading.modules.signal_schema import (
    SignalOrder,
    GUARDED_TOPK_PRICE_TYPE,
    EXPOSURE_TOPK_PRICE_TYPE,
    SchemaError,
    validate_order,
    make_client_order_id,
)

logger = logging.getLogger("live_trading.order_planner")

SELL_PRIORITY = 10
BUY_PRIORITY = 20


class PlanError(ValueError):
    """订单规划失败（如超出单日订单上限）。"""


class OrderPlanner:
    def __init__(self, config: dict):
        self.max_orders_per_day = int(config.get("max_orders_per_day", 20))
        self.trade_unit = int(config.get("trade_unit", 100))
        self.execution_profile = get_execution_profile(
            config.get("execution_session", "CLOSE_AUCTION"),
        )
        self.guarded_cash = config.get("execution_policy") == "post_sell_cash_v1"
        self.guarded_exposure = config.get("execution_policy") == "post_sell_exposure_v1"
        configured_price_type = config.get(
            "signal_price_type", self.execution_profile.signal_price_type,
        )
        valid_price_types = {self.execution_profile.signal_price_type}
        if self.guarded_exposure:
            valid_price_types.add(EXPOSURE_TOPK_PRICE_TYPE)
        if configured_price_type not in valid_price_types:
            raise PlanError(
                "signal_price_type must match execution_session profile: "
                f"{self.execution_profile.signal_price_type}"
            )
        self.signal_price_type = self.execution_profile.signal_price_type
        self.max_positions = config.get("max_positions", 0)
        self.cash_risk_degree = config.get("cash_risk_degree", 0.0)
        self.exposure_cap = config.get("exposure_cap", 0.0)
        if self.guarded_cash or self.guarded_exposure:
            if self.execution_profile.name != "CLOSE_AUCTION":
                raise PlanError("guarded cash policy requires CLOSE_AUCTION")
            self.signal_price_type = EXPOSURE_TOPK_PRICE_TYPE if self.guarded_exposure else GUARDED_TOPK_PRICE_TYPE
        if self.guarded_exposure:
            if (isinstance(self.exposure_cap, bool) or not isinstance(self.exposure_cap, (int, float))
                    or not math.isfinite(self.exposure_cap) or not 0 < self.exposure_cap <= 1):
                raise PlanError("exposure_cap must be in (0, 1]")
            if isinstance(self.max_positions, bool) or not isinstance(self.max_positions, int) or self.max_positions <= 0:
                raise PlanError("max_positions must be a positive integer")

    def plan(
        self,
        intents: list,
        prev_close: dict,
        batch_id: str,
        trade_date: str,
        batch_seq: int = 1,
        reason: str = "topk_dropout",
    ) -> list:
        """生成 SignalOrder 列表（卖单在前）。

        Args:
            intents: [{"instrument", "direction", "target_shares"}, ...]
                Optional per-intent keys: "reason" overrides the batch default,
                "shares_are_final" keeps a SELL quantity off the lot rounding.
            prev_close: retained for caller compatibility; unused by v2 orders
            batch_id: 批次 ID
            trade_date: 计划执行日 YYYY-MM-DD
        """
        if self.guarded_exposure:
            symbols = [intent["instrument"] for intent in intents]
            if len(symbols) != len(set(symbols)):
                raise PlanError("exposure contract forbids duplicate or paired symbols")
        merged = self._merge_intents(intents)

        sells = [i for i in merged if i["direction"] == "SELL"]
        buys = [i for i in merged if i["direction"] == "BUY"]

        orders = []
        seq = 1
        for intent_list, side, priority in (
            (sells, "SELL", SELL_PRIORITY),
            (buys, "BUY", BUY_PRIORITY),
        ):
            for intent in intent_list:
                inst = intent["instrument"]
                if side == "SELL":
                    if intent.get("shares_are_final") or self.guarded_cash or self.guarded_exposure:
                        # The producer already sized this against the actual
                        # position; an odd lot here is a deliberate full exit,
                        # and rounding it down would strand the remainder.
                        quantity = int(intent["target_shares"])
                    else:
                        quantity = (
                            int(intent["target_shares"] // self.trade_unit)
                            * self.trade_unit
                        )
                    if quantity <= 0:
                        logger.warning(
                            "drop SELL %s: shares %s rounds to 0",
                            inst,
                            intent["target_shares"],
                        )
                        continue
                    target_value = 0.0
                else:
                    quantity = 0
                    target_value = 0.0 if self.guarded_cash else float(intent["target_value"])
                    if not (self.guarded_cash or self.guarded_exposure) and (not math.isfinite(target_value) or target_value <= 0):
                        raise PlanError(
                            f"BUY target_value must be positive and finite: "
                            f"{target_value!r}"
                        )

                orders.append(SignalOrder(
                    batch_id=batch_id,
                    client_order_id=make_client_order_id(
                        trade_date, batch_seq, seq, side,
                    ),
                    stock_code=qlib_to_qmt(inst),
                    side=side,
                    quantity=quantity,
                    target_value=target_value,
                    price_type=self.signal_price_type,
                    limit_price=0.0,
                    priority=priority,
                    instrument_qlib=inst,
                    reason=intent.get("reason", reason),
                    max_positions=self.max_positions if (self.guarded_cash or self.guarded_exposure) else 0,
                    cash_risk_degree=self.cash_risk_degree if self.guarded_cash else 0.0,
                    exposure_cap=self.exposure_cap if self.guarded_exposure else 0.0,
                    target_weight=intent.get("target_weight", 0.0) if self.guarded_exposure and side == "BUY" else 0.0,
                ))
                if self.guarded_exposure:
                    try:
                        validate_order(orders[-1])
                    except SchemaError as exc:
                        raise PlanError(str(exc)) from exc
                seq += 1

        if len(orders) > self.max_orders_per_day:
            raise PlanError(
                f"{len(orders)} orders exceed max_orders_per_day="
                f"{self.max_orders_per_day}; refuse to publish"
            )
        return orders

    @staticmethod
    def _merge_intents(intents: list) -> list:
        """同一 instrument 同向合并目标，保持首次出现顺序。"""
        merged = {}
        for intent in intents:
            direction = intent.get("direction")
            if direction not in {"BUY", "SELL"}:
                raise PlanError(f"invalid intent direction: {direction!r}")
            key = (intent["instrument"], intent["direction"])
            value_key = "target_value" if direction == "BUY" else "target_shares"
            if value_key not in intent:
                raise PlanError(f"{direction} intent missing {value_key}")
            if key in merged:
                merged[key][value_key] += intent[value_key]
            else:
                merged[key] = dict(intent)
        return list(merged.values())
