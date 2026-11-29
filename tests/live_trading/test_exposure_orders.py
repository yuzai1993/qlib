"""Frozen live allocation and wire contracts for trend/breadth exposure."""
import dataclasses
import json

import pandas as pd
import pytest

from live_trading.modules.order_manager import OrderManager
from live_trading.modules.order_planner import OrderPlanner, PlanError
from live_trading.modules.signal_schema import (
    BatchHeader, SchemaError, SignalOrder, validate_batch, validate_order,
)

PRICE_TYPE = "CLOSE_AUCTION_TOPK_EXPOSURE_V1"
BATCH = "20261201_top5_001"


def _order(**overrides):
    values = dict(
        batch_id=BATCH, client_order_id="20261201001001B", stock_code="600000.SH",
        side="BUY", quantity=0, target_value=0.0, price_type=PRICE_TYPE,
        limit_price=0.0, priority=20, instrument_qlib="SH600000", reason="topk_dropout",
        max_positions=5, cash_risk_degree=0.0, exposure_cap=0.382, target_weight=0.0764,
    )
    values.update(overrides)
    return SignalOrder(**values)


def _header(count):
    return BatchHeader(BATCH, "top5", "2026-12-01", "2026-11-30", "STOCK", "t", count, "")


def _config(**strategy):
    defaults = dict(topk=5, n_drop=1, hold_thresh=1, force_sell_rank=100,
                    risk_degree=1.0, max_positions=5, execution_policy="post_sell_exposure_v1")
    defaults.update(strategy)
    return {
        "strategy": defaults,
        "exchange": {"trade_unit": 100},
        "exposure_control": {"rebalance_band": 0.05, "min_trade_value": 3000.0},
    }


def _setup(shares=2000):
    scores = pd.Series({f"SH60000{i}": float(10 - i) for i in range(7)})
    positions = {code: {"shares": shares} for code in [*scores.index[:4], scores.index[5]]}
    return scores, positions, {code: 10.0 for code in scores.index}


def _sell(code, shares, reason="exposure_trim"):
    return dict(instrument=code, direction="SELL", target_shares=shares,
                reason=reason, shares_are_final=True)


def _buy(code, weight, reason="topk_dropout"):
    return dict(instrument=code, direction="BUY", target_value=0.0,
                target_weight=weight, reason=reason)


def test_legacy_cash_order_bytes_remain_exactly_unchanged():
    line = ('{"batch_id":"20261201_top5_001","cash_risk_degree":1.0,'
            '"client_order_id":"20261201001001B","instrument_qlib":"SH600000",'
            '"limit_price":0.0,"max_positions":5,"price_type":"CLOSE_AUCTION_TOPK_CASH_V1",'
            '"priority":20,"quantity":0,"reason":"topk_dropout","side":"BUY",'
            '"stock_code":"600000.SH","target_value":0.0,"type":"order"}')
    order = SignalOrder.from_dict(json.loads(line))
    assert order.to_json_line() == line
    assert order.exposure_cap == order.target_weight == 0.0


def test_exposure_order_roundtrip_and_buy_sell_validation():
    buy = _order()
    validate_order(buy)
    assert SignalOrder.from_dict(json.loads(buy.to_json_line())) == buy
    validate_order(_order(side="SELL", quantity=250, target_weight=0.0, reason="exposure_trim"))


@pytest.mark.parametrize("changes", [
    {"exposure_cap": 0}, {"exposure_cap": 1.1}, {"exposure_cap": float("nan")},
    {"exposure_cap": True}, {"target_weight": float("inf")}, {"target_weight": True},
    {"max_positions": 0}, {"max_positions": True}, {"cash_risk_degree": 0.9},
    {"cash_risk_degree": False}, {"target_weight": 0}, {"target_weight": 0.4},
    {"target_value": 1000.0}, {"quantity": 100}, {"reason": "exposure_trim"},
    {"side": "SELL", "quantity": 100, "reason": "exposure_trim"},
    {"side": "SELL", "quantity": 100, "target_weight": 0.0, "reason": "exposure_topup"},
    {"price_type": "CLOSE_AUCTION_LIMIT"},
    {"price_type": "CLOSE_AUCTION_TOPK_CASH_V1", "cash_risk_degree": 1.0},
])
def test_exposure_order_rejects_invalid_contract(changes):
    with pytest.raises(SchemaError):
        validate_order(_order(**changes))


@pytest.mark.parametrize("changes", [
    {"exposure_cap": 1.0}, {"max_positions": 4},
    {"price_type": "CLOSE_AUCTION_TOPK_CASH_V1", "cash_risk_degree": 1.0,
     "exposure_cap": 0.0, "target_weight": 0.0},
])
def test_batch_rejects_mismatched_contract(changes):
    second = _order(client_order_id="20261201001002B", stock_code="600001.SH", **changes)
    with pytest.raises(SchemaError):
        validate_batch(_header(2), [_order(), second])


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_batch_rejects_duplicate_or_opposite_symbol(side):
    second = _order(client_order_id="20261201001002" + side[0])
    if side == "SELL":
        second = dataclasses.replace(second, side=side, quantity=100, target_weight=0.0,
                                     reason="exposure_trim")
    with pytest.raises(SchemaError):
        validate_batch(_header(2), [_order(), second])


def test_full_portfolio_to_defense_rotates_one_and_trims_four():
    scores, positions, prices = _setup()
    orders = OrderManager(_config()).generate_orders(
        scores, positions, 0.0, prices, 100000.0, exposure_cap=0.382,
    )
    assert orders == [
        _sell("SH600005", 2000, "topk_dropout"),
        *[_sell(f"SH60000{i}", 1200) for i in range(4)],
        _buy("SH600004", 0.382 / 5),
    ]


def test_defensive_rotation_leaves_old_holdings_within_band_unchanged():
    scores, positions, prices = _setup(800)
    orders = OrderManager(_config()).generate_orders(
        scores, positions, 60000.0, prices, 100000.0, exposure_cap=0.382,
    )
    assert orders == [_sell("SH600005", 800, "topk_dropout"), _buy("SH600004", 0.382 / 5)]


def test_restore_adds_to_old_holdings_and_new_slot():
    scores, positions, prices = _setup(800)
    orders = OrderManager(_config()).generate_orders(
        scores, positions, 60000.0, prices, 100000.0, exposure_cap=1.0,
    )
    assert orders == [
        _sell("SH600005", 800, "topk_dropout"),
        *[_buy(f"SH60000{i}", 0.2, "exposure_topup") for i in range(4)],
        _buy("SH600004", 0.2),
    ]


def test_normal_rotation_within_band_does_not_rebalance_old_holdings():
    scores, positions, prices = _setup()
    orders = OrderManager(_config()).generate_orders(
        scores, positions, 0.0, prices, 100000.0, exposure_cap=1.0,
    )
    assert orders == [_sell("SH600005", 2000, "topk_dropout"), _buy("SH600004", 0.2)]


def test_overfull_holdings_suppress_all_buys():
    scores, positions, prices = _setup(500)
    positions["SH600006"] = {"shares": 500}
    orders = OrderManager(_config()).generate_orders(
        scores, positions, 70000.0, prices, 100000.0, exposure_cap=1.0,
    )
    assert orders == [_sell("SH600006", 500, "topk_dropout")]


@pytest.mark.parametrize("price", [None, 0.0, -1.0, float("nan"), float("inf")])
def test_missing_or_invalid_held_close_fails_closed(price):
    scores, positions, prices = _setup()
    prices["SH600000"] = price
    with pytest.raises(ValueError, match="close|price"):
        OrderManager(_config()).generate_orders(scores, positions, 0.0, prices, 100000.0,
                                                exposure_cap=0.382)


def test_hold_threshold_locks_old_holding_out_of_exposure_trim():
    scores, positions, prices = _setup()
    config = _config()
    config["strategy"]["hold_thresh"] = 2
    for position in positions.values():
        position["opened_trade_date"] = "2026-11-27"
    orders = OrderManager(config).generate_orders(
        scores, positions, 0.0, prices, 100000.0, exposure_cap=0.382,
        signal_date="2026-11-27", trade_dates=["2026-11-26", "2026-11-27"],
    )
    assert orders == []


def test_restore_preserves_relative_weights_of_unequal_old_holdings():
    scores, positions, prices = _setup(800)
    positions["SH600000"]["shares"] = 1600
    orders = OrderManager(_config()).generate_orders(
        scores, positions, 52000.0, prices, 100000.0, exposure_cap=1.0,
    )
    assert orders == [
        _sell("SH600005", 800, "topk_dropout"),
        _buy("SH600000", 0.32, "exposure_topup"),
        *[_buy(f"SH60000{i}", 0.16, "exposure_topup") for i in range(1, 4)],
        _buy("SH600004", 0.2),
    ]


def test_no_cap_preserves_cash_protocol_intents():
    scores, positions, prices = _setup()
    orders = OrderManager(_config(execution_policy="post_sell_cash_v1")).generate_orders(
        scores, positions, 0.0, prices, 100000.0, exposure_cap=None,
    )
    assert orders == [
        dict(instrument="SH600005", direction="SELL", target_shares=2000, shares_are_final=True),
        dict(instrument="SH600004", direction="BUY", target_value=0.0),
    ]


def test_force_exit_keeps_reason_and_never_tops_up_same_symbol():
    scores, positions, prices = _setup(800)
    scores = scores.drop("SH600005")
    orders = OrderManager(_config()).generate_orders(
        scores, positions, 60000.0, prices, 100000.0, exposure_cap=0.382,
    )
    assert orders == [_sell("SH600005", 800, "force_sell"), _buy("SH600004", 0.382 / 5)]


def test_exposure_planner_preserves_final_quantities_and_weights():
    planner = OrderPlanner(dict(execution_policy="post_sell_exposure_v1",
                                max_positions=5, exposure_cap=0.382))
    orders = planner.plan([_sell("SH688001", 250), _buy("SH600000", 0.0764)],
                          {}, BATCH, "2026-12-01")
    assert [o.quantity for o in orders] == [250, 0]
    assert [o.target_weight for o in orders] == [0.0, 0.0764]
    assert all(o.exposure_cap == 0.382 and o.max_positions == 5 for o in orders)
    assert all(o.price_type == PRICE_TYPE and o.cash_risk_degree == 0.0 for o in orders)
    validate_batch(_header(2), orders)


def test_exposure_planner_rejects_duplicate_intents_instead_of_losing_weight():
    planner = OrderPlanner(dict(execution_policy="post_sell_exposure_v1",
                                max_positions=5, exposure_cap=0.382))
    with pytest.raises(PlanError, match="duplicate|symbol"):
        planner.plan([_buy("SH600000", 0.0764)] * 2, {}, BATCH, "2026-12-01")


def test_exposure_planner_rejects_missing_cap():
    with pytest.raises(PlanError, match="exposure_cap"):
        OrderPlanner(dict(execution_policy="post_sell_exposure_v1", max_positions=5))


def test_exposure_planner_accepts_explicit_matching_price_type():
    planner = OrderPlanner(dict(execution_policy="post_sell_exposure_v1", max_positions=5,
                                exposure_cap=0.382, signal_price_type=PRICE_TYPE))
    orders = planner.plan([_buy("SH600000", 0.0764)], {}, BATCH, "2026-12-01")
    assert orders[0].price_type == PRICE_TYPE
