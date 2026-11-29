# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
import os
import copy
import math
import warnings
import numpy as np
import pandas as pd

from typing import Dict, List, Text, Tuple, Union
from abc import ABC

from qlib.data import D
from qlib.data.dataset import Dataset
from qlib.model.base import BaseModel
from qlib.strategy.base import BaseStrategy
from qlib.backtest.position import Position
from qlib.backtest.signal import Signal, create_signal_from
from qlib.backtest.decision import Order, OrderDir, TradeDecisionWO
from qlib.log import get_module_logger
from qlib.utils import get_pre_trading_date, load_dataset
from qlib.contrib.strategy.order_generator import OrderGenerator, OrderGenWOInteract
from qlib.contrib.strategy.optimizer import EnhancedIndexingOptimizer
from qlib.contrib.strategy.topk_dropout import (
    calculate_topk_buy_value,
    cap_buy_to_free_slots,
    select_daily_topk,
    select_topk_dropout,
    stable_rank_scores,
)
from qlib.contrib.strategy.cohort_ladder import (
    CohortLedger,
    cohort_budget,
    force_sell_names,
    ledger_sell_amounts,
    select_ladder_buys,
    select_ladder_refills,
)
from qlib.contrib.strategy.market_exposure import Holding, min_lot, plan_exposure_rebalance


class BaseSignalStrategy(BaseStrategy, ABC):
    def __init__(
        self,
        *,
        signal: Union[Signal, Tuple[BaseModel, Dataset], List, Dict, Text, pd.Series, pd.DataFrame] = None,
        model=None,
        dataset=None,
        risk_degree: float = 0.95,
        trade_exchange=None,
        level_infra=None,
        common_infra=None,
        **kwargs,
    ):
        """
        Parameters
        -----------
        signal :
            the information to describe a signal. Please refer to the docs of `qlib.backtest.signal.create_signal_from`
            the decision of the strategy will base on the given signal
        risk_degree : float
            position percentage of total value.
        trade_exchange : Exchange
            exchange that provides market info, used to deal order and generate report
            - If `trade_exchange` is None, self.trade_exchange will be set with common_infra
            - It allowes different trade_exchanges is used in different executions.
            - For example:
                - In daily execution, both daily exchange and minutely are usable, but the daily exchange is recommended because it runs faster.
                - In minutely execution, the daily exchange is not usable, only the minutely exchange is recommended.

        """
        super().__init__(level_infra=level_infra, common_infra=common_infra, trade_exchange=trade_exchange, **kwargs)

        self.risk_degree = risk_degree

        # This is trying to be compatible with previous version of qlib task config
        if model is not None and dataset is not None:
            warnings.warn("`model` `dataset` is deprecated; use `signal`.", DeprecationWarning)
            signal = model, dataset

        self.signal: Signal = create_signal_from(signal)

    def get_risk_degree(self, trade_step=None):
        """get_risk_degree
        Return the proportion of your total value you will use in investment.
        Dynamically risk_degree will result in Market timing.
        """
        # It will use 95% amount of your total value by default
        return self.risk_degree


class TopkDropoutStrategy(BaseSignalStrategy):
    # TODO:
    # 1. Supporting leverage the get_range_limit result from the decision
    # 2. Supporting alter_outer_trade_decision
    # 3. Supporting checking the availability of trade decision
    # 4. Regenerate results with forbid_all_trade_at_limit set to false and flip the default to false, as it is consistent with reality.
    def __init__(
        self,
        *,
        topk,
        n_drop,
        method_sell="bottom",
        method_buy="top",
        hold_thresh=1,
        initial_buy_count=None,
        force_sell_rank=None,
        only_tradable=False,
        forbid_all_trade_at_limit=True,
        **kwargs,
    ):
        """
        Parameters
        -----------
        topk : int
            the number of stocks in the portfolio.
        n_drop : int
            number of stocks to be replaced in each trading date.
        method_sell : str
            dropout method_sell, random/bottom.
        method_buy : str
            dropout method_buy, random/top.
        hold_thresh : int
            minimum holding days
            before sell stock , will check current.get_stock_count(order.stock_id) >= self.hold_thresh.
        initial_buy_count : int or None
            When set, an underfilled portfolio buys at most this many new
            stocks per trading date and does not drop holdings until full.
        force_sell_rank : int or None
            1-based rank. Holdings worse than this (or missing a score) are sold
            even if they have not reached ``hold_thresh``, and do not consume
            ``n_drop``.
        only_tradable : bool
            will the strategy only consider the tradable stock when buying and selling.

            if only_tradable:

                strategy will make decision with the tradable state of the stock info and avoid buy and sell them.

            else:

                strategy will make buy sell decision without checking the tradable state of the stock.
        forbid_all_trade_at_limit : bool
            if forbid all trades when limit_up or limit_down reached.

            if forbid_all_trade_at_limit:

                strategy will not do any trade when price reaches limit up/down, even not sell at limit up nor buy at
                limit down, though allowed in reality.

            else:

                strategy will sell at limit up and buy ad limit down.
        """
        super().__init__(**kwargs)
        self.topk = topk
        self.n_drop = n_drop
        self.method_sell = method_sell
        self.method_buy = method_buy
        self.hold_thresh = hold_thresh
        self.initial_buy_count = initial_buy_count
        self.force_sell_rank = force_sell_rank
        self.only_tradable = only_tradable
        self.forbid_all_trade_at_limit = forbid_all_trade_at_limit

    def _select_instruments(self, pred_score, current_stock_list, sellable=None):
        return select_topk_dropout(
            pred_score,
            current_stock_list,
            topk=self.topk,
            n_drop=self.n_drop,
            initial_buy_count=self.initial_buy_count,
            sellable=sellable,
            force_sell_rank=self.force_sell_rank,
        )

    def _sellable_holdings(self, current_stock_list, position, start_time, end_time):
        """当日真正卖得掉的持仓：可成交且已满足 hold_thresh。"""
        bar = self.trade_calendar.get_freq()
        return [
            code
            for code in current_stock_list
            if self.trade_exchange.is_stock_tradable(
                stock_id=code,
                start_time=start_time,
                end_time=end_time,
                direction=None if self.forbid_all_trade_at_limit else OrderDir.SELL,
            )
            and position.get_stock_count(code, bar=bar) >= self.hold_thresh
        ]

    def _is_force_sell(self, code, pred_score) -> bool:
        if self.force_sell_rank is None:
            return False
        ranked = stable_rank_scores(pred_score)
        if code not in ranked.index:
            return True
        return int(ranked.index.get_loc(code)) + 1 > int(self.force_sell_rank)

    def generate_trade_decision(self, execute_result=None):
        # get the number of trading step finished, trade_step can be [0, 1, 2, ..., trade_len - 1]
        trade_step = self.trade_calendar.get_trade_step()
        trade_start_time, trade_end_time = self.trade_calendar.get_step_time(trade_step)
        pred_start_time, pred_end_time = self.trade_calendar.get_step_time(trade_step, shift=1)
        pred_score = self.signal.get_signal(start_time=pred_start_time, end_time=pred_end_time)
        # NOTE: the current version of topk dropout strategy can't handle pd.DataFrame(multiple signal)
        # So it only leverage the first col of signal
        if isinstance(pred_score, pd.DataFrame):
            pred_score = pred_score.iloc[:, 0]
        if pred_score is None:
            return TradeDecisionWO([], self)
        if self.only_tradable:
            # If The strategy only consider tradable stock when make decision
            # It needs following actions to filter stocks
            def get_first_n(li, n, reverse=False):
                cur_n = 0
                res = []
                for si in reversed(li) if reverse else li:
                    if self.trade_exchange.is_stock_tradable(
                        stock_id=si, start_time=trade_start_time, end_time=trade_end_time
                    ):
                        res.append(si)
                        cur_n += 1
                        if cur_n >= n:
                            break
                return res[::-1] if reverse else res

            def get_last_n(li, n):
                return get_first_n(li, n, reverse=True)

            def filter_stock(li):
                return [
                    si
                    for si in li
                    if self.trade_exchange.is_stock_tradable(
                        stock_id=si, start_time=trade_start_time, end_time=trade_end_time
                    )
                ]

        else:
            # Otherwise, the stock will make decision without the stock tradable info
            def get_first_n(li, n):
                return list(li)[:n]

            def get_last_n(li, n):
                return list(li)[-n:]

            def filter_stock(li):
                return li

        current_temp: Position = copy.deepcopy(self.trade_position)
        # generate order list for this adjust date
        sell_order_list = []
        buy_order_list = []
        # load score
        cash = current_temp.get_cash()
        current_stock_list = current_temp.get_stock_list()
        decision_total_value = current_temp.calculate_value()
        staged_initialization = (
            self.initial_buy_count is not None
            and len(current_stock_list) < self.topk
        )
        if (
            not self.only_tradable
            and self.method_buy == "top"
            and self.method_sell == "bottom"
        ):
            selection = self._select_instruments(
                pred_score,
                current_stock_list,
                sellable=self._sellable_holdings(
                    current_stock_list, current_temp, trade_start_time, trade_end_time
                ),
            )
            sell = selection.sell
            buy = selection.buy
        else:
            # Preserve the configurable random/tradability-filtered behavior.
            last = pred_score.reindex(current_stock_list).sort_values(ascending=False).index
            if staged_initialization:
                buy = get_first_n(
                    pred_score[~pred_score.index.isin(last)].sort_values(ascending=False).index,
                    min(self.initial_buy_count, self.topk - len(last)),
                )
                sell = []
            elif self.method_buy == "top":
                today = get_first_n(
                    pred_score[~pred_score.index.isin(last)].sort_values(ascending=False).index,
                    self.n_drop + self.topk - len(last),
                )
            elif self.method_buy == "random":
                topk_candi = get_first_n(pred_score.sort_values(ascending=False).index, self.topk)
                candi = list(filter(lambda x: x not in last, topk_candi))
                n = self.n_drop + self.topk - len(last)
                try:
                    today = np.random.choice(candi, n, replace=False)
                except ValueError:
                    today = candi
            else:
                raise NotImplementedError(f"This type of input is not supported")
            if not staged_initialization:
                comb = pred_score.reindex(last.union(pd.Index(today))).sort_values(ascending=False).index

                if self.method_sell == "bottom":
                    sell = last[last.isin(get_last_n(comb, self.n_drop))]
                elif self.method_sell == "random":
                    candi = filter_stock(last)
                    try:
                        sell = pd.Index(np.random.choice(candi, self.n_drop, replace=False) if len(last) else [])
                    except ValueError:  # No enough candidates
                        sell = candi
                else:
                    raise NotImplementedError(f"This type of input is not supported")
                buy = today[: len(sell) + self.topk - len(last)]
        for code in current_stock_list:
            if not self.trade_exchange.is_stock_tradable(
                stock_id=code,
                start_time=trade_start_time,
                end_time=trade_end_time,
                direction=None if self.forbid_all_trade_at_limit else OrderDir.SELL,
            ):
                continue
            if code in sell:
                # check hold limit；掉出 force_sell_rank 的票不受最短持仓约束
                time_per_step = self.trade_calendar.get_freq()
                if (
                    current_temp.get_stock_count(code, bar=time_per_step) < self.hold_thresh
                    and not self._is_force_sell(code, pred_score)
                ):
                    continue
                # sell order
                sell_amount = current_temp.get_stock_amount(code=code)
                # sell_amount = self.trade_exchange.round_amount_by_trade_unit(sell_amount, factor)
                sell_order = Order(
                    stock_id=code,
                    amount=sell_amount,
                    start_time=trade_start_time,
                    end_time=trade_end_time,
                    direction=Order.SELL,  # 0 for sell, 1 for buy
                )
                # is order executable
                if self.trade_exchange.check_order(sell_order):
                    sell_order_list.append(sell_order)
                    trade_val, trade_cost, trade_price = self.trade_exchange.deal_order(
                        sell_order, position=current_temp
                    )
                    # update cash
                    cash += trade_val - trade_cost
        # buy new stock
        # 按实际成交的卖出后的持仓数收敛买入数：计划卖单可能因停牌/hold_thresh 落空，
        # 若仍按计划买入，持仓会超过 topk 并让次日的买入预算变成 0，组合就此冻死。
        buy = cap_buy_to_free_slots(
            buy, held_count=len(current_temp.get_stock_list()), topk=self.topk
        )
        value = calculate_topk_buy_value(
            cash=cash,
            total_value=decision_total_value,
            buy_count=len(buy),
            risk_degree=self.risk_degree,
            topk=self.topk,
            staged=staged_initialization,
        )

        # open_cost should be considered in the real trading environment, while the backtest in evaluate.py does not
        # consider it as the aim of demo is to accomplish same strategy as evaluate.py, so comment out this line
        # value = value / (1+self.trade_exchange.open_cost) # set open_cost limit
        for code in buy:
            # check is stock suspended
            if not self.trade_exchange.is_stock_tradable(
                stock_id=code,
                start_time=trade_start_time,
                end_time=trade_end_time,
                direction=None if self.forbid_all_trade_at_limit else OrderDir.BUY,
            ):
                continue
            # buy order
            buy_price = self.trade_exchange.get_deal_price(
                stock_id=code, start_time=trade_start_time, end_time=trade_end_time, direction=OrderDir.BUY
            )
            buy_amount = value / buy_price
            factor = self.trade_exchange.get_factor(stock_id=code, start_time=trade_start_time, end_time=trade_end_time)
            buy_amount = self.trade_exchange.round_amount_by_trade_unit(buy_amount, factor)
            buy_order = Order(
                stock_id=code,
                amount=buy_amount,
                start_time=trade_start_time,
                end_time=trade_end_time,
                direction=Order.BUY,  # 1 for buy
            )
            buy_order_list.append(buy_order)
        return TradeDecisionWO(sell_order_list + buy_order_list, self)


class ExposureControlledTopkStrategy(TopkDropoutStrategy):
    """Topk selection with prior-close proportional trims and sell-then-buy caps.

    ``exposure_caps`` is indexed by signal day, never execution day. Qlib stores
    adjusted amounts; the shared live allocator receives real shares and raw
    prior closes. Buys use execution-day prices and the actual simulated sell
    proceeds, including inventory whose sale failed.
    """

    def __init__(
        self, *, exposure_caps: pd.Series, max_positions: int,
        rebalance_band: float, min_trade_value: float, normal_exposure: float = 1.0,
        **topk_kwargs,
    ):
        super().__init__(**topk_kwargs)
        if max_positions != self.topk or isinstance(max_positions, bool) or max_positions <= 0:
            raise ValueError("max_positions must equal topk")
        if self.only_tradable or self.method_buy != "top" or self.method_sell != "bottom":
            raise ValueError("exposure strategy requires deterministic TopkDropout selection")
        if self.initial_buy_count is not None or self.forbid_all_trade_at_limit:
            raise ValueError("exposure strategy requires unstaged directional-limit execution")
        if not math.isfinite(rebalance_band) or not 0 <= rebalance_band <= 1:
            raise ValueError("invalid rebalance_band")
        if not math.isfinite(min_trade_value) or min_trade_value < 0:
            raise ValueError("invalid min_trade_value")
        caps = exposure_caps.copy()
        caps.index = pd.DatetimeIndex(caps.index).normalize()
        if not caps.index.is_unique or not caps.index.is_monotonic_increasing:
            raise ValueError("exposure caps require sorted unique signal dates")
        if not np.isfinite(caps.to_numpy(dtype=float)).all() or not caps.between(0, 1, inclusive="right").all():
            raise ValueError("exposure caps must be finite and in (0, 1]")
        if not math.isfinite(normal_exposure) or not 0 < normal_exposure <= 1:
            raise ValueError("invalid normal_exposure")
        self.exposure_caps = caps
        self.max_positions = max_positions
        self.rebalance_band = rebalance_band
        self.min_trade_value = min_trade_value
        self.normal_exposure = normal_exposure
        self.exposure_audit = []
        self.exposure_fills = []

    def post_exe_step(self, execute_result):
        super().post_exe_step(execute_result)
        for order, value, cost, price in execute_result or []:
            self.exposure_fills.append({
                "datetime": str(pd.Timestamp(order.start_time).date()),
                "instrument": order.stock_id,
                "side": "buy" if order.direction == Order.BUY else "sell",
                "amount": float(order.amount), "deal_amount": float(order.deal_amount),
                "trade_value": float(value), "trade_cost": float(cost), "trade_price": float(price),
            })

    @staticmethod
    def _positive(value, label):
        if value is None or not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError(f"invalid {label}")
        return float(value)

    def _blocked_decision(self, signal_day, trade_day, cap, reason, sells=()):
        """A missing quote blocks the affected live phase, never values it at zero.

        Qlib still marks the account with its established suspended-price policy;
        these marks are not accepted as fresh prices for any buy allocation.
        """
        self.exposure_audit.append({
            "signal_date": str(signal_day.date()), "trade_date": str(trade_day.date()),
            "cap": cap, "nav": None, "kept_weight": None, "kept_target_weight": None,
            "action": "BLOCKED", "blocked_reason": reason,
            "trim_count": 0, "topup_count": 0, "sell_count": len(sells), "buy_count": 0,
            "headroom": 0.0, "execution_nav": None, "held_value": None,
            "requested_buy_value": 0.0, "buy_scale": 0.0,
        })
        return TradeDecisionWO(list(sells), self)

    def generate_trade_decision(self, execute_result=None):
        step = self.trade_calendar.get_trade_step()
        start, end = self.trade_calendar.get_step_time(step)
        prior_start, prior_end = self.trade_calendar.get_step_time(step, shift=1)
        signal_day = pd.Timestamp(prior_start).normalize()
        trade_day = pd.Timestamp(start).normalize()
        if signal_day >= trade_day:
            raise ValueError("exposure signal date must precede trade date")
        if step == 0:
            self.exposure_audit = []
            self.exposure_fills = []
            cap = self.normal_exposure
        else:
            if signal_day not in self.exposure_caps.index:
                raise ValueError(f"missing exposure cap for {signal_day.date()}")
            cap = float(self.exposure_caps.loc[signal_day])
        score = self.signal.get_signal(start_time=prior_start, end_time=prior_end)
        if isinstance(score, pd.DataFrame):
            score = score.iloc[:, 0]
        if score is None or stable_rank_scores(score).empty:
            if step != 0 or self.trade_position.get_stock_list():
                raise ValueError("missing finite prediction scores for exposure execution")
            # Historical score artifacts often start on the first evaluated
            # day. With no earlier score an empty account waits one session.
            self.exposure_audit.append({
                "signal_date": str(signal_day.date()), "trade_date": str(trade_day.date()),
                "cap": cap, "nav": self.trade_position.get_cash(),
                "kept_weight": 0.0, "kept_target_weight": cap, "action": "HOLD",
                "trim_count": 0, "topup_count": 0, "sell_count": 0, "buy_count": 0,
                "headroom": 0.0, "execution_nav": self.trade_position.get_cash(),
                "held_value": 0.0, "requested_buy_value": 0.0, "buy_scale": 0.0,
            })
            return TradeDecisionWO([], self)
        current = copy.deepcopy(self.trade_position)
        names = sorted(current.get_stock_list())
        # Fix valuation and real-share conversion before executing any sale.
        prior = {}
        for code in names:
            try:
                price = self._positive(self.trade_exchange.get_close(
                    stock_id=code, start_time=prior_start, end_time=prior_end,
                ), f"prior close for {code}")
                factor = self._positive(self.trade_exchange.get_factor(
                    stock_id=code, start_time=prior_start, end_time=prior_end,
                ), f"prior factor for {code}")
            except ValueError as error:
                return self._blocked_decision(signal_day, trade_day, cap, str(error))
            prior[code] = (price, factor)
        nav = current.get_cash() + sum(current.get_stock_amount(c) * prior[c][0] for c in names)
        nav = self._positive(nav, "prior NAV")
        # Planning happens at the prior close. Tomorrow's limit/suspension is
        # unknowable to the publisher and may not substitute another dropout.
        sellable = [c for c in names if current.get_stock_count(
            c, bar=self.trade_calendar.get_freq(),
        ) >= self.hold_thresh]
        selection = self._select_instruments(score, names, sellable=sellable)
        exits = [c for c in selection.sell if c in sellable or self._is_force_sell(c, score)]
        new_buys = list(selection.buy[:max(len(exits) + self.topk - len(names), 0)])
        if len(names) > self.topk:
            new_buys = []
        prior_shares = {c: int(round(current.get_stock_amount(c) * prior[c][1])) for c in names}
        kept = [Holding(c, prior_shares[c], prior[c][0] / prior[c][1], c in sellable)
                for c in names if c not in exits]
        # Freeze all quantities/weights BEFORE any execution. A failed full
        # exit affects only the later buy slots and cap, not other trim sizes.
        plan = plan_exposure_rebalance(
            kept=kept, new_buys=new_buys, nav=nav, cap=cap, max_positions=self.max_positions,
            band=self.rebalance_band, min_trade_value=self.min_trade_value,
        )
        sells, buys = [], []
        share_rounding_residual = {}

        def sell(code, shares):
            if not self.trade_exchange.is_stock_tradable(
                stock_id=code, start_time=start, end_time=end, direction=OrderDir.SELL,
            ):
                return
            factor = self.trade_exchange.get_factor(stock_id=code, start_time=start, end_time=end)
            if factor is None or not math.isfinite(float(factor)) or factor <= 0:
                return
            available = int(round(current.get_stock_amount(code) * factor))
            if shares <= 0 or shares > available:
                return
            if shares != available and (shares % 100 or shares < min_lot(code)):
                return
            actual_amount = current.get_stock_amount(code)
            if shares == available:
                # Qlib's split/dividend adjustment can represent 10 real
                # shares as 10.1. Once the frozen quantity equals the integer
                # execution holding, clear only this bounded (<0.5 share)
                # representation residual so it cannot occupy a slot forever.
                share_rounding_residual[code] = actual_amount * factor - shares
                amount = actual_amount
            else:
                amount = min(shares / factor, actual_amount)
            order = Order(stock_id=code, amount=amount, start_time=start, end_time=end, direction=Order.SELL)
            if self.trade_exchange.check_order(order):
                sells.append(order)
                self.trade_exchange.deal_order(order, position=current)

        for code in sorted(exits):
            sell(code, prior_shares[code])
        for code, shares in sorted(plan.trims.items()):
            sell(code, shares)
        held = sorted(current.get_stock_list())
        held_value = {}
        for code in held:
            try:
                price = self._positive(self.trade_exchange.get_close(
                    stock_id=code, start_time=start, end_time=end,
                ), f"execution close for {code}")
            except ValueError as error:
                return self._blocked_decision(signal_day, trade_day, cap, str(error), sells)
            held_value[code] = current.get_stock_amount(code) * price
        cash = current.get_cash()
        total = cash + sum(held_value.values())
        weights = {c: w for c, w in plan.topup_weights.items() if c in held}
        if len(names) > self.topk:
            weights = {}
        new_buys = cap_buy_to_free_slots(new_buys, held_count=len(held), topk=self.max_positions)
        weights.update({c: plan.new_buy_weight for c in new_buys if c not in held})
        wants = {c: max(0.0, weights[c] * total - held_value.get(c, 0.0)) for c in sorted(weights)}
        fee_buffer = 0.0006 * total + 2 * 5.0 * len(wants)
        headroom = max(0.0, cap * total - sum(held_value.values()) - fee_buffer)
        requested = sum(wants.values())
        scale = min(1.0, min(cash, headroom) / requested) if requested > 0 else 0.0
        for code, want in wants.items():
            if not self.trade_exchange.is_stock_tradable(
                stock_id=code, start_time=start, end_time=end, direction=OrderDir.BUY,
            ):
                continue
            price = self._positive(self.trade_exchange.get_deal_price(
                stock_id=code, start_time=start, end_time=end, direction=OrderDir.BUY,
            ), f"buy price for {code}")
            factor = self._positive(self.trade_exchange.get_factor(
                stock_id=code, start_time=start, end_time=end,
            ), f"buy factor for {code}")
            amount = self.trade_exchange.round_amount_by_trade_unit(want * scale / price, factor)
            if amount * factor + 1e-6 < min_lot(code):
                continue
            buys.append(Order(stock_id=code, amount=amount, start_time=start, end_time=end, direction=Order.BUY))
        self.exposure_audit.append({
            "signal_date": str(signal_day.date()), "trade_date": str(trade_day.date()),
            "cap": cap, "nav": nav, "kept_weight": plan.kept_weight,
            "kept_target_weight": plan.kept_target_weight, "action": plan.action,
            "trim_count": len(plan.trims), "topup_count": len(plan.topup_weights),
            "sell_count": len(sells), "buy_count": len(buys), "headroom": headroom,
            "execution_nav": total, "held_value": sum(held_value.values()),
            "requested_buy_value": requested, "buy_scale": scale,
            "integer_share_residuals": share_rounding_residual,
        })
        return TradeDecisionWO(sells + buys, self)


class DailyTopkStrategy(TopkDropoutStrategy):
    """每日把持仓换成当日分数最高的 topk，无 n_drop / hold 缓冲。"""

    def __init__(self, *, topk, n_drop=None, hold_thresh=1, **kwargs):
        super().__init__(topk=topk, n_drop=topk, hold_thresh=1, **kwargs)

    def _select_instruments(self, pred_score, current_stock_list, sellable=None):
        return select_daily_topk(
            pred_score, current_stock_list, topk=self.topk, sellable=sellable
        )


class CohortLadderStrategy(BaseSignalStrategy):
    """真阶梯：每日买入当日 top-k，每只持满 ``horizon`` 天到期无条件卖出。

    这对齐 Phase M 主格 top-k × h 的分层选股与到期规则；动态资金、交易约束和收益
    归属不同，实际账户年化不与标签年化恒等。与 ``TopkDropoutStrategy`` 的区别见
    ``qlib.contrib.strategy.cohort_ladder`` 的模块说明：退出看持有天数而非打分排名，
    且同一只票允许被多个分层同时持有。
    """

    def __init__(
        self,
        *,
        topk: int,
        horizon: int,
        only_tradable: bool = False,
        forbid_all_trade_at_limit: bool = True,
        force_sell_rank: int | None = None,
        refill_force_sell: bool = False,
        **kwargs,
    ):
        super().__init__(**kwargs)
        if topk <= 0:
            raise ValueError("topk must be a positive integer")
        if horizon <= 0:
            raise ValueError("horizon must be a positive integer")
        if force_sell_rank is not None and int(force_sell_rank) < 1:
            raise ValueError("force_sell_rank must be a positive integer or None")
        self.topk = int(topk)
        self.horizon = int(horizon)
        self.only_tradable = only_tradable
        self.forbid_all_trade_at_limit = forbid_all_trade_at_limit
        self.force_sell_rank = None if force_sell_rank is None else int(force_sell_rank)
        self.refill_force_sell = bool(refill_force_sell)
        self._ledger = CohortLedger(horizon=self.horizon)

    def _tradable(self, code, direction, start_time, end_time) -> bool:
        return self.trade_exchange.is_stock_tradable(
            stock_id=code,
            start_time=start_time,
            end_time=end_time,
            direction=None if self.forbid_all_trade_at_limit else direction,
        )

    def generate_trade_decision(self, execute_result=None):
        trade_step = self.trade_calendar.get_trade_step()
        trade_start_time, trade_end_time = self.trade_calendar.get_step_time(trade_step)
        pred_start_time, pred_end_time = self.trade_calendar.get_step_time(trade_step, shift=1)
        if trade_step == 0:
            # 同一个策略实例可能被复用于多次回测，账龄必须从头算
            self._ledger = CohortLedger(horizon=self.horizon)
        pred_score = self.signal.get_signal(start_time=pred_start_time, end_time=pred_end_time)
        if isinstance(pred_score, pd.DataFrame):
            pred_score = pred_score.iloc[:, 0]
        if pred_score is None:
            return TradeDecisionWO([], self)

        current_temp: Position = copy.deepcopy(self.trade_position)
        decision_total_value = current_temp.calculate_value()
        self._ledger.reconcile(current_temp.get_stock_amount_dict())

        sell_order_list = []
        sold: dict[str, float] = {}
        force_proceeds = 0.0
        position_amounts = current_temp.get_stock_amount_dict()
        extracted = self._ledger.extract(
            force_sell_names(pred_score, self._ledger.holdings(), self.force_sell_rank)
        )
        due = ledger_sell_amounts(self._ledger.due(), position_amounts)
        to_sell = dict(due)
        for code, amount in ledger_sell_amounts(extracted, position_amounts).items():
            to_sell[code] = to_sell.get(code, 0.0) + amount
        for code, amount in to_sell.items():
            if not self._tradable(code, OrderDir.SELL, trade_start_time, trade_end_time):
                continue
            sell_order = Order(
                stock_id=code,
                amount=amount,
                start_time=trade_start_time,
                end_time=trade_end_time,
                direction=Order.SELL,
            )
            if not self.trade_exchange.check_order(sell_order):
                continue
            sell_order_list.append(sell_order)
            trade_val, _, _ = self.trade_exchange.deal_order(sell_order, position=current_temp)
            dealt = getattr(sell_order, "deal_amount", None)
            sold[code] = float(amount if dealt is None else dealt)
            if code in extracted:
                force_proceeds += float(trade_val)
        self._ledger.settle({code: amount for code, amount in sold.items() if code in due})
        self._ledger.park_unsold(
            {
                code: amount - sold.get(code, 0.0)
                for code, amount in extracted.items()
                if amount - sold.get(code, 0.0) > 1e-9
            }
        )

        is_buyable = lambda code: self._tradable(
            code, OrderDir.BUY, trade_start_time, trade_end_time
        )
        buy = select_ladder_buys(pred_score, k=self.topk, is_buyable=is_buyable)
        budget = cohort_budget(
            total_value=decision_total_value,
            cash=current_temp.get_cash(),
            risk_degree=self.risk_degree,
            horizon=self.horizon,
        )
        buy_order_list, filled, spent = self._orders_for_names(
            buy, budget, trade_start_time, trade_end_time
        )
        force_sold = tuple(code for code in extracted if sold.get(code, 0.0) > 1e-9)
        if self.refill_force_sell and force_sold:
            refills = select_ladder_refills(
                pred_score,
                n=len(force_sold),
                exclude=set(buy) | set(self._ledger.holdings()),
                is_buyable=is_buyable,
            )
            refill_budget = min(force_proceeds, max(current_temp.get_cash() - spent, 0.0))
            extra_orders, extra_filled, _ = self._orders_for_names(
                refills, refill_budget, trade_start_time, trade_end_time
            )
            buy_order_list.extend(extra_orders)
            for code, amount in extra_filled.items():
                filled[code] = filled.get(code, 0.0) + amount
        # 空分层也要占位：漏记一天会让整条阶梯的账龄提前一天，到期日全部错位
        self._ledger.add(filled)
        return TradeDecisionWO(sell_order_list + buy_order_list, self)

    def _orders_for_names(self, names, budget, trade_start_time, trade_end_time):
        orders = []
        filled: dict[str, float] = {}
        spent = 0.0
        if not names or budget <= 0:
            return orders, filled, spent
        value = float(budget) / len(names)
        for code in names:
            buy_price = self.trade_exchange.get_deal_price(
                stock_id=code,
                start_time=trade_start_time,
                end_time=trade_end_time,
                direction=OrderDir.BUY,
            )
            if not buy_price or not np.isfinite(buy_price):
                continue
            factor = self.trade_exchange.get_factor(
                stock_id=code, start_time=trade_start_time, end_time=trade_end_time
            )
            buy_amount = self.trade_exchange.round_amount_by_trade_unit(
                value / buy_price, factor
            )
            if buy_amount <= 0:
                continue
            orders.append(
                Order(
                    stock_id=code,
                    amount=buy_amount,
                    start_time=trade_start_time,
                    end_time=trade_end_time,
                    direction=Order.BUY,
                )
            )
            filled[code] = filled.get(code, 0.0) + float(buy_amount)
            spent += float(buy_amount) * float(buy_price)
        return orders, filled, spent


class WeightStrategyBase(BaseSignalStrategy):
    # TODO:
    # 1. Supporting leverage the get_range_limit result from the decision
    # 2. Supporting alter_outer_trade_decision
    # 3. Supporting checking the availability of trade decision
    def __init__(
        self,
        *,
        order_generator_cls_or_obj=OrderGenWOInteract,
        **kwargs,
    ):
        """
        signal :
            the information to describe a signal. Please refer to the docs of `qlib.backtest.signal.create_signal_from`
            the decision of the strategy will base on the given signal
        trade_exchange : Exchange
            exchange that provides market info, used to deal order and generate report

            - If `trade_exchange` is None, self.trade_exchange will be set with common_infra
            - It allowes different trade_exchanges is used in different executions.
            - For example:

                - In daily execution, both daily exchange and minutely are usable, but the daily exchange is recommended because it runs faster.
                - In minutely execution, the daily exchange is not usable, only the minutely exchange is recommended.
        """
        super().__init__(**kwargs)

        if isinstance(order_generator_cls_or_obj, type):
            self.order_generator: OrderGenerator = order_generator_cls_or_obj()
        else:
            self.order_generator: OrderGenerator = order_generator_cls_or_obj

    def generate_target_weight_position(self, score, current, trade_start_time, trade_end_time):
        """
        Generate target position from score for this date and the current position.The cash is not considered in the position

        Parameters
        -----------
        score : pd.Series
            pred score for this trade date, index is stock_id, contain 'score' column.
        current : Position()
            current position.
        trade_start_time: pd.Timestamp
        trade_end_time: pd.Timestamp
        """
        raise NotImplementedError()

    def generate_trade_decision(self, execute_result=None):
        # generate_trade_decision
        # generate_target_weight_position() and generate_order_list_from_target_weight_position() to generate order_list

        # get the number of trading step finished, trade_step can be [0, 1, 2, ..., trade_len - 1]
        trade_step = self.trade_calendar.get_trade_step()
        trade_start_time, trade_end_time = self.trade_calendar.get_step_time(trade_step)
        pred_start_time, pred_end_time = self.trade_calendar.get_step_time(trade_step, shift=1)
        pred_score = self.signal.get_signal(start_time=pred_start_time, end_time=pred_end_time)
        if pred_score is None:
            return TradeDecisionWO([], self)
        current_temp = copy.deepcopy(self.trade_position)
        assert isinstance(current_temp, Position)  # Avoid InfPosition

        target_weight_position = self.generate_target_weight_position(
            score=pred_score, current=current_temp, trade_start_time=trade_start_time, trade_end_time=trade_end_time
        )
        order_list = self.order_generator.generate_order_list_from_target_weight_position(
            current=current_temp,
            trade_exchange=self.trade_exchange,
            risk_degree=self.get_risk_degree(trade_step),
            target_weight_position=target_weight_position,
            pred_start_time=pred_start_time,
            pred_end_time=pred_end_time,
            trade_start_time=trade_start_time,
            trade_end_time=trade_end_time,
        )
        return TradeDecisionWO(order_list, self)


class EnhancedIndexingStrategy(WeightStrategyBase):
    """Enhanced Indexing Strategy

    Enhanced indexing combines the arts of active management and passive management,
    with the aim of outperforming a benchmark index (e.g., S&P 500) in terms of
    portfolio return while controlling the risk exposure (a.k.a. tracking error).

    Users need to prepare their risk model data like below:

    .. code-block:: text

        ├── /path/to/riskmodel
        ├──── 20210101
        ├────── factor_exp.{csv|pkl|h5}
        ├────── factor_cov.{csv|pkl|h5}
        ├────── specific_risk.{csv|pkl|h5}
        ├────── blacklist.{csv|pkl|h5}  # optional

    The risk model data can be obtained from risk data provider. You can also use
    `qlib.model.riskmodel.structured.StructuredCovEstimator` to prepare these data.

    Args:
        riskmodel_path (str): risk model path
        name_mapping (dict): alternative file names
    """

    FACTOR_EXP_NAME = "factor_exp.pkl"
    FACTOR_COV_NAME = "factor_cov.pkl"
    SPECIFIC_RISK_NAME = "specific_risk.pkl"
    BLACKLIST_NAME = "blacklist.pkl"

    def __init__(
        self,
        *,
        riskmodel_root,
        market="csi500",
        turn_limit=None,
        name_mapping={},
        optimizer_kwargs={},
        verbose=False,
        **kwargs,
    ):
        super().__init__(**kwargs)

        self.logger = get_module_logger("EnhancedIndexingStrategy")

        self.riskmodel_root = riskmodel_root
        self.market = market
        self.turn_limit = turn_limit

        self.factor_exp_path = name_mapping.get("factor_exp", self.FACTOR_EXP_NAME)
        self.factor_cov_path = name_mapping.get("factor_cov", self.FACTOR_COV_NAME)
        self.specific_risk_path = name_mapping.get("specific_risk", self.SPECIFIC_RISK_NAME)
        self.blacklist_path = name_mapping.get("blacklist", self.BLACKLIST_NAME)

        self.optimizer = EnhancedIndexingOptimizer(**optimizer_kwargs)

        self.verbose = verbose

        self._riskdata_cache = {}

    def get_risk_data(self, date):
        if date in self._riskdata_cache:
            return self._riskdata_cache[date]

        root = self.riskmodel_root + "/" + date.strftime("%Y%m%d")
        if not os.path.exists(root):
            return None

        factor_exp = load_dataset(root + "/" + self.factor_exp_path, index_col=[0])
        factor_cov = load_dataset(root + "/" + self.factor_cov_path, index_col=[0])
        specific_risk = load_dataset(root + "/" + self.specific_risk_path, index_col=[0])

        if not factor_exp.index.equals(specific_risk.index):
            # NOTE: for stocks missing specific_risk, we always assume it has the highest volatility
            specific_risk = specific_risk.reindex(factor_exp.index, fill_value=specific_risk.max())

        universe = factor_exp.index.tolist()

        blacklist = []
        if os.path.exists(root + "/" + self.blacklist_path):
            blacklist = load_dataset(root + "/" + self.blacklist_path).index.tolist()

        self._riskdata_cache[date] = factor_exp.values, factor_cov.values, specific_risk.values, universe, blacklist

        return self._riskdata_cache[date]

    def generate_target_weight_position(self, score, current, trade_start_time, trade_end_time):
        trade_date = trade_start_time
        pre_date = get_pre_trading_date(trade_date, future=True)  # previous trade date

        # load risk data
        outs = self.get_risk_data(pre_date)
        if outs is None:
            self.logger.warning(f"no risk data for {pre_date:%Y-%m-%d}, skip optimization")
            return None
        factor_exp, factor_cov, specific_risk, universe, blacklist = outs

        # transform score
        # NOTE: for stocks missing score, we always assume they have the lowest score
        score = score.reindex(universe).fillna(score.min()).values

        # get current weight
        # NOTE: if a stock is not in universe, its current weight will be zero
        cur_weight = current.get_stock_weight_dict(only_stock=False)
        cur_weight = np.array([cur_weight.get(stock, 0) for stock in universe])
        assert all(cur_weight >= 0), "current weight has negative values"
        cur_weight = cur_weight / self.get_risk_degree(trade_date)  # sum of weight should be risk_degree
        if cur_weight.sum() > 1 and self.verbose:
            self.logger.warning(f"previous total holdings excess risk degree (current: {cur_weight.sum()})")

        # load bench weight
        bench_weight = D.features(
            D.instruments("all"), [f"${self.market}_weight"], start_time=pre_date, end_time=pre_date
        ).squeeze()
        bench_weight.index = bench_weight.index.droplevel(level="datetime")
        bench_weight = bench_weight.reindex(universe).fillna(0).values

        # whether stock tradable
        # NOTE: currently we use last day volume to check whether tradable
        tradable = D.features(D.instruments("all"), ["$volume"], start_time=pre_date, end_time=pre_date).squeeze()
        tradable.index = tradable.index.droplevel(level="datetime")
        tradable = tradable.reindex(universe).gt(0).values
        mask_force_hold = ~tradable

        # mask force sell
        mask_force_sell = np.array([stock in blacklist for stock in universe], dtype=bool)

        # optimize
        weight = self.optimizer(
            r=score,
            F=factor_exp,
            cov_b=factor_cov,
            var_u=specific_risk**2,
            w0=cur_weight,
            wb=bench_weight,
            mfh=mask_force_hold,
            mfs=mask_force_sell,
        )

        target_weight_position = {stock: weight for stock, weight in zip(universe, weight) if weight > 0}

        if self.verbose:
            self.logger.info("trade date: {:%Y-%m-%d}".format(trade_date))
            self.logger.info("number of holding stocks: {}".format(len(target_weight_position)))
            self.logger.info("total holding weight: {:.6f}".format(weight.sum()))

        return target_weight_position
