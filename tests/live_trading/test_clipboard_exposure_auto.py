"""Exposure protocol exercised through the real relay and memory QMT executor."""

import copy
import json

import pytest

from test_clipboard_auto import STRATEGY, auto, signals
from test_clipboard_guarded_auto import GuardedWorld, skew_quotes, write_rows


EXPOSURE = "CLOSE_AUCTION_TOPK_EXPOSURE_V1"


def exposure_signals(root, *, buys=(), topups=(), sells=(), cap=0.382, maximum=5):
    orders = [
        dict(client_order_id="sell" + str(i), stock_code=code, side="SELL",
             quantity=qty, target_value=0, priority=i)
        for i, (code, qty) in enumerate(sells)
    ] + [
        dict(client_order_id="buy" + str(i), stock_code=code, side="BUY",
             quantity=0, target_value=0, priority=10 + i)
        for i, (code, weight) in enumerate(list(buys) + list(topups))
    ]
    path, header, rows = signals(root, orders=orders)
    weights = {code: weight for code, weight in list(buys) + list(topups)}
    topup_codes = {code for code, _ in topups}
    for row in rows:
        row.update(price_type=EXPOSURE, max_positions=maximum, cash_risk_degree=0,
                   exposure_cap=cap, target_weight=weights.get(row["stock_code"], 0),
                   reason=("exposure_trim" if row["side"] == "SELL" else
                           "exposure_topup" if row["stock_code"] in topup_codes else "topk_dropout"))
    return write_rows(path, header, rows)


def test_exposure_batch_loads_new_buys_topups_and_trims(auto, tmp_path):
    path, _, rows = exposure_signals(tmp_path, buys=[("600001.SH", 0.0764)],
                                    topups=[("600002.SH", 0.1)], sells=[("301165.SZ", 600)])
    batch = auto.load_batch(path, STRATEGY, "2026-10-27")
    assert batch["orders"] == rows


@pytest.mark.parametrize("defect", ["mixed", "cap_zero", "cap_nan", "risk", "weight_zero", "weight_cap",
                                   "weight_nan", "reason", "sell_weight", "sell_reason", "duplicate",
                                   "paired", "quantity", "target", "legacy_fields", "bool_cap"])
def test_exposure_batch_rejects_invalid_contract(auto, tmp_path, defect):
    path, header, rows = exposure_signals(tmp_path, buys=[("600001.SH", 0.0764)],
                                        sells=[("301165.SZ", 600)])
    sell, buy = rows
    if defect == "mixed":
        buy["exposure_cap"] = 1
    elif defect in ("cap_zero", "cap_nan", "bool_cap"):
        for row in rows:
            row["exposure_cap"] = {"cap_zero": 0, "cap_nan": float("nan"), "bool_cap": True}[defect]
    elif defect == "risk":
        buy["cash_risk_degree"] = 1
    elif defect.startswith("weight_"):
        buy["target_weight"] = {"weight_zero": 0, "weight_cap": 0.5, "weight_nan": float("nan")}[defect]
    elif defect == "reason":
        buy["reason"] = "cohort_layer"
    elif defect == "sell_weight":
        sell["target_weight"] = 0.1
    elif defect == "sell_reason":
        sell["reason"] = "exposure_topup"
    elif defect in ("paired", "duplicate"):
        buy["stock_code"] = sell["stock_code"]
        if defect == "duplicate":
            buy.update(side="SELL", quantity=100, target_weight=0, reason="exposure_trim")
    elif defect == "quantity":
        buy["quantity"] = 100
    elif defect == "target":
        buy["target_value"] = 10000
    else:
        for row in rows:
            row.update(price_type="CLOSE_AUCTION_TOPK_CASH_V1", cash_risk_degree=1)
    write_rows(path, header, rows)
    with pytest.raises(ValueError):
        auto.load_batch(path, STRATEGY, "2026-10-27")


def test_exposure_topup_uses_target_total_weight_and_fresh_held_prices(auto, tmp_path):
    exposure_signals(tmp_path, cap=1, topups=[("600001.SH", 0.4), ("600002.SH", 0.6)])
    w = GuardedWorld(auto, tmp_path)
    w.cash = 60000
    w.holdings = {"600001.SH": 1000, "600002.SH": 1000}
    w.prices.update({"600001.SH": 10, "600002.SH": 30})
    w.at("14:57:05")
    w.runner.step()
    plan = w.runner.journal["phases"]["BUY"]["cash_plan"]
    assert plan["total"] == 100000
    assert plan["held_value"] == {"600001.SH": 10000, "600002.SH": 30000}
    assert plan["requested"] == 60000
    assert plan["fee_buffer"] == 80
    assert plan["allocations"] == pytest.approx({"buy0": 29960, "buy1": 29960})
    assert [(o["symbol"], o["quantity"]) for o, _ in w.broker.submissions] == [
        ("600001.SH", 2900), ("600002.SH", 900)]


def test_exposure_topups_do_not_require_empty_slots(auto, tmp_path):
    exposure_signals(tmp_path, cap=1, maximum=2, topups=[("600001.SH", 0.5), ("600002.SH", 0.5)])
    w = GuardedWorld(auto, tmp_path)
    w.cash, w.holdings = 80000, {"600001.SH": 1000, "600002.SH": 1000}
    w.at("14:57:05")
    w.runner.step()
    assert len(w.broker.submissions) == 2


def test_exposure_quotes_include_unrelated_current_holdings(auto, tmp_path):
    exposure_signals(tmp_path, buys=[("600001.SH", 0.0764)])
    w = GuardedWorld(auto, tmp_path)
    w.cash, w.holdings = 90000, {"300214.SZ": 1000}
    w.at("14:57:05")
    w.runner.step()
    plan = w.runner.journal["phases"]["BUY"]["cash_plan"]
    assert plan["held_value"] == {"300214.SZ": 10000}
    assert "300214.SZ" in plan["snapshot"]["quotes"]
    assert any(set(r.get("symbols", [])) == {"600001.SH", "300214.SZ"} for r in w.requests)


@pytest.mark.parametrize("filled,status", [(0, 57), (100, 53)])
def test_exposure_failed_trim_keeps_actual_position_and_blocks_over_cap_buys(auto, tmp_path, filled, status):
    exposure_signals(tmp_path, buys=[("600001.SH", 0.0764)], sells=[("300214.SZ", 3000)])
    w = GuardedWorld(auto, tmp_path)
    w.cash, w.holdings = 50000, {"300214.SZ": 5000}
    w.at("14:55:00")
    w.runner.step()
    w.fill(0, quantity=filled, status=status)
    w.at("14:57:05")
    w.runner.step()
    assert len(w.broker.submissions) == 1
    plan = w.runner.journal["phases"]["BUY"]["cash_plan"]
    assert plan["headroom"] == 0
    assert plan["allocations"] == {"buy0": 0}
    assert w.runner.journal["phases"]["BUY"]["skipped"][0]["status"] == "SKIPPED"


@pytest.mark.parametrize("offset", [-181, 6])
def test_exposure_stale_held_quote_fails_closed_before_buy(auto, tmp_path, offset):
    exposure_signals(tmp_path, buys=[("600001.SH", 0.0764)])
    w = GuardedWorld(auto, tmp_path)
    w.holdings = {"300214.SZ": 1000}
    skew_quotes(w, {"300214.SZ": offset})
    w.at("14:57:05")
    with pytest.raises(auto.QuoteUnavailable, match="held quote"):
        w.runner.step()
    assert not w.broker.submissions
    assert "BUY" not in w.runner.journal["phases"]


def test_exposure_missing_topup_and_existing_new_buy_are_skipped(auto, tmp_path):
    exposure_signals(tmp_path, cap=1, buys=[("600001.SH", 0.2)], topups=[("600002.SH", 0.2)])
    w = GuardedWorld(auto, tmp_path)
    w.holdings = {"600001.SH": 1000}
    w.at("14:57:05")
    w.runner.step()
    assert not w.broker.submissions
    assert len(w.runner.journal["phases"]["BUY"]["skipped"]) == 2


def test_exposure_freezes_deterministic_plan_and_restarts_original_requests(auto, tmp_path):
    exposure_signals(tmp_path, cap=1, topups=[("600001.SH", 0.4), ("600002.SH", 0.6)])
    w = GuardedWorld(auto, tmp_path)
    w.cash, w.holdings = 80000, {"600001.SH": 1000, "600002.SH": 1000}
    original = w.exchange

    def lost(request):
        response = original(request)
        if request["type"] == "trade":
            raise TimeoutError("lost reply")
        return response

    w.runner.exchange = lost
    w.at("14:57:05")
    with pytest.raises(TimeoutError):
        w.runner.step()
    plan = copy.deepcopy(w.runner.journal["phases"]["BUY"]["cash_plan"])
    w.runner = auto.AutoRelay(tmp_path, STRATEGY, tmp_path / "local_state", original, now=lambda: w.now)
    w.runner.step()
    assert w.runner.journal["phases"]["BUY"]["cash_plan"] == plan
    trades = [r for r in w.requests if r["type"] == "trade"]
    assert trades[0] == trades[1]
    assert len(w.broker.submissions) == 2
    reordered = copy.deepcopy(plan["snapshot"])
    reordered["positions"].reverse()
    recalculated = w.runner.exposure_plan(list(reversed(w.runner.journal["batch"]["orders"])),
                                         {"snapshot": reordered}, w.now)["cash_plan"]
    assert recalculated["prepared"] == plan["prepared"]
    assert recalculated["allocations"] == plan["allocations"]


def test_exposure_tampered_snapshot_refuses_resume_before_query(auto, tmp_path):
    exposure_signals(tmp_path, cap=1, topups=[("600001.SH", 0.4)])
    w = GuardedWorld(auto, tmp_path)
    w.cash, w.holdings = 80000, {"600001.SH": 1000}
    w.at("14:57:05")
    w.runner.step()
    saved = json.loads(w.runner.journal_path.read_text())
    saved["phases"]["BUY"]["cash_plan"]["snapshot"]["quotes"]["600001.SH"]["last"] = 100
    w.runner.journal_path.write_text(json.dumps(saved))
    w.runner = auto.AutoRelay(tmp_path, STRATEGY, tmp_path / "local_state", w.exchange, now=lambda: w.now)
    count = len(w.requests)
    with pytest.raises(ValueError, match="frozen cash plan"):
        w.runner.step()
    assert len(w.requests) == count


def test_exposure_trim_exceeding_sellable_is_skipped(auto, tmp_path):
    exposure_signals(tmp_path, sells=[("300214.SZ", 600)])
    w = GuardedWorld(auto, tmp_path)
    w.holdings = {"300214.SZ": 500}
    w.at("14:55:00")
    w.runner.step()
    assert not w.broker.submissions
    assert w.runner.journal["phases"]["SELL"]["skipped"][0]["status"] == "SKIPPED"


@pytest.mark.parametrize("change", ["price_jump", "cash", "topup_disappears", "stale"])
def test_exposure_unsubmitted_frozen_request_rechecks_live_caps(auto, tmp_path, change):
    exposure_signals(tmp_path, cap=0.382, topups=[("600001.SH", 0.3)])
    w = GuardedWorld(auto, tmp_path)
    w.cash, w.holdings = 90000, {"600001.SH": 1000}
    original = w.exchange

    def before_clipboard(request):
        if request["type"] == "trade":
            raise TimeoutError("before clipboard")
        return original(request)

    w.runner.exchange = before_clipboard
    w.at("14:57:05")
    with pytest.raises(TimeoutError):
        w.runner.step()
    frozen = copy.deepcopy(w.runner.journal["phases"]["BUY"]["requests"][0]["request"])
    if change == "price_jump":
        w.prices["600001.SH"] = 100
    elif change == "cash":
        w.cash = 0
    elif change == "topup_disappears":
        w.holdings = {}
    else:
        skew_quotes(w, {"600001.SH": -181})
    w.runner = auto.AutoRelay(tmp_path, STRATEGY, tmp_path / "local_state", original, now=lambda: w.now)
    if change == "stale":
        with pytest.raises(auto.QuoteUnavailable, match="held quote"):
            w.runner.step()
    else:
        w.runner.step()
    assert not w.broker.submissions
    assert w.runner.journal["phases"]["BUY"]["requests"][0]["request"] == frozen


def test_exposure_preflight_reports_contract_without_trading(auto, tmp_path):
    exposure_signals(tmp_path, buys=[("600001.SH", 0.0764)])
    w = GuardedWorld(auto, tmp_path)
    w.holdings = {"300214.SZ": 1000}
    w.at("14:57:05")
    report = w.runner.check()
    assert report["status"] == "READY"
    assert report["exposure_cap"] == 0.382
    assert "300214.SZ" in report["quote_diagnostics"]
    assert not w.broker.submissions


def test_exposure_frozen_cash_is_not_deducted_twice_between_buys(auto, tmp_path):
    codes = ["60000%d.SH" % i for i in range(1, 6)]
    exposure_signals(tmp_path, cap=1, buys=[(code, 0.2) for code in codes])
    w = GuardedWorld(auto, tmp_path)
    w.cash = 100000
    snapshot = w.engine.snapshot
    frozen = [0.0]

    def broker_snapshot(symbols):
        result = snapshot(symbols)
        result["account"]["frozen_cash"] = frozen[0]
        return result

    original = w.exchange

    def reserve_at_broker(request):
        response = original(request)
        if request["type"] == "trade":
            amount = sum(o["price"] * o["quantity"] for o in request["orders"])
            w.cash -= amount
            frozen[0] += amount
        return response

    w.engine.snapshot = broker_snapshot
    w.runner.exchange = reserve_at_broker
    w.at("14:57:05")
    w.runner.step()
    assert len(w.broker.submissions) == 5
    assert sum(o["quantity"] * o["price"] for o, _ in w.broker.submissions) <= 100000


def test_file_bridge_rejects_exposure_protocol(tmp_path, monkeypatch):
    from test_qmt_bridge_logic import bridge as bridge_fixture, _order, _read_fills, _write_batch

    bridge = bridge_fixture.__wrapped__(tmp_path, monkeypatch)
    bridge.ACCOUNT_ID = "1"
    order = _order(side="BUY")
    order.update(price_type=EXPOSURE, max_positions=5, cash_risk_degree=0,
                 exposure_cap=0.382, target_weight=0.0764, target_value=0, reason="topk_dropout")
    _write_batch(bridge, bridge._today(), [order])
    bridge._claim_new_batch()
    assert bridge.g.batch is None
    assert _read_fills(bridge)[0]["message"] == "cash contract requires guarded price_type"
