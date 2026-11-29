"""Exposure execution uses prior-close decisions and real-share lot rounding."""
import pandas as pd
import pytest

from qlib.backtest.decision import Order
from qlib.contrib.strategy.signal_strategy import ExposureControlledTopkStrategy


class Infra:
    def __init__(self, **values):
        self.values = values

    def get(self, key):
        return self.values[key]


class Calendar:
    def __init__(self, step=1):
        self.step = step

    def get_trade_step(self):
        return self.step

    def get_step_time(self, step=None, shift=0):
        step = self.step if step is None else step
        day = pd.Timestamp("2026-11-25") + pd.Timedelta(days=step - shift)
        return day, day

    def get_freq(self):
        return "day"


class Position:
    def __init__(self, amounts, cash, count=5):
        self.amounts, self.cash, self.count = dict(amounts), cash, count

    def get_stock_list(self):
        return list(self.amounts)

    def get_stock_amount(self, code):
        return self.amounts[code]

    def get_stock_count(self, code, bar):
        return self.count

    def get_stock_price(self, code):
        return 10.0

    def get_cash(self):
        return self.cash

    def calculate_value(self):
        return self.cash + sum(self.amounts.values()) * 10.0


class Exchange:
    def __init__(self, *, blocked=(), price=10.0, factor=1.0):
        self.blocked, self.price, self.factor = set(blocked), price, factor

    def is_stock_tradable(self, stock_id, **kwargs):
        return stock_id not in self.blocked

    def check_order(self, order):
        return order.stock_id not in self.blocked and order.amount > 0

    def get_close(self, stock_id, **kwargs):
        return self.price if pd.Timestamp(kwargs["start_time"]) >= pd.Timestamp("2026-11-26") else 10.0

    def get_deal_price(self, stock_id, **kwargs):
        return self.price

    def get_factor(self, stock_id, **kwargs):
        return self.factor

    def round_amount_by_trade_unit(self, amount, factor):
        return int(amount * factor // 100) * 100 / factor

    def deal_order(self, order, position):
        order.deal_amount = order.amount
        value = order.amount * self.price
        position.amounts[order.stock_id] -= order.amount
        if position.amounts[order.stock_id] <= 1e-8:
            del position.amounts[order.stock_id]
        position.cash += value
        return value, 0.0, self.price


def build(*, cap=0.382, amounts=None, cash=0, blocked=(), price=10, factor=1, step=1, scores=None, n_drop=0):
    amounts = amounts if amounts is not None else {f"SH60000{i}": 2000 for i in range(5)}
    strategy = ExposureControlledTopkStrategy(
        exposure_caps=pd.Series([cap, 1.0], index=pd.to_datetime(["2026-11-25", "2026-11-26"])),
        max_positions=5, rebalance_band=0.05, min_trade_value=3000,
        topk=5, n_drop=n_drop, hold_thresh=1, force_sell_rank=100,
        risk_degree=1.0, forbid_all_trade_at_limit=False,
        signal=pd.Series(dtype=float),
    )
    strategy.level_infra = Infra(trade_calendar=Calendar(step))
    strategy.common_infra = Infra(trade_account=Infra())
    strategy.common_infra.values["trade_account"].current_position = Position(amounts, cash)
    strategy._trade_exchange = Exchange(blocked=blocked, price=price, factor=factor)
    scores = scores if scores is not None else pd.Series({code: 10 - i for i, code in enumerate(amounts)})
    strategy.signal = type("Scores", (), {"get_signal": lambda self, **kwargs: scores})()
    return strategy


def test_defensive_orders_use_previous_signal_cap_and_trim_real_lots():
    s = build()
    orders = s.generate_trade_decision().order_list
    assert [(o.stock_id, o.direction, o.amount) for o in orders] == [
        (f"SH60000{i}", Order.SELL, 1200) for i in range(5)
    ]
    assert s.exposure_audit[-1]["cap"] == 0.382
    assert s.exposure_audit[-1]["signal_date"] == "2026-11-25"


def test_recovery_tops_up_existing_holdings_proportionally():
    s = build(cap=1.0, amounts={"SH600000": 2000, "SH600001": 1000}, cash=70000)
    orders = s.generate_trade_decision().order_list
    assert [(o.stock_id, o.direction, o.amount) for o in orders] == [
        ("SH600000", Order.BUY, 4600), ("SH600001", Order.BUY, 2300)
    ]


def test_unsellable_inventory_consumes_headroom():
    s = build(amounts={"SH600000": 5000, "SH600001": 5000}, blocked={"SH600000"})
    orders = s.generate_trade_decision().order_list
    # The Mac plan could not know tomorrow's failed sale: both trims were 3000.
    assert [(o.stock_id, o.direction, o.amount) for o in orders] == [("SH600001", Order.SELL, 3000)]
    assert s.exposure_audit[-1]["headroom"] == 0


def test_price_rise_can_consume_all_new_buy_headroom():
    amounts = {f"SH60000{i}": 1900 for i in range(4)}
    scores = pd.Series({**{c: 10.0 for c in amounts}, "SZ000001": 5.0})
    s = build(cap=0.382, amounts=amounts, cash=24000, blocked=amounts, price=20, scores=scores)
    assert s.generate_trade_decision().order_list == []
    assert s.exposure_audit[-1]["headroom"] == 0


def test_first_day_initializes_normal_even_with_defensive_prior_signal():
    s = build(step=0, amounts={}, cash=100000, scores=pd.Series({"SH600000": 1.0}))
    orders = s.generate_trade_decision().order_list
    assert len(orders) == 1 and orders[0].amount == 2000
    assert s.exposure_audit[-1]["cap"] == 1.0


def test_first_day_without_prior_prediction_leaves_initial_cash():
    s = build(step=0, amounts={}, cash=100000, scores=pd.Series(dtype=float))
    assert s.generate_trade_decision().order_list == []
    assert s.exposure_audit[-1]["cap"] == 1.0


def test_missing_decision_is_rejected_after_initial_day():
    s = build(step=3)
    with pytest.raises(ValueError, match="exposure cap"):
        s.generate_trade_decision()


def test_lots_are_rounded_in_real_shares_not_adjusted_units():
    s = build(factor=2.0)
    orders = s.generate_trade_decision().order_list
    assert all(o.amount == 1200 for o in orders)
    assert all((o.amount * 2) % 100 == 0 for o in orders)


def test_missing_prior_close_fails_closed():
    s = build()
    s.trade_exchange.get_close = lambda **kwargs: float("nan")
    assert s.generate_trade_decision().order_list == []
    assert s.exposure_audit[-1]["action"] == "BLOCKED"
    assert "prior close" in s.exposure_audit[-1]["blocked_reason"]


def test_missing_execution_quote_blocks_buys_after_other_sells():
    s = build(blocked={"SH600000"}, cap=0.382)
    normal_close = s.trade_exchange.get_close
    s.trade_exchange.get_close = lambda stock_id, **kw: (
        float("nan") if stock_id == "SH600000" and pd.Timestamp(kw["start_time"]) == pd.Timestamp("2026-11-26")
        else normal_close(stock_id, **kw)
    )
    orders = s.generate_trade_decision().order_list
    assert orders and all(o.direction == Order.SELL for o in orders)
    assert s.exposure_audit[-1]["action"] == "BLOCKED"
    assert "execution close" in s.exposure_audit[-1]["blocked_reason"]


def test_daily_dropout_retains_shared_selection_and_equal_new_slot():
    scores = pd.Series({**{f"SH60000{i}": 20 - i for i in range(5)}, "SZ000001": 30})
    s = build(cap=0.382, scores=scores, n_drop=1)
    orders = s.generate_trade_decision().order_list
    assert [(o.stock_id, o.direction, o.amount) for o in orders] == [
        ("SH600004", Order.SELL, 2000),
        *[(f"SH60000{i}", Order.SELL, 1200) for i in range(4)],
        ("SZ000001", Order.BUY, 600),
    ]


def test_failed_force_exit_does_not_rewrite_other_frozen_mac_trims():
    from live_trading.modules.order_manager import OrderManager
    amounts = {f"SH60000{i}": 2000 for i in range(5)}
    scores = pd.Series({**{f"SH60000{i}": 20 - i for i in range(4)}, "SZ000001": 1.0})
    s = build(amounts=amounts, scores=scores, n_drop=1, blocked={"SH600004"})
    got = s.generate_trade_decision().order_list
    config = {"strategy": {"topk": 5, "n_drop": 1, "hold_thresh": 1, "force_sell_rank": 100,
                           "risk_degree": 1, "max_positions": 5, "execution_policy": "post_sell_exposure_v1"},
              "exchange": {"trade_unit": 100}, "exposure_control": {"rebalance_band": .05, "min_trade_value": 3000}}
    mac = OrderManager(config).generate_orders(scores, {k: {"shares": v} for k, v in amounts.items()},
                                              0, {k: 10.0 for k in amounts}, 100000, exposure_cap=.382)
    expected = {o["instrument"]: o["target_shares"] for o in mac if o["reason"] == "exposure_trim"}
    assert {o.stock_id: o.amount for o in got if o.direction == Order.SELL} == expected
    assert not any(o.direction == Order.BUY for o in got)


def test_tomorrow_limit_does_not_replace_mac_dropout_name():
    scores = pd.Series({**{f"SH60000{i}": 20 - i for i in range(5)}, "SZ000001": 30.0})
    s = build(cap=1.0, scores=scores, n_drop=1, blocked={"SH600004"})
    # Mac planned only SH600004's exit. A limit at tomorrow's auction must not
    # retrospectively substitute SH600003 for it or create an extra buy slot.
    assert s.generate_trade_decision().order_list == []


def test_factor_change_never_expands_a_frozen_whole_exit():
    s = build(amounts={"SH688001": 250}, cash=0)
    s.trade_exchange.get_factor = lambda stock_id, **kw: (
        2.0 if pd.Timestamp(kw["start_time"]) == pd.Timestamp("2026-11-26") else 1.0
    )
    # Yesterday's whole exit was 250 real shares. At execution this is an odd
    # partial sale against 500 real shares; the relay would skip it.
    assert s.generate_trade_decision().order_list == []


def test_factor_change_preserves_regular_frozen_exit_quantity():
    s = build(amounts={"SH600000": 2000}, cash=0, scores=pd.Series({"SZ000001": 1.0}), n_drop=1)
    s.trade_exchange.get_factor = lambda stock_id, **kw: (
        2.0 if pd.Timestamp(kw["start_time"]) == pd.Timestamp("2026-11-26") else 1.0
    )
    orders = s.generate_trade_decision().order_list
    sells = [o for o in orders if o.direction == Order.SELL]
    assert len(sells) == 1 and sells[0].amount * 2 == 2000


def test_integer_share_representation_does_not_leave_permanent_ghost_positions():
    s = build(amounts={"SH600000": 1000}, cash=0, scores=pd.Series({"SZ000001": 1.0}),
              blocked={"SZ000001"}, n_drop=1)
    s.trade_exchange.get_factor = lambda stock_id, **kw: (
        1.0 if pd.Timestamp(kw["start_time"]) == pd.Timestamp("2026-11-25") else 1.0101
    )
    first = s.generate_trade_decision().order_list
    for order in first:
        s.trade_exchange.deal_order(order, position=s.trade_position)
    assert s.trade_position.get_stock_list() == ["SH600000"]
    s.trade_calendar.step = 2
    second = s.generate_trade_decision().order_list
    for order in second:
        s.trade_exchange.deal_order(order, position=s.trade_position)
    assert s.trade_position.get_stock_list() == []
