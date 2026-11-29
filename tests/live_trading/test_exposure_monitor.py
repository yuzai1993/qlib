from live_trading.modules.pipeline_monitor import check_exposure


def decision(regime="DEFENSIVE", mode="enforce"):
    return dict(signal_date="2026-11-27", trade_date="2026-11-30", mode=mode, regime=regime,
                target_exposure=.382 if regime == "DEFENSIVE" else 1., breadth20=.399,
                breadth_margin=-.001, trend_margin=-.001, ew_nav_to_ma60=.999,
                audit={})


def test_transition_and_overexposure_are_reported():
    findings = check_exposure(decision(), decision("NORMAL"),
                              {"trade_date": "2026-11-30", "total_asset": 100000, "market_value": 60000})
    assert ("EXPOSURE_REGIME_CHANGE", "INFO") in [(f.rule,f.level) for f in findings]
    assert ("EXPOSURE_ABOVE_CAP", "WARN") in [(f.rule,f.level) for f in findings]
    assert any("临界" in f.message for f in findings)


def test_restore_underinvested_and_date_mismatch():
    snapshot = {"trade_date": "2026-11-30", "total_asset": 100000, "market_value": 60000}
    assert any(f.rule == "EXPOSURE_RESTORE_SHORTFALL" for f in check_exposure(decision("NORMAL"), decision(), snapshot))
    snapshot["trade_date"] = "2026-11-27"
    assert not any(f.rule == "EXPOSURE_RESTORE_SHORTFALL" for f in check_exposure(decision("NORMAL"), decision(), snapshot))
    assert not any(f.rule == "EXPOSURE_ABOVE_CAP" for f in check_exposure(decision(mode="shadow"), None, snapshot))


def test_execution_fill_excess_is_crit_without_discarding_real_fill():
    snapshot = {"trade_date": "2026-11-30", "total_asset": 100000, "market_value": 40000}
    fills = [dict(mode="LIVE", side="BUY", planned_price_type="CLOSE_AUCTION_TOPK_EXPOSURE_V1",
                  planned_target_weight=.0764, filled_qty=2000, avg_price=10., stock_code="600000.SH")]
    assert any(f.rule == "EXPOSURE_FILL_EXCESS" and f.level == "CRIT" for f in check_exposure(decision(), None, snapshot, fills))


def test_daily_report_contains_decision_dependencies():
    from live_trading.scripts.run_monitor import _daily_report_md
    snap = dict(cash=1., total_value=100., daily_return=0., cumulative_return=0., excess_return=0.,
                position_count=5, turnover=0.)
    body = _daily_report_md("2026-11-30", snap, [], [], exposure=decision(),
                           exposure_snapshot={"trade_date":"2026-11-30","total_asset":100.,"market_value":38.2})
    assert "DEFENSIVE" in body and "38.2%" in body and "39.9%" in body and "0.999" in body
