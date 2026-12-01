"""Scorer-to-catalog contract for unversioned exposure candidates."""

from tests.quant_platform.test_research import catalog


def test_scored_exposure_candidates_reach_catalog_without_a_baseline_version(tmp_path):
    import pandas as pd

    from backtest.scripts.evaluate.exposure_tail_metrics import TAIL_PROTOCOL, score_tail_decisions
    from tests.quant_platform.test_directory_catalog import manifest

    dates = pd.bdate_range("2025-01-01", periods=45)
    prices = pd.Series([100 + (i % 7) for i in range(len(dates))], index=dates)
    decisions = pd.DataFrame({"defensive": [i % 3 == 0 for i in range(len(dates))]}, index=dates)
    unnamed = score_tail_decisions(decisions, prices)
    named = score_tail_decisions(decisions, prices, rule="named-rule")
    shorter = score_tail_decisions(decisions, prices, start=dates[3])
    warning = {**unnamed, "tail_detection": unnamed["warning_tail_detection"]}
    docs = {"unnamed": unnamed, "named": named, "short": shorter, "warning": warning}
    rows = []
    for name in docs:
        eid = f"topk-dropout/{name}"
        prefix = manifest(tmp_path, eid, kind="strategy", experiment_type="market_exposure")
        rows.append({"exp_id": eid, "state": "completed", "report_kind": "market_exposure",
                     "exposure_metric_protocol": TAIL_PROTOCOL, "eval_output": f"{prefix}/metrics/output.json"})
    snapshot = catalog(tmp_path, rows, docs.values()).snapshot()
    actual = {record["id"].rsplit("/", 1)[-1]: record for record in snapshot["records"]}
    for name in ("unnamed", "named", "short"):
        record = actual[name]
        assert record["official"] and record["comparable"]
        assert record["metrics"]["f1"] == docs[name]["tail_detection"]["f1"]
        assert record["exposure_source_window"] == docs[name]["backtest_window"]
        assert not record["current_exposure"]
    assert actual["unnamed"]["exposure_rule"] == "topk-dropout/unnamed"
    assert actual["named"]["exposure_rule"] == "named-rule"
    assert actual["unnamed"]["comparison_key"] == actual["named"]["comparison_key"]
    assert actual["unnamed"]["comparison_key"] != actual["short"]["comparison_key"]
    assert not actual["warning"]["official"] and actual["warning"]["metrics"]["f1"] is None
    assert actual["warning"]["source_status"] == "invalid"
