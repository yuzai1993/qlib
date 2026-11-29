"""Live exposure inputs fail closed; decision persistence is immutable."""
from dataclasses import replace
import json

import numpy as np
import pandas as pd
import pytest

from qlib.contrib.strategy.market_exposure import ExposureDecision, MarketSignalError
from live_trading.modules import market_exposure_live as live
from live_trading.modules.fill_importer import LiveRecorder


def control():
    return dict(mode="enforce", policy_id="trend_breadth_r3_100_382_v1",
                allocation_id="equal_slot_new_proportional_kept_v1",
                name_rule_re="^(SH60|SH68|SZ00|SZ30)", trend_window=60,
                breadth_window=20, breadth_threshold=.4, recovery_closes=3,
                normal_exposure=1., defensive_exposure=.382,
                rebalance_band=.05, min_trade_value=3000., lookback_sessions=130,
                on_signal_failure="block")


def signals():
    dates = pd.bdate_range("2026-01-01", periods=140)
    return pd.DataFrame(dict(ew_nav=1., ew_ma60=1.1, ew_below_ma60=True,
                             breadth20=.1, eligible_count=100, above_count=10,
                             valid=True, close_count=100), index=dates)


def fake_inputs(monkeypatch, frame):
    monkeypatch.setattr(live, "market_calendar", lambda **kwargs: frame.index)
    monkeypatch.setattr(live, "build_market_signals", lambda *a, **k: frame.iloc[-130:])


def test_live_uses_trading_session_lookback_and_records_inputs(monkeypatch, tmp_path):
    frame = signals()
    fake_inputs(monkeypatch, frame)
    called = []
    monkeypatch.setattr(live, "build_market_signals", lambda start, end, **k: called.append((start, end)) or frame.iloc[-130:])
    decision = live.compute_live_exposure_decision({"exposure_control": control()}, str(frame.index[-1].date()), tmp_path)
    assert called[0][0] == str(frame.index[-130].date())
    assert decision.target_exposure == .382
    assert decision.audit["close_coverage_ratio"] == 1.
    assert decision.audit["ew_nav"] == 1.
    assert decision.audit["above_count"] == 10


@pytest.mark.parametrize("bad", ["nan", "coverage", "stale", "missing_session"])
def test_bad_inputs_block(monkeypatch, tmp_path, bad):
    frame = signals()
    day = str(frame.index[-1].date())
    if bad == "nan":
        frame.loc[frame.index[-1], "breadth20"] = np.nan
    if bad == "coverage":
        frame.loc[frame.index[-1], "close_count"] = 96
    fake_inputs(monkeypatch, frame)
    if bad == "stale":
        monkeypatch.setattr(live, "market_calendar", lambda **k: frame.index[:-1])
    if bad == "missing_session":
        monkeypatch.setattr(live, "build_market_signals", lambda *a, **k: frame.drop(frame.index[-2]))
    with pytest.raises(MarketSignalError):
        live.compute_live_exposure_decision({"exposure_control": control()}, day, tmp_path)


def decision():
    return ExposureDecision("2026-11-27", "DEFENSIVE", .382, (False, True, False),
                            .1, .99, 100, -.3, -.01)


def test_decision_is_idempotent_but_refuses_revisions(tmp_path):
    recorder = LiveRecorder(str(tmp_path / "s.db"))
    kwargs = dict(trade_date="2026-11-30", mode="enforce", policy_id="p", data_calendar_last="2026-11-27")
    recorder.save_exposure_decision(decision(), **kwargs)
    recorder.save_exposure_decision(decision(), **kwargs)
    assert recorder.get_exposure_decision("2026-11-27")["raw_weak_window"] == [False, True, False]
    with pytest.raises(ValueError, match="conflict"):
        recorder.save_exposure_decision(replace(decision(), target_exposure=1.), **kwargs)
    assert recorder.get_exposure_decision("2026-11-27")["target_exposure"] == .382


def test_read_only_old_ledger_has_no_exposure_records(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    sqlite3.connect(db).close()
    recorder = LiveRecorder(str(db), read_only=True)
    assert recorder.get_exposure_decision("2026-11-27") is None


def test_reused_predictions_keep_warning_telemetry_without_hiding_revisions(tmp_path):
    recorder = LiveRecorder(str(tmp_path / "s.db"))
    cfg = {"live": {"strategy_id": "s"}, "exposure_control": control()}
    first = live.annotate_filter_audit(decision(), {"n_keep": 99})
    kwargs = dict(trade_date="2026-11-30", mode="enforce", policy_id="p", data_calendar_last="2026-11-27")
    recorder.save_exposure_decision(first, **kwargs)
    audit = tmp_path / "exposure.json"
    live.write_exposure_audit(audit, live.exposure_audit_payload(first, config=cfg, trade_date="2026-11-30"))
    prior = recorder.get_exposure_decision("2026-11-27")
    retry = live.annotate_filter_audit(decision(), previous=prior)
    assert retry == first
    recorder.save_exposure_decision(retry, **kwargs)
    live.write_exposure_audit(audit, live.exposure_audit_payload(retry, config=cfg, trade_date="2026-11-30"))
    revised = live.annotate_filter_audit(replace(decision(), breadth20=.2), previous=prior)
    with pytest.raises(ValueError, match="conflict"):
        recorder.save_exposure_decision(revised, **kwargs)


def test_override_requires_reason_and_a_failed_signal(monkeypatch, tmp_path):
    cfg = {"exposure_control": control()}
    monkeypatch.setattr(live, "compute_live_exposure_decision", lambda *a: decision())
    with pytest.raises(ValueError, match="reason"):
        live.resolve_live_exposure(cfg, "2026-11-27", tmp_path, override=.382)
    with pytest.raises(ValueError, match="failed"):
        live.resolve_live_exposure(cfg, "2026-11-27", tmp_path, override=.382, reason="data repair")
    def fail(*a):
        raise MarketSignalError("stale data")
    monkeypatch.setattr(live, "compute_live_exposure_decision", fail)
    got = live.resolve_live_exposure(cfg, "2026-11-27", tmp_path, override=.382, reason="data repair")
    assert got.audit["mode"] == "override"
    assert got.breadth20 is None
    assert got.audit["signal_error"] == "stale data"
    assert got.audit["override_reason"] == "data repair"
    with pytest.raises(ValueError, match="frozen"):
        live.resolve_live_exposure(cfg, "2026-11-27", tmp_path, override=.5, reason="bad")
    cfg["exposure_control"]["mode"] = "shadow"
    with pytest.raises(ValueError, match="enforce"):
        live.resolve_live_exposure(cfg, "2026-11-27", tmp_path, override=.382, reason="shadow must remain observational")


@pytest.mark.parametrize("mode", ["enforce", "shadow"])
def test_reused_prediction_preview_includes_decision_without_ledger_writes(monkeypatch, tmp_path, mode):
    import yaml
    from pathlib import Path
    from types import SimpleNamespace
    from live_trading.scripts import run_publish_signals as publish
    from live_trading.modules import order_manager
    root = Path(__file__).resolve().parents[2]
    config = yaml.safe_load((root / "live_trading/configs/alla_v2_top5d1f100_tb382_postclose_real_active.yaml").read_text())
    config["exposure_control"]["mode"] = mode
    if mode == "shadow":
        config["strategy"]["execution_policy"] = "post_sell_cash_v1"
    db = tmp_path / "s.db"
    config["storage"]["db_path"] = str(db)
    recorder = LiveRecorder(str(db), opening_cash=100000)
    recorder.save_predictions("2026-11-27", {"SH600000": 2.})
    before = db.read_bytes()
    args = SimpleNamespace(config="s", trade_date="2026-11-30", seq=1, dry_run=True,
                           audit_preview=tmp_path / "preview.json", reuse_predictions=True)
    monkeypatch.setattr(publish, "parse_args", lambda: args)
    monkeypatch.setattr(publish, "load_live_config", lambda *a: config)
    monkeypatch.setattr(publish, "validate_configured_backtest", lambda *a: None)
    monkeypatch.setattr(publish, "resolve_publish_calendar", lambda *a: ("2026-11-27", ["2026-11-27"]))
    monkeypatch.setattr(publish, "get_prev_close", lambda *a: {"SH600000": 10.})
    monkeypatch.setattr(live, "compute_live_exposure_decision", lambda *a: decision())
    monkeypatch.setattr(LiveRecorder, "save_exposure_decision", lambda *a, **k: pytest.fail("preview wrote decision"))
    publish.main()
    assert db.read_bytes() == before
    payload = json.loads(args.audit_preview.read_text())
    assert payload["exposure"]["target_exposure"] == .382
    assert payload["orders"][0]["price_type"] == ("CLOSE_AUCTION_TOPK_EXPOSURE_V1" if mode == "enforce" else "CLOSE_AUCTION_TOPK_CASH_V1")
    if mode == "enforce":
        assert payload["orders"][0]["target_weight"] == .382 / 5
