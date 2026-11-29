from dataclasses import replace
import sqlite3

import pytest

from live_trading.modules.fill_importer import LiveRecorder
from live_trading.modules.signal_schema import BatchHeader, SignalOrder, FillEvent, SchemaError


def order():
    return SignalOrder(batch_id="20261130_s_001", client_order_id="20261130001001B",
                       stock_code="600000.SH", instrument_qlib="SH600000", side="BUY",
                       quantity=0, target_value=0., price_type="CLOSE_AUCTION_TOPK_EXPOSURE_V1",
                       limit_price=0., priority=20, reason="topk_dropout", max_positions=5,
                       exposure_cap=.382, target_weight=.0764)


def test_persistence_migration_idempotence_and_import(tmp_path):
    path = tmp_path / "s.db"
    recorder = LiveRecorder(str(path), opening_cash=100000.)
    recorder = LiveRecorder(str(path))
    header = BatchHeader(batch_id="20261130_s_001", strategy_id="s", signal_date="2026-11-27",
                         trade_date="2026-11-30", created_at="2026-11-27T20:00:00+08:00",
                         order_count=1, checksum="", account_type="STOCK")
    recorder.record_publish_plan(header, [order()])
    recorder.record_publish_plan(header, [order()])
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT exposure_cap,target_weight FROM signal_orders").fetchone() == (.382,.0764)
    with pytest.raises(SchemaError, match="conflict"):
        recorder.record_publish_plan(header, [replace(order(), target_weight=.1)])
    fill = FillEvent(batch_id=header.batch_id, client_order_id=order().client_order_id,
                     stock_code="600000.SH", side="BUY", status="FILLED", requested_qty=500,
                     filled_qty=500, avg_price=10., qmt_order_id="123", message="",
                     ts="2026-11-30T15:00:00+08:00", mode="LIVE")
    recorder.apply_fill(fill)
    recorder.apply_fill(fill)
    assert recorder.get_positions()["600000.SH"]["shares"] == 500
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE signal_orders SET target_weight=0")
    with pytest.raises(SchemaError, match="exposure"):
        recorder.apply_fill(fill)


def test_old_read_only_ledger_fill_query_needs_no_migration(tmp_path):
    path = tmp_path / "old.db"
    LiveRecorder(str(path))
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE signal_orders DROP COLUMN target_weight")
    recorder = LiveRecorder(str(path), read_only=True)
    assert recorder.get_fills_by_dates(["2026-11-30"]) == []
