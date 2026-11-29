"""Order generation based on TopkDropout strategy logic."""

import logging
import math

import pandas as pd

from qlib.contrib.strategy.topk_dropout import select_topk_dropout, stable_rank_scores
from qlib.contrib.strategy.market_exposure import Holding, plan_exposure_rebalance

logger = logging.getLogger("live_trading.order")


class OrderManager:
    """Generates buy/sell orders using TopkDropout strategy."""

    def __init__(self, config: dict):
        strategy = config["strategy"]
        self.topk = strategy.get("topk", 10)
        self.n_drop = strategy.get("n_drop", 2)
        self.initial_buy_count = strategy.get("initial_buy_count")
        self.hold_thresh = int(strategy.get("hold_thresh", 1))
        self.risk_degree = float(strategy.get("risk_degree", 0.95))
        self.force_sell_rank = strategy.get("force_sell_rank")
        self.guarded_cash = strategy.get("execution_policy") == "post_sell_cash_v1"
        self.trade_unit = config["exchange"].get("trade_unit", 100)
        self.max_positions = strategy.get("max_positions", self.topk)
        exposure = config.get("exposure_control", {})
        self.rebalance_band = exposure.get("rebalance_band", 0.05)
        self.min_trade_value = exposure.get("min_trade_value", 3000.0)

    def _can_sell(
        self,
        position: dict,
        *,
        signal_date: str | None,
        trade_dates: list[str] | None,
    ) -> bool:
        if self.hold_thresh <= 1:
            return True
        opened = position.get("opened_trade_date")
        if not opened or not signal_date or not trade_dates:
            return False
        opened_ts = pd.Timestamp(opened)
        signal_ts = pd.Timestamp(signal_date)
        eligible_dates = {
            pd.Timestamp(value)
            for value in trade_dates
            if opened_ts <= pd.Timestamp(value) <= signal_ts
        }
        return opened_ts in eligible_dates and len(eligible_dates) >= self.hold_thresh

    def generate_orders(
        self,
        scores: pd.Series,
        current_positions: dict,
        cash: float,
        close_prices: dict,
        total_value: float,
        *,
        signal_date: str | None = None,
        trade_dates: list[str] | None = None,
        exposure_cap: float | None = None,
    ) -> list[dict]:
        """Generate buy/sell orders based on TopkDropout logic.

        Args:
            scores: Series {instrument: score}, the T-1 prediction signals
            current_positions: {instrument: {shares, cost_price, ...}}
            cash: retained for caller compatibility; broker cash is applied by QMT
            close_prices: signal-date unadjusted closes for exposure sizing
            total_value: current total account value
            signal_date: prediction date used to measure completed holding days
            trade_dates: trading calendar through signal_date

        Returns:
            SELL intents carry target_shares; BUY intents carry target_value.
        """
        ranked = stable_rank_scores(scores)
        exposure = exposure_cap is not None
        if exposure:
            if (isinstance(exposure_cap, bool) or not isinstance(exposure_cap, (int, float))
                    or not math.isfinite(exposure_cap) or not 0 < exposure_cap <= 1):
                raise ValueError("exposure_cap must be in (0, 1]")
            for instrument in current_positions:
                price = close_prices.get(instrument)
                if (isinstance(price, bool) or not isinstance(price, (int, float))
                        or not math.isfinite(price) or price <= 0):
                    raise ValueError(f"missing or invalid previous close price for {instrument}: {price!r}")
        forced = set()
        if self.force_sell_rank is not None:
            forced = set(current_positions) - set(ranked.index[:self.force_sell_rank])
        sellable = [code for code, position in current_positions.items()
                    if self._can_sell(position, signal_date=signal_date, trade_dates=trade_dates)]
        selection = select_topk_dropout(
            scores,
            current_positions,
            topk=self.topk,
            n_drop=self.n_drop,
            initial_buy_count=self.initial_buy_count,
            force_sell_rank=self.force_sell_rank,
            sellable=sellable if (self.guarded_cash or exposure) else None,
        )
        if scores.dropna().empty:
            logger.warning("No effective scores available; refusing to generate orders")
            return []
        sell_from_candidates = tuple(
            instrument
            for instrument in selection.sell
            if instrument in forced or self._can_sell(
                current_positions[instrument],
                signal_date=signal_date,
                trade_dates=trade_dates,
            )
        )
        buy_count = max(
            len(sell_from_candidates) + self.topk - len(current_positions),
            0,
        )
        if len(current_positions) > self.topk:
            logger.warning(
                "positions=%d exceed topk=%d; suppress BUY until excess "
                "positions are sold",
                len(current_positions), self.topk,
            )
            buy_list = ()
        else:
            buy_list = selection.buy[:buy_count]

        orders = []

        for inst in sell_from_candidates:
            if inst in current_positions:
                orders.append({
                    "instrument": inst,
                    "direction": "SELL",
                    "target_shares": current_positions[inst]["shares"],
                    **({"shares_are_final": True} if (self.guarded_cash or exposure) else {}),
                    **({"reason": "force_sell" if inst in forced else "topk_dropout"} if exposure else {}),
                })

        if exposure:
            kept = [
                Holding(
                    instrument=instrument, shares=position["shares"],
                    price=close_prices[instrument], sellable=instrument in sellable,
                )
                for instrument, position in current_positions.items()
                if instrument not in sell_from_candidates
            ]
            plan = plan_exposure_rebalance(
                kept=kept, new_buys=buy_list, nav=total_value, cap=exposure_cap,
                max_positions=self.max_positions, band=self.rebalance_band,
                min_trade_value=self.min_trade_value,
            )
            orders.extend({
                "instrument": instrument, "direction": "SELL", "target_shares": shares,
                "reason": "exposure_trim", "shares_are_final": True,
            } for instrument, shares in plan.trims.items())
            # Overfull accounts must first reconcile their excess positions.
            if len(current_positions) <= self.topk:
                orders.extend({
                    "instrument": instrument, "direction": "BUY", "target_value": 0.0,
                    "target_weight": weight, "reason": "exposure_topup",
                } for instrument, weight in plan.topup_weights.items())
            orders.extend({
                "instrument": instrument, "direction": "BUY", "target_value": 0.0,
                "target_weight": plan.new_buy_weight, "reason": "topk_dropout",
            } for instrument in buy_list)
            return orders

        if buy_list and total_value > 0:
            # Guarded execution sizes from confirmed post-sale broker cash.
            per_stock_budget = 0.0 if self.guarded_cash else total_value * self.risk_degree / self.topk
            for inst in buy_list:
                orders.append({
                    "instrument": inst,
                    "direction": "BUY",
                    "target_value": per_stock_budget,
                })

        return orders
