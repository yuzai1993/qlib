"""Read-only assertions shared by tests against the evolving real catalog."""

from backtest.scripts.register.experiment_registry import decode_registry_line


def assert_current_registry_contract(root, snapshot):
    registry = root / "backtest/experiments/registry.jsonl"
    latest = {}
    for line in registry.read_text().splitlines():
        if line.strip():
            event = decode_registry_line(line, registry)
            latest[event["exp_id"]] = event
    declared = {
        eid for eid, event in latest.items()
        if any(event.get(key) is True for key in ("current_baseline", "current_bt", "current"))
    }
    exposure = {
        eid for eid, event in latest.items()
        if event.get("current_exposure") is True
    }
    # Model v5, research execution s7, and the 仓位控制 e1 benchmark are independent.
    assert declared == {"training-target/h20-quantile10-p50-v5", "baseline/phase-m-v1-bt-v7"}
    assert exposure == {"baseline/market-exposure-tb382"}
    assert latest["training-target/h20-quantile10-p50-v5"]["baseline_version"] == "v5"
    assert latest["baseline/phase-m-v1-bt-v6"]["bt_version"] == "v6"
    assert latest["baseline/phase-m-v1-bt-v6"]["current_bt"] is False
    assert latest["baseline/phase-m-v1-bt-v7"]["bt_version"] == "v7"
    assert latest["baseline/phase-m-v1-bt-v7"]["model_ref"] == "training-target/h20-quantile10-p50-v5"
    assert latest["baseline/market-exposure-e2"]["exposure_version"] == "e2"
    for key in ("records", "benchmarks", "experiment_records"):
        rows = snapshot[key]
        assert len(rows) == len({r["id"] for r in rows}), key
    for key in ("records", "benchmarks"):
        assert {r["id"] for r in snapshot[key] if r["current"]} == declared, key
        assert {r["id"] for r in snapshot[key] if r.get("current_exposure")} == exposure, key
        current_strategy = next(r for r in snapshot[key] if r["id"] == "baseline/phase-m-v1-bt-v7")
        assert current_strategy["scope"] == "standard"
        assert current_strategy["comparable"] is True

